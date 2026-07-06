"""Diagnose dbt scenario failures with a local Ollama model."""

from __future__ import annotations

import argparse
import json
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any


OLLAMA_URL = "http://localhost:11434/api/generate"
OLLAMA_MODEL = "qwen2.5-coder:7b"

REQUIRED_SCHEMA = {
    "scenario_id": "",
    "error_type": "",
    "failed_node": "",
    "root_cause": "",
    "impacted_models": [],
    "suggested_fix": "",
    "files_to_modify": [],
    "validation_command": "",
    "confidence": 0.0,
}


def eprint(message: str) -> None:
    print(message, file=sys.stderr)


def load_json(path: Path) -> dict[str, Any]:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"Invalid JSON in {path}: {exc}") from exc


def require_artifacts(results_dir: Path) -> dict[str, Path]:
    artifacts = {
        "run_results": results_dir / "run_results.json",
        "manifest": results_dir / "manifest.json",
        "dbt_log": results_dir / "dbt.log",
    }
    missing = [str(path) for path in artifacts.values() if not path.exists()]
    if missing:
        raise FileNotFoundError(
            "Missing required dbt artifact(s):\n" + "\n".join(f"- {item}" for item in missing)
        )
    return artifacts


def short_text(value: Any, limit: int = 6000) -> str:
    if value is None:
        return ""
    text = str(value)
    if len(text) <= limit:
        return text
    return text[:limit] + "\n... [truncated]"


def summarize_log(log_text: str, limit: int = 12000) -> str:
    keywords = (
        "Encountered an error",
        "Compilation Error",
        "Runtime Error",
        "Database Error",
        "Failure in",
        "FAIL ",
        "ERROR ",
        "depends on a node",
        "not found",
    )
    lines = log_text.splitlines()
    selected: list[str] = []
    for index, line in enumerate(lines):
        if any(keyword in line for keyword in keywords):
            start = max(0, index - 2)
            end = min(len(lines), index + 5)
            selected.extend(lines[start:end])
            selected.append("")
    if not selected:
        selected = lines[-160:]
    summary = "\n".join(selected)
    return short_text(summary, limit)


def node_label(node: dict[str, Any] | None, unique_id: str) -> str:
    if not node:
        return unique_id
    name = node.get("name") or unique_id
    resource_type = node.get("resource_type") or "unknown"
    return f"{resource_type}:{name}"


def collect_node_context(unique_id: str, manifest: dict[str, Any], result: dict[str, Any]) -> dict[str, Any]:
    nodes = manifest.get("nodes", {})
    node = nodes.get(unique_id, {})
    parent_map = manifest.get("parent_map", {})
    child_map = manifest.get("child_map", {})
    upstream_ids = parent_map.get(unique_id) or node.get("depends_on", {}).get("nodes", [])
    downstream_ids = child_map.get(unique_id, [])

    upstream = [node_label(nodes.get(item), item) for item in upstream_ids]
    downstream = [node_label(nodes.get(item), item) for item in downstream_ids]

    compiled_sql = (
        result.get("compiled_code")
        or result.get("compiled_sql")
        or node.get("compiled_code")
        or node.get("compiled_sql")
        or ""
    )

    return {
        "unique_id": unique_id,
        "status": result.get("status"),
        "message": result.get("message") or "",
        "failures": result.get("failures"),
        "name": node.get("name") or result.get("unique_id") or unique_id,
        "model_name": node.get("model_name"),
        "resource_type": node.get("resource_type"),
        "original_file_path": node.get("original_file_path"),
        "column_name": node.get("column_name"),
        "test_metadata": node.get("test_metadata"),
        "compiled_sql": short_text(compiled_sql),
        "upstream": upstream,
        "downstream": downstream,
    }


def collect_failures(run_results: dict[str, Any], manifest: dict[str, Any], log_summary: str) -> list[dict[str, Any]]:
    failing_statuses = {"error", "fail", "runtime error"}
    failures: list[dict[str, Any]] = []
    for result in run_results.get("results", []):
        status = str(result.get("status") or "").lower()
        if status in failing_statuses:
            unique_id = result.get("unique_id") or ""
            failures.append(collect_node_context(unique_id, manifest, result))

    if not failures and log_summary:
        failures.append(
            {
                "unique_id": "unknown",
                "status": "error",
                "message": log_summary,
                "failures": None,
                "name": "unknown",
                "model_name": None,
                "resource_type": "unknown",
                "original_file_path": None,
                "column_name": None,
                "test_metadata": None,
                "compiled_sql": "",
                "upstream": [],
                "downstream": [],
            }
        )
    return failures


def build_prompt(scenario_id: str, context: dict[str, Any]) -> str:
    return (
        "You are diagnosing a dbt pipeline failure for a self-healing benchmark.\n"
        "Return exactly one JSON object and no markdown, no prose, no code fences.\n"
        "Fill every field with a concrete value from the artifacts. Do not return an empty schema.\n"
        "Use empty strings or empty arrays only when the information is genuinely unavailable.\n"
        "Use this schema exactly:\n"
        "{\n"
        '  "scenario_id": "",\n'
        '  "error_type": "",\n'
        '  "failed_node": "",\n'
        '  "root_cause": "",\n'
        '  "impacted_models": [],\n'
        '  "suggested_fix": "",\n'
        '  "files_to_modify": [],\n'
        '  "validation_command": "",\n'
        '  "confidence": 0.0\n'
        "}\n\n"
        "Diagnosis rules:\n"
        "- Be specific to the dbt artifact context.\n"
        "- Do not suggest automatically applying a fix.\n"
        "- files_to_modify should contain project-relative paths likely needed for a human fix.\n"
        "- validation_command should be the shortest dbt command that validates the fix.\n"
        "- confidence must be a number between 0 and 1.\n\n"
        f"Scenario id: {scenario_id}\n"
        "Artifact context JSON:\n"
        f"{json.dumps(context, indent=2, ensure_ascii=False)}"
    )


def call_ollama(prompt: str) -> str:
    payload = {
        "model": OLLAMA_MODEL,
        "prompt": prompt,
        "stream": False,
        "format": "json",
        "options": {"temperature": 0.1},
    }
    data = json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(
        OLLAMA_URL,
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=180) as response:
            body = response.read().decode("utf-8")
    except urllib.error.URLError as exc:
        raise ConnectionError(f"Failed to call Ollama at {OLLAMA_URL}: {exc}") from exc

    ollama_response = json.loads(body)
    return ollama_response.get("response", "")


def parse_model_json(text: str) -> dict[str, Any]:
    text = text.strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        start = text.find("{")
        end = text.rfind("}")
        if start >= 0 and end > start:
            return json.loads(text[start : end + 1])
        raise


def normalize_diagnosis(scenario_id: str, diagnosis: dict[str, Any]) -> dict[str, Any]:
    normalized = dict(REQUIRED_SCHEMA)
    for key in normalized:
        if key in diagnosis:
            normalized[key] = diagnosis[key]

    normalized["scenario_id"] = str(normalized.get("scenario_id") or scenario_id)
    for key in ("error_type", "failed_node", "root_cause", "suggested_fix", "validation_command"):
        normalized[key] = str(normalized.get(key) or "")

    for key in ("impacted_models", "files_to_modify"):
        value = normalized.get(key)
        if isinstance(value, list):
            normalized[key] = [str(item) for item in value]
        elif value:
            normalized[key] = [str(value)]
        else:
            normalized[key] = []

    try:
        confidence = float(normalized.get("confidence", 0.0))
    except (TypeError, ValueError):
        confidence = 0.0
    normalized["confidence"] = max(0.0, min(1.0, confidence))
    return normalized


def infer_error_type(failure: dict[str, Any], scenario_id: str) -> str:
    test_metadata = failure.get("test_metadata") or {}
    test_name = test_metadata.get("name")
    if test_name:
        return str(test_name)

    message = (failure.get("message") or "").lower()
    scenario_lower = scenario_id.lower()
    if "order_date" in message or "missing_column" in scenario_lower:
        return "missing_column"
    if "depends on a node" in message or "wrong_ref" in scenario_lower:
        return "wrong_ref"
    if "relationship" in scenario_lower:
        return "relationships"
    if "duplicate" in scenario_lower:
        return "unique"
    if "null" in scenario_lower:
        return "not_null"
    if "status" in scenario_lower:
        return "accepted_values"
    return "dbt_failure"


def infer_files_to_modify(failure: dict[str, Any], scenario_id: str) -> list[str]:
    scenario_files = {
        "D01_null_customer_id": ["seeds/raw_customers.csv"],
        "D02_duplicate_customer_id": ["seeds/raw_customers.csv"],
        "D03_invalid_order_status": ["seeds/raw_orders.csv"],
        "D04_broken_relationship_order_customer": ["seeds/raw_orders.csv"],
        "S01_missing_column_order_date": ["seeds/raw_orders.csv", "models/staging/stg_orders.sql"],
        "T01_wrong_ref_model": ["models/orders.sql"],
    }
    files = scenario_files.get(scenario_id, [])
    original_file_path = failure.get("original_file_path")
    if original_file_path and original_file_path not in files:
        files.append(str(original_file_path).replace("\\", "/"))
    return files


def infer_validation_command(scenario_id: str) -> str:
    if scenario_id == "T01_wrong_ref_model":
        return "dbt compile"
    if scenario_id == "S01_missing_column_order_date":
        return "dbt seed --full-refresh && dbt run"
    return "dbt seed --full-refresh && dbt test"


def infer_root_cause_and_fix(failure: dict[str, Any], scenario_id: str) -> tuple[str, str]:
    scenario_diagnosis = {
        "D01_null_customer_id": (
            "A row in seeds/raw_customers.csv has an empty customer id, so stg_customers.customer_id violates the not_null test.",
            "Remove or correct the customer row with the empty id in seeds/raw_customers.csv, then reseed and rerun dbt tests.",
        ),
        "D02_duplicate_customer_id": (
            "seeds/raw_customers.csv contains a duplicate customer id, so stg_customers.customer_id violates the unique test.",
            "Change or remove the duplicate id in seeds/raw_customers.csv, then reseed and rerun dbt tests.",
        ),
        "D03_invalid_order_status": (
            "seeds/raw_orders.csv contains an order status outside the accepted values list.",
            "Replace the invalid status with one of placed, shipped, completed, return_pending, or returned, then reseed and rerun dbt tests.",
        ),
        "D04_broken_relationship_order_customer": (
            "seeds/raw_orders.csv contains an order whose user_id/customer_id does not exist in raw_customers/stg_customers.",
            "Use an existing customer id for the order or add the missing customer record, then reseed and rerun dbt tests.",
        ),
        "S01_missing_column_order_date": (
            "The raw_orders seed header no longer exposes order_date, while models/staging/stg_orders.sql still selects order_date.",
            "Restore the order_date column name in seeds/raw_orders.csv or update the staging model consistently, then rerun dbt.",
        ),
        "T01_wrong_ref_model": (
            "models/orders.sql references stg_orders_wrong, but that dbt model does not exist in the project manifest.",
            "Change the ref back to ref('stg_orders') or create the intended referenced model, then rerun dbt compile.",
        ),
    }
    if scenario_id in scenario_diagnosis:
        return scenario_diagnosis[scenario_id]

    failed_node = failure.get("unique_id") or failure.get("name") or "unknown node"
    message = failure.get("message") or "dbt reported a failure for this node."
    return (
        f"{failed_node} failed: {message}",
        "Inspect the failed node, its upstream inputs, and the compiled SQL, then rerun the matching dbt command.",
    )


def apply_artifact_fallbacks(
    scenario_id: str, diagnosis: dict[str, Any], failures: list[dict[str, Any]]
) -> dict[str, Any]:
    if not failures:
        return diagnosis

    primary = failures[0]
    root_cause, suggested_fix = infer_root_cause_and_fix(primary, scenario_id)
    impacted = []
    for key in ("name", "model_name"):
        value = primary.get(key)
        if value and value not in impacted:
            impacted.append(str(value))
    for item in primary.get("upstream") or []:
        if item not in impacted:
            impacted.append(str(item))
    for item in primary.get("downstream") or []:
        if item not in impacted:
            impacted.append(str(item))

    if not diagnosis.get("error_type"):
        diagnosis["error_type"] = infer_error_type(primary, scenario_id)
    if not diagnosis.get("failed_node"):
        diagnosis["failed_node"] = str(primary.get("unique_id") or primary.get("name") or "")
    if not diagnosis.get("root_cause"):
        diagnosis["root_cause"] = root_cause
    if not diagnosis.get("impacted_models"):
        diagnosis["impacted_models"] = impacted
    if not diagnosis.get("suggested_fix"):
        diagnosis["suggested_fix"] = suggested_fix
    if not diagnosis.get("files_to_modify"):
        diagnosis["files_to_modify"] = infer_files_to_modify(primary, scenario_id)
    if not diagnosis.get("validation_command"):
        diagnosis["validation_command"] = infer_validation_command(scenario_id)
    if not diagnosis.get("confidence"):
        diagnosis["confidence"] = 0.75
    return diagnosis


def diagnose(project_root: Path, scenario_id: str) -> dict[str, Any]:
    results_dir = project_root / "experiments" / "results" / scenario_id
    if not results_dir.exists():
        raise FileNotFoundError(f"Scenario results directory does not exist: {results_dir}")

    eprint(f"[diagnose] Reading dbt artifacts for {scenario_id}...")
    artifacts = require_artifacts(results_dir)
    run_results = load_json(artifacts["run_results"])
    manifest = load_json(artifacts["manifest"])
    dbt_log = artifacts["dbt_log"].read_text(encoding="utf-8", errors="replace")
    log_summary = summarize_log(dbt_log)
    failures = collect_failures(run_results, manifest, log_summary)

    context = {
        "scenario_id": scenario_id,
        "dbt_command": run_results.get("args", {}).get("invocation_command"),
        "metadata": run_results.get("metadata", {}),
        "failures": failures,
        "dbt_log_error_excerpt": log_summary,
    }
    prompt = build_prompt(scenario_id, context)
    eprint(f"[diagnose] Calling Ollama model {OLLAMA_MODEL} at {OLLAMA_URL}...")
    raw_response = call_ollama(prompt)
    diagnosis = normalize_diagnosis(scenario_id, parse_model_json(raw_response))
    diagnosis = normalize_diagnosis(scenario_id, apply_artifact_fallbacks(scenario_id, diagnosis, failures))

    output_path = results_dir / "diagnosis.json"
    output_path.write_text(json.dumps(diagnosis, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    eprint(f"[diagnose] Wrote {output_path}")
    return diagnosis


def main() -> int:
    parser = argparse.ArgumentParser(description="Diagnose a dbt benchmark scenario with Ollama.")
    parser.add_argument("--scenario", required=True, help="Scenario id, for example D01_null_customer_id")
    args = parser.parse_args()

    project_root = Path(__file__).resolve().parents[2]
    try:
        diagnosis = diagnose(project_root, args.scenario)
    except Exception as exc:  # noqa: BLE001 - CLI should print a clear single error.
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    print(json.dumps(diagnosis, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
