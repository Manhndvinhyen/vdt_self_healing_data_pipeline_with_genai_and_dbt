"""Classify ingestion simulation failures and optionally ask Ollama for a plan."""

from __future__ import annotations

import argparse
import json
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any


OLLAMA_URL = "http://localhost:11434/api/generate"
OLLAMA_MODEL = "qwen2.5-coder:7b"


def load_json(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def classify(context: dict[str, Any]) -> tuple[str, str, str]:
    findings = context.get("incoming_batch_findings") or []
    issues = {item.get("issue") for item in findings}
    failures = context.get("failures") or []
    messages = " ".join(str(item.get("message") or "") for item in failures).lower()
    log_excerpt = str(context.get("dbt_log_error_excerpt") or "").lower()

    if "schema_drift" in issues or "payment_amount" in log_excerpt:
        return (
            "Schema drift",
            "Incoming batch changed an expected raw CSV header, such as raw_payments.payment_amount instead of amount.",
            "Normalize the safe column rename in the working raw layer or reject the batch if the rename is ambiguous.",
        )
    if "blank_customer_id" in issues:
        return (
            "Incoming data quality error",
            "Incoming batch contains a customer row with a blank primary key.",
            "Quarantine the invalid customer row and re-run dbt without weakening not_null tests.",
        )
    if "duplicate_order_id" in issues:
        return (
            "Incoming data quality error",
            "Incoming batch contains duplicate raw order ids that violate the order_id uniqueness contract.",
            "Quarantine duplicate order rows using a deterministic keep-first rule and re-run dbt.",
        )
    if "profile" in messages or "connection" in messages:
        return ("Environment/profile error", "dbt could not connect or load the configured profile.", "Report the profile/configuration issue.")
    if "compilation error" in log_excerpt or "jinja" in log_excerpt:
        return ("Parse/YAML/Jinja error", "dbt failed while parsing or compiling project code.", "Patch the smallest SQL/YAML/Jinja section.")
    if "depends on a node" in log_excerpt or "not found" in log_excerpt:
        return ("Ref/source dependency error", "A ref or source dependency could not be resolved.", "Fix the missing or renamed dependency.")
    if failures and any((item.get("manifest") or {}).get("resource_type") == "test" for item in failures):
        return ("Data test failure", "A dbt data test failed for the ingested batch.", "Inspect incoming rows and quarantine or reject bad records.")
    if "database error" in log_excerpt or "binder error" in log_excerpt or "column" in log_excerpt:
        return ("Database runtime error", "The generated SQL failed during warehouse execution.", "Inspect the failing compiled SQL and raw schema.")
    return ("No failure detected", "No failing dbt node was found in the collected artifacts.", "No repair is required.")


def call_ollama(context: dict[str, Any], diagnosis: dict[str, Any]) -> dict[str, Any] | None:
    prompt = (
        "You are planning a controlled dbt ingestion simulation repair.\n"
        "Return exactly one JSON object and no markdown.\n"
        "Do not suggest weakening dbt tests for bad incoming data.\n"
        "Schema: {\"repair_strategy\":\"\",\"actions\":[{\"file\":\"\",\"operation\":\"\",\"reason\":\"\"}],"
        "\"risk_assessment\":\"\",\"validation_command\":\"\"}\n\n"
        f"Diagnosis:\n{json.dumps(diagnosis, indent=2, ensure_ascii=False)}\n\n"
        f"Failure context:\n{json.dumps(context, indent=2, ensure_ascii=False)}"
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
    try:
        with urllib.request.urlopen(request, timeout=120) as response:
            body = json.loads(response.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError):
        return None
    text = str(body.get("response") or "").strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return None


def fallback_plan(category: str, batch_id: str, suggested_action: str) -> dict[str, Any]:
    action_by_category = {
        "Incoming data quality error": "quarantine invalid incoming records in data/working_raw and re-run dbt",
        "Schema drift": "normalize safe incoming header drift in data/working_raw or reject the batch",
        "No failure detected": "no repair required",
    }
    return {
        "batch_id": batch_id,
        "repair_strategy": suggested_action,
        "actions": [
            {
                "file": "data/working_raw",
                "operation": action_by_category.get(category, "manual review required"),
                "reason": category,
            }
        ],
        "risk_assessment": "Controlled ingestion repair only; dbt tests are preserved.",
        "validation_command": "dbt seed --full-refresh && dbt build",
        "plan_source": "fallback",
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Diagnose an ingestion simulation run.")
    parser.add_argument("--report-dir", required=True)
    parser.add_argument("--batch-id", required=True)
    parser.add_argument("--try-ollama", action="store_true")
    args = parser.parse_args()

    report_dir = Path(args.report_dir)
    context = load_json(report_dir / "failure_context.json")
    category, root_cause, suggested_action = classify(context)
    diagnosis = {
        "mode": "batch_ingestion_simulation",
        "batch_id": args.batch_id,
        "failure_category": category,
        "root_cause": root_cause,
        "suggested_action": suggested_action,
        "affected_files": sorted(
            {
                item.get("file")
                for item in context.get("incoming_batch_findings", [])
                if item.get("file")
            }
        ),
        "validation_command": "dbt seed --full-refresh && dbt build",
    }
    plan = call_ollama(context, diagnosis) if args.try_ollama and category != "No failure detected" else None
    if plan:
        plan["batch_id"] = args.batch_id
        plan["plan_source"] = "ollama"
    else:
        plan = fallback_plan(category, args.batch_id, suggested_action)

    (report_dir / "diagnosis.json").write_text(json.dumps(diagnosis, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    (report_dir / "repair_plan.json").write_text(json.dumps(plan, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
