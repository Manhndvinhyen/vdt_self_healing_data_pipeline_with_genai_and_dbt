"""Build a compact failure context package for ingestion simulations."""

from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path
from typing import Any


FAILING_STATUSES = {"error", "fail", "warn", "skipped"}
STATUS_PRIORITY = {"error": 0, "fail": 1, "warn": 2, "skipped": 3}
LOG_KEYWORDS = (
    "Database Error",
    "Compilation Error",
    "Runtime Error",
    "Failure",
    "Exception",
    "ERROR",
)
EXPECTED_HEADERS = {
    "raw_customers.csv": ["id", "first_name", "last_name"],
    "raw_orders.csv": ["id", "user_id", "order_date", "status"],
    "raw_payments.csv": ["id", "order_id", "payment_method", "amount"],
}


def load_json(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {}


def short_text(value: Any, limit: int = 5000) -> str:
    if value is None:
        return ""
    text = str(value)
    return text if len(text) <= limit else text[:limit] + "\n... [truncated]"


def read_csv_rows(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    if not path.exists():
        return [], []
    with path.open("r", encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        return list(reader.fieldnames or []), list(reader)


def detect_bad_rows(working_raw: Path) -> list[dict[str, Any]]:
    findings: list[dict[str, Any]] = []

    customers_header, customers = read_csv_rows(working_raw / "raw_customers.csv")
    for index, row in enumerate(customers, start=2):
        if not (row.get("id") or "").strip():
            findings.append(
                {
                    "file": "data/working_raw/raw_customers.csv",
                    "line_number": index,
                    "issue": "blank_customer_id",
                    "row": row,
                }
            )

    orders_header, orders = read_csv_rows(working_raw / "raw_orders.csv")
    seen_order_ids: set[str] = set()
    for index, row in enumerate(orders, start=2):
        order_id = (row.get("id") or "").strip()
        if order_id in seen_order_ids:
            findings.append(
                {
                    "file": "data/working_raw/raw_orders.csv",
                    "line_number": index,
                    "issue": "duplicate_order_id",
                    "row": row,
                }
            )
        if order_id:
            seen_order_ids.add(order_id)

    for file_name, expected in EXPECTED_HEADERS.items():
        header, _ = read_csv_rows(working_raw / file_name)
        if header and header != expected:
            findings.append(
                {
                    "file": f"data/working_raw/{file_name}",
                    "issue": "schema_drift",
                    "expected_header": expected,
                    "actual_header": header,
                }
            )

    return findings


def node_label(nodes: dict[str, Any], unique_id: str) -> str:
    node = nodes.get(unique_id, {})
    resource_type = node.get("resource_type") or "unknown"
    name = node.get("name") or unique_id
    return f"{resource_type}:{name}"


def attached_tests(unique_id: str, nodes: dict[str, Any], child_map: dict[str, list[str]]) -> list[str]:
    tests: list[str] = []
    for child_id in child_map.get(unique_id, []):
        child = nodes.get(child_id, {})
        if child.get("resource_type") == "test":
            tests.append(node_label(nodes, child_id))
    return tests


def manifest_context(unique_id: str, manifest: dict[str, Any]) -> dict[str, Any]:
    nodes = manifest.get("nodes", {})
    node = nodes.get(unique_id, {})
    parent_map = manifest.get("parent_map", {})
    child_map = manifest.get("child_map", {})
    upstream_ids = parent_map.get(unique_id) or node.get("depends_on", {}).get("nodes", [])
    downstream_ids = child_map.get(unique_id, [])
    return {
        "name": node.get("name"),
        "resource_type": node.get("resource_type"),
        "original_file_path": node.get("original_file_path"),
        "compiled_path": node.get("compiled_path"),
        "depends_on_nodes": node.get("depends_on", {}).get("nodes", []),
        "refs": node.get("refs", []),
        "sources": node.get("sources", []),
        "config": node.get("config", {}),
        "columns": node.get("columns", {}),
        "attached_tests": attached_tests(unique_id, nodes, child_map),
        "upstream": [node_label(nodes, item) for item in upstream_ids],
        "downstream": [node_label(nodes, item) for item in downstream_ids],
    }


def collect_failures(run_results: dict[str, Any], manifest: dict[str, Any]) -> list[dict[str, Any]]:
    failures: list[dict[str, Any]] = []
    for result in run_results.get("results", []):
        status = str(result.get("status") or "").lower()
        if status not in FAILING_STATUSES:
            continue
        unique_id = result.get("unique_id") or ""
        failures.append(
            {
                "unique_id": unique_id,
                "status": status,
                "message": result.get("message") or "",
                "execution_time": result.get("execution_time"),
                "compiled_code": short_text(result.get("compiled_code") or result.get("compiled_sql")),
                "relation_name": result.get("relation_name"),
                "adapter_response": result.get("adapter_response"),
                "manifest": manifest_context(unique_id, manifest),
            }
        )
    return sorted(failures, key=lambda item: STATUS_PRIORITY.get(item["status"], 99))


def log_excerpt(log_path: Path, failures: list[dict[str, Any]], radius: int = 100) -> str:
    if not log_path.exists():
        return ""
    lines = log_path.read_text(encoding="utf-8", errors="replace").splitlines()
    needles = set(LOG_KEYWORDS)
    for failure in failures:
        if failure.get("unique_id"):
            needles.add(str(failure["unique_id"]))
        manifest = failure.get("manifest") or {}
        if manifest.get("name"):
            needles.add(str(manifest["name"]))

    selected: list[str] = []
    seen: set[int] = set()
    for index, line in enumerate(lines):
        if any(needle and needle in line for needle in needles):
            start = max(0, index - radius)
            end = min(len(lines), index + radius + 1)
            for line_number in range(start, end):
                if line_number not in seen:
                    selected.append(lines[line_number])
                    seen.add(line_number)
            selected.append("")
    if not selected:
        selected = lines[-200:]
    return short_text("\n".join(selected), limit=20000)


def related_source_files(project_root: Path, failures: list[dict[str, Any]]) -> list[dict[str, str]]:
    files: list[dict[str, str]] = []
    seen: set[str] = set()
    for failure in failures:
        relative = (failure.get("manifest") or {}).get("original_file_path")
        if not relative or relative in seen:
            continue
        path = project_root / relative
        if path.exists():
            files.append({"path": relative, "content": short_text(path.read_text(encoding="utf-8", errors="replace"))})
            seen.add(relative)
    return files


def main() -> int:
    parser = argparse.ArgumentParser(description="Build compact dbt failure context for an ingestion run.")
    parser.add_argument("--project-root", required=True)
    parser.add_argument("--report-dir", required=True)
    parser.add_argument("--batch-id", required=True)
    args = parser.parse_args()

    project_root = Path(args.project_root)
    report_dir = Path(args.report_dir)
    run_results = load_json(report_dir / "run_results.json")
    manifest = load_json(report_dir / "manifest.json")
    failures = collect_failures(run_results, manifest)
    context = {
        "mode": "batch_ingestion_simulation",
        "batch_id": args.batch_id,
        "batch_path": str(project_root / "data" / "incoming_batches" / args.batch_id),
        "working_raw_path": str(project_root / "data" / "working_raw"),
        "dbt_command": (run_results.get("args") or {}).get("invocation_command"),
        "metadata": run_results.get("metadata", {}),
        "failures": failures,
        "dbt_log_error_excerpt": log_excerpt(report_dir / "dbt.log", failures),
        "incoming_batch_findings": detect_bad_rows(project_root / "data" / "working_raw"),
        "related_source_files": related_source_files(project_root, failures),
    }
    (report_dir / "failure_context.json").write_text(
        json.dumps(context, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
