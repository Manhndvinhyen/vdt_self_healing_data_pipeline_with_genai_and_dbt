from __future__ import annotations

import argparse
import csv
import json
from datetime import datetime
from pathlib import Path
from typing import Any


FIELDS = [
    "created_at",
    "run_id",
    "mode",
    "scenario_id",
    "batch_id",
    "success",
    "initial_success",
    "iterations",
    "final_reason",
    "validation_success",
    "validation_target",
    "validation_exit_codes",
    "fallback_used",
    "failing_node",
    "failing_status",
    "failing_message",
    "failure_count",
    "repair_target",
    "root_cause",
    "files_to_change",
    "files_touched",
    "risk_level",
    "auto_apply_allowed",
    "requires_human_review",
    "workspace_deleted",
    "report_dir",
]


def load_json(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {}


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace").strip() if path.exists() else ""


def short_text(value: Any, limit: int = 500) -> str:
    if value is None:
        return ""
    text = str(value)
    return text if len(text) <= limit else text[:limit] + "\n... [truncated]"


def compact(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return str(value).lower()
    if isinstance(value, (list, tuple, set)):
        return ";".join(str(item) for item in value)
    if isinstance(value, dict):
        return json.dumps(value, ensure_ascii=False, sort_keys=True)
    return str(value)


def first_failure(failure_context: dict[str, Any]) -> dict[str, Any]:
    failures = failure_context.get("failing_nodes") or failure_context.get("failures") or []
    if isinstance(failures, list) and failures and isinstance(failures[0], dict):
        return failures[0]
    return {}


def parse_final_summary(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    for line in read_text(path).splitlines():
        if not line.startswith("- "):
            continue
        key, _, value = line[2:].partition(":")
        values[key.strip().lower().replace(" ", "_")] = value.strip().strip("`")
    return values


def row_from_run(run_dir: Path) -> dict[str, Any]:
    final_summary = parse_final_summary(run_dir / "final_summary.md")
    failure_context = load_json(run_dir / "failure_context.json")
    validation = load_json(run_dir / "validation_result.json")
    llm_response = load_json(run_dir / "llm_response.json")
    safety = load_json(run_dir / "patch_safety_result.json")
    guard = load_json(run_dir / "repair_guard_report.json")
    run_summary = load_json(run_dir / "run_summary.json")
    failure = first_failure(failure_context)

    run_id = run_dir.name
    mode = read_text(run_dir / "mode.txt") or final_summary.get("mode", "")
    scenario_id = read_text(run_dir / "scenario_id.txt") or final_summary.get("scenario_id", "")
    batch_id = read_text(run_dir / "batch_id.txt") or final_summary.get("batch_id", "")
    final_success = final_summary.get("final_validation_success")
    initial_success = final_summary.get("initial_success")
    files_touched = safety.get("files_touched") or guard.get("files_touched") or llm_response.get("files_to_change") or []

    return {
        "created_at": run_summary.get("created_at") or datetime.fromtimestamp(run_dir.stat().st_mtime).astimezone().isoformat(timespec="seconds"),
        "run_id": run_id,
        "mode": mode,
        "scenario_id": scenario_id,
        "batch_id": batch_id,
        "success": run_summary.get("success", final_success),
        "initial_success": run_summary.get("initial_success", initial_success),
        "iterations": run_summary.get("iterations", final_summary.get("iterations_executed", "")),
        "final_reason": run_summary.get("final_reason", final_summary.get("final_reason", "")),
        "validation_success": validation.get("validation_success"),
        "validation_target": validation.get("validation_target"),
        "validation_exit_codes": validation.get("validation_exit_codes") or [],
        "fallback_used": validation.get("fallback_used"),
        "failing_node": failure.get("unique_id") or failure.get("failure_node") or "",
        "failing_status": failure.get("status") or "",
        "failing_message": short_text(failure.get("message") or ""),
        "failure_count": len(failure_context.get("failing_nodes") or failure_context.get("failures") or []),
        "repair_target": llm_response.get("repair_target") or guard.get("repair_target") or "",
        "root_cause": short_text(llm_response.get("root_cause") or guard.get("root_cause") or ""),
        "files_to_change": llm_response.get("files_to_change") or [],
        "files_touched": files_touched,
        "risk_level": guard.get("risk_level") or safety.get("risk_level") or "",
        "auto_apply_allowed": guard.get("auto_apply_allowed"),
        "requires_human_review": guard.get("requires_human_review"),
        "workspace_deleted": run_summary.get("workspace_deleted", ""),
        "report_dir": str(run_dir),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Rebuild lightweight experiment run summary from experiments/runs artifacts.")
    parser.add_argument("--experiments-root", type=Path, default=Path(__file__).resolve().parents[1])
    args = parser.parse_args()

    experiments_root = args.experiments_root.resolve()
    runs_dir = experiments_root / "runs"
    results_dir = experiments_root / "results"
    results_dir.mkdir(parents=True, exist_ok=True)

    rows = [row_from_run(path) for path in sorted(runs_dir.iterdir()) if path.is_dir()] if runs_dir.exists() else []

    with (results_dir / "run_summary.jsonl").open("w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")

    with (results_dir / "run_summary.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS)
        writer.writeheader()
        for row in rows:
            writer.writerow({field: compact(row.get(field)) for field in FIELDS})

    print(json.dumps({"runs": len(rows), "csv": str(results_dir / "run_summary.csv"), "jsonl": str(results_dir / "run_summary.jsonl")}, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
