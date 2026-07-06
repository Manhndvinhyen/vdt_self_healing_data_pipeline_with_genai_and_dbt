"""Deprecated controlled repair handlers for historical benchmark comparison.

The active self-healing path is experiments/agent/llm_patch_pipeline.py. New
experiment runs should use LLM-generated unified diff patches instead of these
scenario-specific handlers.
"""

from __future__ import annotations

import argparse
import csv
import json
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any


OLLAMA_URL = "http://localhost:11434/api/generate"
OLLAMA_MODEL = "qwen2.5-coder:7b"

VALIDATION_COMMANDS = {
    "D01_null_customer_id": "dbt seed --full-refresh && dbt test",
    "D02_duplicate_customer_id": "dbt seed --full-refresh && dbt test",
    "D03_invalid_order_status": "dbt seed --full-refresh && dbt test",
    "D04_broken_relationship_order_customer": "dbt seed --full-refresh && dbt test",
    "S01_missing_column_order_date": "dbt seed --full-refresh && dbt run",
    "T01_wrong_ref_model": "dbt compile",
}


def eprint(message: str) -> None:
    print(message, file=sys.stderr)


def load_json(path: Path) -> dict[str, Any]:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"Invalid JSON in {path}: {exc}") from exc


def save_json(path: Path, payload: dict[str, Any]) -> None:
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def require_file(path: Path, label: str) -> None:
    if not path.exists():
        raise FileNotFoundError(f"Missing required {label}: {path}")


def backup_before_heal(path: Path) -> None:
    if not path.exists():
        raise FileNotFoundError(f"Cannot heal missing file: {path}")
    backup = Path(str(path) + ".heal.bak")
    shutil.copy2(path, backup)


def read_csv(path: Path) -> tuple[list[str], list[list[str]]]:
    with path.open("r", encoding="utf-8", newline="") as handle:
        reader = csv.reader(handle)
        rows = list(reader)
    if not rows:
        raise RuntimeError(f"CSV file is empty: {path}")
    return rows[0], rows[1:]


def write_csv(path: Path, header: list[str], rows: list[list[str]]) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(header)
        writer.writerows(rows)


def call_ollama_for_plan(scenario_id: str, diagnosis: dict[str, Any]) -> dict[str, Any]:
    prompt = (
        "You are planning a dbt self-healing repair for a controlled benchmark.\n"
        "Return exactly one JSON object and no markdown.\n"
        "Do not include executable shell commands that mutate files.\n"
        "Schema:\n"
        "{\n"
        '  "scenario_id": "",\n'
        '  "repair_strategy": "",\n'
        '  "actions": [{"file": "", "operation": "", "reason": ""}],\n'
        '  "validation_command": "",\n'
        '  "confidence": 0.0\n'
        "}\n\n"
        f"Scenario id: {scenario_id}\n"
        f"Diagnosis JSON:\n{json.dumps(diagnosis, indent=2, ensure_ascii=False)}"
    )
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
    with urllib.request.urlopen(request, timeout=180) as response:
        body = json.loads(response.read().decode("utf-8"))
    text = (body.get("response") or "").strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        start = text.find("{")
        end = text.rfind("}")
        if start >= 0 and end > start:
            return json.loads(text[start : end + 1])
        raise


def fallback_plan(scenario_id: str, diagnosis: dict[str, Any], reason: str | None = None) -> dict[str, Any]:
    actions = {
        "D01_null_customer_id": [
            {
                "file": "seeds/raw_customers.csv",
                "operation": "remove rows whose id column is blank",
                "reason": "not_null customer_id failure",
            }
        ],
        "D02_duplicate_customer_id": [
            {
                "file": "seeds/raw_customers.csv",
                "operation": "remove duplicate customer id rows, keeping the first occurrence",
                "reason": "unique customer_id failure",
            }
        ],
        "D03_invalid_order_status": [
            {
                "file": "seeds/raw_orders.csv",
                "operation": "replace unknown_status with completed",
                "reason": "accepted_values status failure",
            }
        ],
        "D04_broken_relationship_order_customer": [
            {
                "file": "seeds/raw_orders.csv",
                "operation": "remove orders whose user_id is not present in raw_customers.csv",
                "reason": "relationships customer_id failure",
            }
        ],
        "S01_missing_column_order_date": [
            {
                "file": "seeds/raw_orders.csv",
                "operation": "rename order_dt header back to order_date",
                "reason": "stg_orders selects order_date",
            }
        ],
        "T01_wrong_ref_model": [
            {
                "file": "models/orders.sql",
                "operation": "replace ref('stg_orders_wrong') with ref('stg_orders')",
                "reason": "referenced model does not exist",
            }
        ],
    }
    plan = {
        "scenario_id": scenario_id,
        "repair_strategy": diagnosis.get("suggested_fix") or "Apply controlled benchmark repair.",
        "actions": actions.get(scenario_id, []),
        "validation_command": diagnosis.get("validation_command") or VALIDATION_COMMANDS.get(scenario_id, "dbt build"),
        "confidence": diagnosis.get("confidence") or 0.75,
        "plan_source": "fallback",
    }
    if reason:
        plan["fallback_reason"] = reason
    return plan


def normalize_plan(scenario_id: str, plan: dict[str, Any], diagnosis: dict[str, Any]) -> dict[str, Any]:
    if not plan.get("actions"):
        return fallback_plan(scenario_id, diagnosis, "LLM plan did not include actions.")
    plan["scenario_id"] = str(plan.get("scenario_id") or scenario_id)
    plan["validation_command"] = str(
        plan.get("validation_command") or diagnosis.get("validation_command") or VALIDATION_COMMANDS[scenario_id]
    )
    plan["plan_source"] = plan.get("plan_source") or "ollama"
    try:
        confidence = float(plan.get("confidence", 0.0))
    except (TypeError, ValueError):
        confidence = 0.0
    plan["confidence"] = max(0.0, min(1.0, confidence))
    return plan


def build_repair_plan(scenario_id: str, diagnosis: dict[str, Any]) -> dict[str, Any]:
    try:
        eprint(f"[heal] Calling Ollama model {OLLAMA_MODEL} for repair planning...")
        plan = call_ollama_for_plan(scenario_id, diagnosis)
        return normalize_plan(scenario_id, plan, diagnosis)
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, RuntimeError) as exc:
        eprint(f"[heal] Ollama repair planning failed; using controlled fallback plan: {exc}")
        return fallback_plan(scenario_id, diagnosis, f"Ollama repair planning failed: {exc}")


def heal_d01(project_root: Path) -> list[str]:
    path = project_root / "seeds" / "raw_customers.csv"
    backup_before_heal(path)
    header, rows = read_csv(path)
    fixed_rows = [row for row in rows if row and row[0].strip()]
    write_csv(path, header, fixed_rows)
    return [f"Removed {len(rows) - len(fixed_rows)} customer row(s) with blank id."]


def heal_d02(project_root: Path) -> list[str]:
    path = project_root / "seeds" / "raw_customers.csv"
    backup_before_heal(path)
    header, rows = read_csv(path)
    seen: set[str] = set()
    fixed_rows: list[list[str]] = []
    removed = 0
    for row in rows:
        key = row[0].strip() if row else ""
        if key in seen:
            removed += 1
            continue
        seen.add(key)
        fixed_rows.append(row)
    write_csv(path, header, fixed_rows)
    return [f"Removed {removed} duplicate customer id row(s)."]


def heal_d03(project_root: Path) -> list[str]:
    path = project_root / "seeds" / "raw_orders.csv"
    backup_before_heal(path)
    header, rows = read_csv(path)
    status_index = header.index("status")
    changed = 0
    for row in rows:
        if len(row) > status_index and row[status_index] == "unknown_status":
            row[status_index] = "completed"
            changed += 1
    write_csv(path, header, rows)
    return [f"Replaced {changed} unknown_status value(s) with completed."]


def heal_d04(project_root: Path) -> list[str]:
    orders_path = project_root / "seeds" / "raw_orders.csv"
    customers_path = project_root / "seeds" / "raw_customers.csv"
    backup_before_heal(orders_path)
    customer_header, customer_rows = read_csv(customers_path)
    customer_id_index = customer_header.index("id")
    valid_customer_ids = {
        row[customer_id_index].strip()
        for row in customer_rows
        if len(row) > customer_id_index and row[customer_id_index].strip()
    }
    order_header, order_rows = read_csv(orders_path)
    user_id_index = order_header.index("user_id")
    fixed_rows = [
        row for row in order_rows if len(row) > user_id_index and row[user_id_index].strip() in valid_customer_ids
    ]
    write_csv(orders_path, order_header, fixed_rows)
    return [f"Removed {len(order_rows) - len(fixed_rows)} order row(s) with missing customer relationship."]


def heal_s01(project_root: Path) -> list[str]:
    path = project_root / "seeds" / "raw_orders.csv"
    backup_before_heal(path)
    header, rows = read_csv(path)
    changed = 0
    header = ["order_date" if column == "order_dt" else column for column in header]
    if "order_date" in header:
        changed = 1
    write_csv(path, header, rows)
    return [f"Restored order_date header in raw_orders.csv ({changed} header change)."]


def heal_t01(project_root: Path) -> list[str]:
    path = project_root / "models" / "orders.sql"
    backup_before_heal(path)
    text = path.read_text(encoding="utf-8")
    replacements = {
        "ref('stg_orders_wrong')": "ref('stg_orders')",
        'ref("stg_orders_wrong")': 'ref("stg_orders")',
    }
    changed = 0
    for old, new in replacements.items():
        count = text.count(old)
        if count:
            text = text.replace(old, new)
            changed += count
    path.write_text(text, encoding="utf-8")
    return [f"Replaced {changed} wrong ref occurrence(s) in models/orders.sql."]


def apply_controlled_fix(project_root: Path, scenario_id: str) -> list[str]:
    handlers = {
        "D01_null_customer_id": heal_d01,
        "D02_duplicate_customer_id": heal_d02,
        "D03_invalid_order_status": heal_d03,
        "D04_broken_relationship_order_customer": heal_d04,
        "S01_missing_column_order_date": heal_s01,
        "T01_wrong_ref_model": heal_t01,
    }
    handler = handlers.get(scenario_id)
    if not handler:
        raise RuntimeError(f"No controlled healing handler is configured for scenario: {scenario_id}")
    return handler(project_root)


def dbt_executable(project_root: Path) -> Path | str:
    local = project_root / ".venv" / "Scripts" / "dbt.exe"
    if local.exists():
        return local
    return "dbt"


def run_validation(project_root: Path, command: str) -> tuple[bool, str, list[int]]:
    executable = dbt_executable(project_root)
    parts = [part.strip() for part in command.split("&&") if part.strip()]
    output_chunks: list[str] = []
    exit_codes: list[int] = []
    for part in parts:
        tokens = part.split()
        if not tokens:
            continue
        if tokens[0].lower() == "dbt":
            args = [str(executable)] + tokens[1:]
        else:
            args = tokens
        output_chunks.append(f"### Running {part}\n")
        result = subprocess.run(
            args,
            cwd=project_root,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            check=False,
        )
        output_chunks.append(result.stdout)
        exit_codes.append(result.returncode)
        if result.returncode != 0:
            break
    return all(code == 0 for code in exit_codes), "\n".join(output_chunks), exit_codes


def copy_validation_artifacts(project_root: Path, healing_dir: Path) -> None:
    artifact_map = {
        project_root / "target" / "run_results.json": "validation_run_results.json",
        project_root / "target" / "manifest.json": "validation_manifest.json",
        project_root / "logs" / "dbt.log": "validation_dbt.log",
    }
    for source, destination in artifact_map.items():
        if source.exists():
            shutil.copy2(source, healing_dir / destination)


def update_benchmark(project_root: Path, scenario_id: str, success: bool) -> None:
    path = project_root / "experiments" / "benchmark.csv"
    if not path.exists():
        return
    with path.open("r", encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
        fieldnames = list(rows[0].keys()) if rows else []
    if "recovery_success" not in fieldnames:
        return
    for row in rows:
        if row.get("scenario_id") == scenario_id:
            row["recovery_success"] = "true" if success else "false"
            note = row.get("notes") or ""
            stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            suffix = f"Healing validation {'passed' if success else 'failed'} at {stamp}."
            row["notes"] = f"{note} {suffix}".strip()
            break
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def heal(project_root: Path, scenario_id: str) -> dict[str, Any]:
    results_dir = project_root / "experiments" / "results" / scenario_id
    healing_dir = results_dir / "healing"
    healing_dir.mkdir(parents=True, exist_ok=True)

    diagnosis_path = results_dir / "diagnosis.json"
    require_file(diagnosis_path, "diagnosis")
    eprint(f"[heal] Reading diagnosis from {diagnosis_path}")
    diagnosis = load_json(diagnosis_path)

    plan = build_repair_plan(scenario_id, diagnosis)
    save_json(results_dir / "repair_plan.json", plan)
    eprint(f"[heal] Wrote repair plan to {results_dir / 'repair_plan.json'}")

    eprint("[heal] Applying controlled benchmark fix...")
    applied_changes = apply_controlled_fix(project_root, scenario_id)
    validation_command = VALIDATION_COMMANDS.get(scenario_id) or plan.get("validation_command") or "dbt build"
    eprint(f"[heal] Validating recovery with: {validation_command}")
    success, validation_output, exit_codes = run_validation(project_root, validation_command)
    (healing_dir / "validation_output.txt").write_text(validation_output, encoding="utf-8")
    copy_validation_artifacts(project_root, healing_dir)
    update_benchmark(project_root, scenario_id, success)

    result = {
        "scenario_id": scenario_id,
        "repair_plan_path": str(results_dir / "repair_plan.json"),
        "applied_changes": applied_changes,
        "validation_command": validation_command,
        "validation_exit_codes": exit_codes,
        "recovery_success": success,
        "healing_artifact_dir": str(healing_dir),
    }
    save_json(results_dir / "healing_result.json", result)
    eprint(f"[heal] Wrote healing result to {results_dir / 'healing_result.json'}")
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description="Apply controlled repairs for a dbt benchmark scenario.")
    parser.add_argument("--scenario", required=True, help="Scenario id, for example D01_null_customer_id")
    args = parser.parse_args()

    project_root = Path(__file__).resolve().parents[2]
    try:
        result = heal(project_root, args.scenario)
    except Exception as exc:  # noqa: BLE001 - CLI should report a clear error.
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0 if result.get("recovery_success") else 1


if __name__ == "__main__":
    raise SystemExit(main())
