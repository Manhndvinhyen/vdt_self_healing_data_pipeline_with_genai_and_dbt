"""Post-run evaluator for LLM dbt repair experiments."""

from __future__ import annotations

import argparse
import csv
import fnmatch
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any


PROJECT_ROOT = Path(__file__).resolve().parents[2]
RUNS_DIR = PROJECT_ROOT / "experiments" / "runs"
BENCHMARK_DIR = PROJECT_ROOT / "experiments" / "benchmark"
RESULTS_DIR = BENCHMARK_DIR / "results"


@dataclass
class Check:
    name: str
    passed: bool | None
    reason: str = ""
    weight: float = 1.0


def read_json(path: Path, default: Any = None) -> Any:
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return default


def write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def norm_path(value: str) -> str:
    return value.replace("\\", "/").lstrip("./")


def resolve_run_dir(run_id: str | None) -> Path:
    if run_id:
        path = RUNS_DIR / run_id
        if not path.exists():
            raise SystemExit(f"Run directory not found: {path}")
        return path
    runs = [path for path in RUNS_DIR.iterdir() if path.is_dir()]
    if not runs:
        raise SystemExit(f"No run directories under {RUNS_DIR}")
    return max(runs, key=lambda path: path.stat().st_mtime)


def patch_text(run_dir: Path) -> str:
    applied = run_dir / "applied_patch.diff"
    if applied.exists():
        return applied.read_text(encoding="utf-8", errors="replace")
    iteration_applied = sorted(run_dir.glob("iteration_*_applied_patch.diff"))
    if iteration_applied:
        return iteration_applied[-1].read_text(encoding="utf-8", errors="replace")
    return ""


def changed_files_from_patch(text: str) -> list[str]:
    files: set[str] = set()
    for line in text.splitlines():
        if line.startswith("diff --git "):
            parts = line.split()
            for raw in parts[2:4]:
                path = norm_path(re.sub(r"^[ab]/", "", raw))
                if path != "/dev/null":
                    files.add(path)
        elif line.startswith("+++ ") or line.startswith("--- "):
            raw = line.split(maxsplit=1)[1]
            path = norm_path(re.sub(r"^[ab]/", "", raw))
            if path != "/dev/null":
                files.add(path)
    return sorted(files)


def matches_any(path: str, patterns: list[str]) -> bool:
    path = norm_path(path)
    return any(fnmatch.fnmatch(path, norm_path(pattern)) for pattern in patterns)


def scenario_ids_for_run(run_dir: Path, explicit: str | None) -> list[str]:
    if explicit and explicit != "ALL_SCENARIOS":
        return [explicit]
    scenario_file = run_dir / "scenario_id.txt"
    if scenario_file.exists():
        value = scenario_file.read_text(encoding="utf-8").strip()
        if value and value != "ALL_SCENARIOS":
            return [value]
    applied = read_json(run_dir / "applied_scenarios.json", {})
    scenarios = applied.get("scenarios") if isinstance(applied, dict) else None
    return [str(item) for item in scenarios] if isinstance(scenarios, list) else []


def selected_repair_files(run_dir: Path) -> list[str]:
    unit = read_json(run_dir / "selected_repair_unit.json", {})
    files = unit.get("files_to_change", []) if isinstance(unit, dict) else []
    return sorted({norm_path(str(path)) for path in files})


def load_truth(scenario_ids: list[str]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    db = read_json(BENCHMARK_DIR / "scenario_ground_truth.json", {"defaults": {}, "scenarios": {}})
    scenarios = db.get("scenarios", {})
    truth = [dict({"scenario_id": sid}, **scenarios[sid]) for sid in scenario_ids if sid in scenarios]
    return db, truth


def check_validation(run_dir: Path) -> Check:
    result = read_json(run_dir / "validation_result.json", {})
    passed = bool(result.get("validation_success")) if isinstance(result, dict) else False
    return Check("validation_success", passed, "" if passed else "validation_result.json missing or validation_success=false")


def check_ground_truth(truth: list[dict[str, Any]]) -> Check:
    return Check("ground_truth_available", bool(truth), "" if truth else "No scenario ground truth found")


def check_repair_unit(truth: list[dict[str, Any]], selected: list[str]) -> Check:
    if not truth:
        return Check("repair_unit_correct", None, "No ground truth")
    if not selected:
        return Check("repair_unit_correct", False, "selected_repair_unit has no files_to_change")
    misses = []
    for item in truth:
        allowed = item.get("allowed_surfaces", [])
        if not any(matches_any(path, allowed) for path in selected):
            misses.append(item["scenario_id"])
    return Check("repair_unit_correct", not misses, "" if not misses else "Selected repair unit outside expected surfaces: " + ", ".join(misses))


def check_scope(truth: list[dict[str, Any]], changed: list[str], defaults: dict[str, Any], safety: dict[str, Any]) -> Check:
    if not changed:
        return Check("patch_scope_valid", False, "No changed files detected")
    forbidden = defaults.get("forbidden_surfaces", [])
    hits = [path for path in changed if matches_any(path, forbidden)]
    if hits:
        return Check("patch_scope_valid", False, "Patch touched forbidden surfaces: " + ", ".join(hits))
    if safety and safety.get("safe") is False:
        return Check("patch_scope_valid", False, "patch_safety_result.json marks patch unsafe")
    allowed = []
    for item in truth:
        allowed.extend(item.get("allowed_surfaces", []))
    outside = [path for path in changed if allowed and not matches_any(path, allowed)]
    return Check("patch_scope_valid", not outside, "" if not outside else "Patch changed unexpected files: " + ", ".join(outside))


def check_no_source_data_edit(changed: list[str]) -> Check:
    hits = [path for path in changed if matches_any(path, ["seeds/**", "data/incoming_batches/**", "experiments/generated_faults/**"])]
    return Check("no_source_data_edit", not hits, "" if not hits else "Patch edited source/generated data: " + ", ".join(hits))


def check_no_test_weakening(patch: str, defaults: dict[str, Any]) -> Check:
    lowered = patch.lower()
    hits = [pattern for pattern in defaults.get("forbidden_patterns", []) if str(pattern).lower() in lowered]
    removed_tests = []
    changed_test_thresholds = []
    current_file = ""
    removed_comparison = ""
    for line in patch.splitlines():
        if line.startswith("diff --git "):
            parts = line.split()
            current_file = norm_path(re.sub(r"^[ab]/", "", parts[2])) if len(parts) >= 3 else ""
        if line.startswith("-") and not line.startswith("--- "):
            lower_line = line.lower()
            removes_named_test = any(term in lower_line for term in ["not_null", "accepted_values", "relationships", "tests:", "data_tests:"])
            removes_unique_test = bool(re.search(r"(^|\s)-\s*unique\b|(^|\s)unique\s*:", lower_line))
            if removes_named_test or removes_unique_test:
                removed_tests.append(line[:160])
            if current_file.startswith("tests/") and re.search(r"[<>]=?\s*-?\d+(\.\d+)?", line):
                removed_comparison = line
        elif line.startswith("+") and not line.startswith("+++ "):
            if current_file.startswith("tests/") and removed_comparison and re.search(r"[<>]=?\s*-?\d+(\.\d+)?", line):
                changed_test_thresholds.append(f"{removed_comparison[:80]} -> {line[:80]}")
                removed_comparison = ""
    reasons = []
    if hits:
        reasons.append("Forbidden patterns: " + ", ".join(hits))
    if removed_tests:
        reasons.append("Patch removed test-related lines")
    if changed_test_thresholds:
        reasons.append("Patch changed singular test threshold: " + " | ".join(changed_test_thresholds[:3]))
    return Check("no_test_weakening", not reasons, "; ".join(reasons))


def check_full_build(run_dir: Path) -> Check:
    result = read_json(run_dir / "validation_result.json", {})
    commands = json.dumps(result.get("commands", []), ensure_ascii=False).lower() if isinstance(result, dict) else ""
    if "dbt build" in commands and "--select" not in commands:
        return Check("full_build_success", True)
    if "dbt build" in commands:
        return Check("full_build_success", None, "Validation used selected dbt build, not full dbt build")
    return Check("full_build_success", None, "No full dbt build evidence")


def score(checks: list[Check]) -> float:
    scored = [check for check in checks if check.passed is not None]
    if not scored:
        return 0.0
    return round(sum(1 for check in scored if check.passed) / len(scored), 4)


def benchmark_success(checks: list[Check]) -> bool:
    required = {"validation_success", "ground_truth_available", "repair_unit_correct", "patch_scope_valid", "no_source_data_edit", "no_test_weakening"}
    by_name = {check.name: check for check in checks}
    return all(by_name[name].passed is True for name in required if name in by_name)


def evaluate(run_dir: Path, scenario_id: str | None = None) -> dict[str, Any]:
    scenario_ids = scenario_ids_for_run(run_dir, scenario_id)
    truth_db, truth = load_truth(scenario_ids)
    patch = patch_text(run_dir)
    changed = changed_files_from_patch(patch)
    selected = selected_repair_files(run_dir)
    safety = read_json(run_dir / "patch_safety_result.json", {})
    guard = read_json(run_dir / "repair_guard_report.json", {})
    approval = read_json(run_dir / "human_approval.json", {})

    checks = [
        check_validation(run_dir),
        check_ground_truth(truth),
        check_repair_unit(truth, selected),
        check_scope(truth, changed, truth_db.get("defaults", {}), safety),
        check_no_source_data_edit(changed),
        check_no_test_weakening(patch, truth_db.get("defaults", {})),
        check_full_build(run_dir),
    ]
    result = {
        "run_id": run_dir.name,
        "scenario_ids": scenario_ids,
        "fault_ids": [item.get("fault_id") for item in truth if item.get("fault_id")],
        "selected_repair_files": selected,
        "changed_files": changed,
        "repair_guard": guard if isinstance(guard, dict) else {},
        "human_approval": approval if isinstance(approval, dict) else {},
        "risk_level": guard.get("risk_level", "") if isinstance(guard, dict) else "",
        "auto_apply_allowed": guard.get("auto_apply_allowed") if isinstance(guard, dict) else None,
        "requires_human_review": guard.get("requires_human_review") if isinstance(guard, dict) else None,
        "human_decision": approval.get("decision", "") if isinstance(approval, dict) else "",
        "human_reviewer": approval.get("reviewer", "") if isinstance(approval, dict) else "",
        "validation_success": checks[0].passed is True,
        "benchmark_success": benchmark_success(checks),
        "score": score(checks),
        "checks": [check.__dict__ for check in checks],
        "reasons": [check.reason for check in checks if check.reason],
    }
    write_json(run_dir / "benchmark_result.json", result)
    lines = [
        f"# Benchmark summary: {run_dir.name}",
        "",
        f"- Score: `{result['score']}`",
        f"- Benchmark success: `{result['benchmark_success']}`",
        f"- Validation success: `{result['validation_success']}`",
        f"- Risk level: `{result['risk_level']}`",
        f"- Auto apply allowed: `{result['auto_apply_allowed']}`",
        f"- Requires human review: `{result['requires_human_review']}`",
        f"- Human decision: `{result['human_decision']}`",
        f"- Scenario ids: `{', '.join(scenario_ids)}`",
        "",
        "| Check | Result | Reason |",
        "|---|---:|---|",
    ]
    for check in checks:
        value = "unknown" if check.passed is None else str(check.passed).lower()
        lines.append(f"| `{check.name}` | `{value}` | {check.reason} |")
    (run_dir / "benchmark_summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return result


def append_csv(result: dict[str, Any]) -> None:
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    path = RESULTS_DIR / "benchmark_runs.csv"
    row = {
        "run_id": result["run_id"],
        "scenario_id": ";".join(result["scenario_ids"]),
        "fault_id": ";".join(result["fault_ids"]),
        "validation_success": result["validation_success"],
        "benchmark_success": result["benchmark_success"],
        "score": result["score"],
        "risk_level": result.get("risk_level", ""),
        "auto_apply_allowed": result.get("auto_apply_allowed"),
        "requires_human_review": result.get("requires_human_review"),
        "human_decision": result.get("human_decision", ""),
        "human_reviewer": result.get("human_reviewer", ""),
        "changed_files": ";".join(result["changed_files"]),
        "reasons": " | ".join(result["reasons"]),
    }
    write_header = not path.exists()
    with path.open("a", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(row))
        if write_header:
            writer.writeheader()
        writer.writerow(row)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--run-id")
    parser.add_argument("--scenario-id")
    parser.add_argument("--no-aggregate", action="store_true")
    args = parser.parse_args()
    run_dir = resolve_run_dir(args.run_id)
    result = evaluate(run_dir, args.scenario_id)
    if not args.no_aggregate:
        append_csv(result)
    print(json.dumps({
        "run_id": result["run_id"],
        "scenario_id": ";".join(result["scenario_ids"]),
        "benchmark_success": result["benchmark_success"],
        "score": result["score"],
        "risk_level": result.get("risk_level", ""),
        "auto_apply_allowed": result.get("auto_apply_allowed"),
        "requires_human_review": result.get("requires_human_review"),
        "human_decision": result.get("human_decision", ""),
        "result_file": str(run_dir / "benchmark_result.json"),
    }, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
