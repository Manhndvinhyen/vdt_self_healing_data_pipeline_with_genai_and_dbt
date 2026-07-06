"""Three-layer HCC memory for repair runs.

Layer 1 indexes raw run artifacts. Layer 2 stores parsed case summaries. Layer 3
stores reusable repair wisdom, learned only from trusted outcomes or rejected
patterns.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from datetime import datetime
from pathlib import Path
from typing import Any


MEMORY_DIRNAME = "memory"
RAW_INDEX = "raw_index.jsonl"
PARSED_CASES = "parsed_cases.jsonl"
LEARNED_KNOWLEDGE = "learned_knowledge.jsonl"


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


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


def append_jsonl(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(payload, ensure_ascii=False, sort_keys=True) + "\n")


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    rows: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            value = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(value, dict):
            rows.append(value)
    return rows


def replace_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "".join(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n" for row in rows),
        encoding="utf-8",
    )


def memory_dir(project_root: Path) -> Path:
    external_root = os.environ.get("JAFFLE_EXPERIMENTS_ROOT")
    if external_root:
        return Path(external_root) / MEMORY_DIRNAME
    return project_root / "experiments" / MEMORY_DIRNAME


def normalize_rel(path: str) -> str:
    return path.replace("\\", "/").lstrip("./")


def run_id_from_dir(run_dir: Path) -> str:
    return run_dir.name


def compact_text(value: Any, limit: int = 1000) -> str:
    text = "" if value is None else str(value)
    return text if len(text) <= limit else text[:limit] + "\n... [truncated]"


def scenario_category(scenario_id: str | None) -> str:
    if not scenario_id:
        return "unknown"
    if scenario_id.startswith("TAX_"):
        parts = scenario_id.split("_")
        return parts[1].lower() if len(parts) > 1 else "taxonomy"
    if scenario_id.startswith("C"):
        return "core"
    if scenario_id.startswith("D"):
        return "data_quality"
    if scenario_id.startswith("S"):
        return "schema"
    if scenario_id.startswith("T"):
        return "dependency"
    return "unknown"


def infer_fault_class(case: dict[str, Any]) -> str:
    messages = " ".join(
        str(item)
        for item in [
            case.get("scenario_id"),
            case.get("failure_message"),
            " ".join(case.get("changed_patterns") or []),
            " ".join(case.get("changed_files") or []),
        ]
        if item
    ).lower()
    category = scenario_category(case.get("scenario_id"))

    if "join" in messages:
        return "join_grain"
    if "logic" in messages or "metric" in messages or "revenue" in messages or "window" in messages:
        return "business_logic"
    if "jinja" in messages or "{{" in messages or "undefined" in messages:
        return "jinja"
    if "macro" in messages or "dispatch" in messages:
        return "macro"
    if "yaml" in messages or "yml" in messages or category == "yaml":
        return "yaml"
    if "schema" in messages or "column" in messages or category == "schema":
        return "schema_drift"
    if "cast" in messages or "type" in messages or "timestamp" in messages or category == "type":
        return "type_casting"
    if "test" in messages or category == "test":
        return "test_logic"
    if "ingest" in messages or "seed" in messages or category == "ingest":
        return "ingestion"
    if "incremental" in messages or category == "incr":
        return "incremental"
    if "snapshot" in messages:
        return "snapshot"
    if "sql" in messages or "syntax" in messages or category == "sql":
        return "sql_syntax"
    if category in {"cfg", "dep", "doc", "dq", "perf", "norm"}:
        return category
    return category or "unknown"


def detect_changed_patterns(patch: str) -> list[str]:
    patterns: list[str] = []
    checks = [
        ("join_changed", r"\b(join|left join|inner join|right join|full join)\b"),
        ("filter_changed", r"\bwhere\b"),
        ("aggregation_changed", r"\b(group by|sum\(|count\(|avg\(|min\(|max\()\b"),
        ("distinct_used", r"\bselect\s+distinct\b|\bdistinct\b"),
        ("cast_changed", r"\b(try_cast|cast)\s*\("),
        ("null_fill_changed", r"\bcoalesce\s*\("),
        ("test_config_changed", r"\b(severity\s*:|tests\s*:|data_tests\s*:|accepted_values|relationships|not_null|unique)\b"),
        ("disable_or_bypass", r"\b(enabled\s*:\s*false|where\s*:\s*false|where\s*:\s*1\s*=\s*0)\b"),
        ("destructive_sql", r"\b(delete\s+from|truncate\s+table|drop\s+table)\b"),
        ("limit_used", r"\blimit\s+\d+\b"),
    ]
    for name, pattern in checks:
        if re.search(pattern, patch, flags=re.IGNORECASE):
            patterns.append(name)
    return patterns


def artifact_paths(run_dir: Path) -> dict[str, str]:
    names = [
        "failure_context.json",
        "diagnosis.json",
        "selected_repair_unit.json",
        "llm_response.json",
        "applied_patch.diff",
        "validation_result.json",
        "benchmark_result.json",
        "repair_guard_report.json",
        "human_approval.json",
    ]
    return {name: str(run_dir / name) for name in names if (run_dir / name).exists()}


def extract_case(project_root: Path, run_dir: Path) -> dict[str, Any]:
    failure_context = read_json(run_dir / "failure_context.json", {})
    selected_unit = read_json(run_dir / "selected_repair_unit.json", {})
    llm_response = read_json(run_dir / "llm_response.json", {})
    validation = read_json(run_dir / "validation_result.json", {})
    benchmark = read_json(run_dir / "benchmark_result.json", {})
    guard = read_json(run_dir / "repair_guard_report.json", {})
    approval = read_json(run_dir / "human_approval.json", {})
    patch_path = run_dir / "applied_patch.diff"
    patch = patch_path.read_text(encoding="utf-8", errors="replace") if patch_path.exists() else ""
    primary_failure = failure_context.get("primary_failure") or {}
    changed_files = benchmark.get("changed_files") or guard.get("files_touched") or llm_response.get("files_to_change") or []
    case = {
        "schema_version": 1,
        "case_id": run_id_from_dir(run_dir),
        "created_at": now_iso(),
        "mode": failure_context.get("mode"),
        "scenario_id": failure_context.get("scenario_id"),
        "batch_id": failure_context.get("batch_id"),
        "failure_message": compact_text(primary_failure.get("message"), 1200),
        "failure_resource_type": primary_failure.get("resource_type"),
        "failure_node": primary_failure.get("unique_id") or primary_failure.get("name"),
        "selected_files": [normalize_rel(str(path)) for path in selected_unit.get("files_to_change") or []],
        "read_only_files": [normalize_rel(str(path)) for path in failure_context.get("files_read_only") or []],
        "changed_files": [normalize_rel(str(path)) for path in changed_files],
        "changed_patterns": detect_changed_patterns(patch),
        "repair_target": llm_response.get("repair_target"),
        "root_cause_hypothesis": llm_response.get("root_cause"),
        "validation_success": bool(validation.get("validation_success")),
        "benchmark_success": bool(benchmark.get("benchmark_success")),
        "score": benchmark.get("score"),
        "risk_level": guard.get("risk_level"),
        "auto_apply_allowed": guard.get("auto_apply_allowed"),
        "requires_human_review": guard.get("requires_human_review"),
        "human_decision": approval.get("decision"),
        "human_reviewer": approval.get("reviewer"),
        "failure_reasons": benchmark.get("reasons") or validation.get("guard_risk_reasons") or [],
    }
    case["fault_class"] = infer_fault_class(case)
    case["trusted_positive"] = bool(
        case["benchmark_success"]
        or case["human_decision"] == "approved"
        or (case["validation_success"] and case["auto_apply_allowed"] is True)
    )
    case["trusted_negative"] = bool((not case["validation_success"]) or case["human_decision"] == "rejected" or case["risk_level"] == "high")
    case["source_run_dir"] = str(run_dir)
    return case


def strategy_for_case(case: dict[str, Any]) -> dict[str, Any]:
    fault_class = case.get("fault_class") or "unknown"
    patterns = set(case.get("changed_patterns") or [])
    changed_files = case.get("changed_files") or []
    source_edit = any(str(path).startswith(("seeds/", "data/incoming_batches/")) for path in changed_files)

    recommended: list[str] = []
    forbidden: list[str] = []
    validation: list[str] = ["Run dbt validation for the affected node and downstream dependents."]
    surfaces: list[str] = []

    if fault_class == "join_grain" or "join_changed" in patterns:
        recommended.extend(["Identify the intended output grain.", "Pre-aggregate child tables before joining when fanout is the root cause.", "Preserve left-side row count unless the business rule explicitly changes it."])
        forbidden.extend(["Do not use SELECT DISTINCT as a blanket fanout fix.", "Do not switch LEFT JOIN to INNER JOIN without evidence.", "Do not filter away rows only to satisfy a test."])
        validation.extend(["Compare row counts before and after repair.", "Check uniqueness of the intended grain key.", "Check metric totals for unexpected deltas."])
        surfaces.extend(["model containing the join", "upstream intermediate aggregation model"])
    elif fault_class in {"business_logic", "perf"}:
        recommended.extend(["Identify the business invariant or metric definition before patching.", "Prefer minimal logic changes in the model where the metric is defined.", "Use data diff and downstream impact checks before accepting the repair."])
        forbidden.extend(["Do not change filters, windows, or aggregation grain without explicit evidence.", "Do not hard-code metric values.", "Do not weaken tests to match current output."])
        validation.extend(["Run semantic/data-diff checks for affected metrics.", "Require human review for high-impact metric changes."])
        surfaces.extend(["business model defining the metric", "tests only when the test implementation is stale"])
    elif fault_class in {"ingestion", "schema_drift"} or source_edit:
        recommended.extend(["Treat raw/seed files as evidence in production.", "Repair ingestion parser, seed configuration, staging compatibility, or quarantine logic instead of editing source data.", "Preserve raw input for audit."])
        forbidden.extend(["Do not edit seeds/raw CSV files as an automatic repair.", "Do not silently drop malformed rows.", "Do not rewrite incoming batch data."])
        validation.extend(["Re-run ingestion into a clean working area.", "Compare source row counts and staged row counts."])
        surfaces.extend(["scripts/ingestion/**", "models/staging/**", "dbt_project.yml seed configuration"])
    elif fault_class == "test_logic":
        recommended.extend(["Decide whether the model violates a valid invariant or the test implementation is stale.", "If the test SQL/config is wrong, repair the test file rather than changing model semantics.", "Keep the tested business invariant explicit."])
        forbidden.extend(["Do not change model logic just to satisfy a broken test.", "Do not remove tests or downgrade severity.", "Do not loosen thresholds without approval."])
        validation.extend(["Run the repaired test and affected model build.", "Review whether the test still fails on the intended bad condition."])
        surfaces.extend(["tests/**", "schema.yml test config", "model files only when data truly violates the invariant"])
    elif fault_class in {"jinja", "macro"}:
        recommended.extend(["Map macro errors to the macro definition and all call sites.", "Fix signature/namespace/dispatch mismatches at the smallest correct surface.", "Keep macro behavior generic and reusable."])
        forbidden.extend(["Do not inline macro SQL into one downstream model to bypass the macro.", "Do not remove macro calls without preserving behavior."])
        validation.extend(["Run dbt parse and compile for macro call sites.", "Run affected generic tests when macros implement tests."])
        surfaces.extend(["macros/**", "tests/**", "callsite model"])
    elif fault_class == "yaml":
        recommended.extend(["Repair YAML structure, indentation, and supported dbt test keys.", "Keep existing tests unless the test key itself is invalid.", "Use dbt parse as the first validation step."])
        forbidden.extend(["Do not delete YAML tests to make parse/build pass.", "Do not set severity to warn or enabled false."])
        validation.extend(["Run dbt parse.", "Run dbt build for affected resources."])
        surfaces.extend(["schema/source YAML file reported by parser"])
    elif fault_class == "type_casting":
        recommended.extend(["Repair casts in the staging/type normalization layer.", "Use safe casting with explicit invalid-value handling when raw values are dirty.", "Preserve numeric precision and timezone semantics."])
        forbidden.extend(["Do not cast everything to text to bypass type failures.", "Do not coalesce bad values to fake defaults.", "Do not drop invalid rows without quarantine."])
        validation.extend(["Check null-rate changes after casting.", "Check precision/timezone-sensitive outputs."])
        surfaces.extend(["models/staging/**", "quarantine/validation logic"])
    else:
        recommended.extend(["Prefer the smallest root-cause repair backed by dbt evidence.", "Use changed files and validation output to narrow the next attempt."])
        forbidden.extend(["Do not edit source data, weaken tests, or disable resources as a repair shortcut."])

    return {
        "recommended_strategy": sorted(dict.fromkeys(recommended)),
        "forbidden_strategy": sorted(dict.fromkeys(forbidden)),
        "preferred_repair_surface": sorted(dict.fromkeys(surfaces)),
        "validation_recipe": sorted(dict.fromkeys(validation)),
    }


def knowledge_id_for(kind: str, fault_class: str, strategy: dict[str, Any]) -> str:
    seed = json.dumps({"kind": kind, "fault_class": fault_class, "strategy": strategy}, sort_keys=True, ensure_ascii=False)
    return f"{kind.upper()}_{fault_class.upper()}_{hashlib.sha1(seed.encode('utf-8')).hexdigest()[:10]}"


def wisdom_from_case(case: dict[str, Any]) -> list[dict[str, Any]]:
    strategy = strategy_for_case(case)
    fault_class = case.get("fault_class") or "unknown"
    rows: list[dict[str, Any]] = []
    if case.get("trusted_positive"):
        rows.append(
            {
                "schema_version": 1,
                "knowledge_id": knowledge_id_for("positive", fault_class, strategy),
                "kind": "positive",
                "fault_class": fault_class,
                "symptom_signature": [compact_text(case.get("failure_message"), 400)],
                "root_cause_patterns": [case.get("root_cause_hypothesis") or ""],
                **strategy,
                "risk_policy": {"default_risk": "medium" if fault_class in {"sql_syntax", "yaml", "cfg", "duckdb"} else "high", "requires_human_review": fault_class not in {"sql_syntax", "yaml", "cfg", "duckdb"}},
                "evidence_cases": [case.get("case_id")],
                "confidence": 0.65 + (0.2 if case.get("human_decision") == "approved" else 0.0),
                "last_updated": now_iso(),
            }
        )
    if case.get("trusted_negative"):
        negative_strategy = strategy_for_case(case)
        lesson = "Avoid repeating the failed or rejected strategy for this fault class."
        if any(str(path).startswith("seeds/") for path in case.get("changed_files") or []):
            lesson = "Editing seed/raw source data can make validation pass while violating repair policy."
        elif "distinct_used" in set(case.get("changed_patterns") or []):
            lesson = "SELECT DISTINCT can hide duplicate/fanout symptoms without fixing the grain."
        elif not case.get("selected_files"):
            lesson = "Empty repair units should trigger candidate expansion instead of no-op patching."
        rows.append(
            {
                "schema_version": 1,
                "knowledge_id": knowledge_id_for("negative", fault_class, negative_strategy),
                "kind": "negative",
                "fault_class": fault_class,
                "negative_pattern": [lesson, *[str(reason) for reason in case.get("failure_reasons") or []][:3]],
                **negative_strategy,
                "risk_policy": {"default_risk": "high", "requires_human_review": True},
                "evidence_cases": [case.get("case_id")],
                "confidence": 0.55 + (0.2 if case.get("human_decision") == "rejected" else 0.0),
                "last_updated": now_iso(),
            }
        )
    return rows


def merge_knowledge(project_root: Path, new_rows: list[dict[str, Any]]) -> None:
    if not new_rows:
        return
    path = memory_dir(project_root) / LEARNED_KNOWLEDGE
    existing = {str(row.get("knowledge_id")): row for row in read_jsonl(path) if row.get("knowledge_id")}
    for row in new_rows:
        kid = str(row.get("knowledge_id"))
        current = existing.get(kid)
        if not current:
            existing[kid] = row
            continue
        current_cases = [str(item) for item in current.get("evidence_cases") or []]
        for case_id in row.get("evidence_cases") or []:
            if case_id not in current_cases:
                current_cases.append(case_id)
        current["evidence_cases"] = current_cases
        current["last_updated"] = now_iso()
        current["confidence"] = min(0.95, max(float(current.get("confidence") or 0.5), float(row.get("confidence") or 0.5)) + 0.03)
        existing[kid] = current
    replace_jsonl(path, sorted(existing.values(), key=lambda item: (str(item.get("fault_class")), str(item.get("kind")), str(item.get("knowledge_id")))))


def update_memory_from_run(project_root: Path, run_dir: Path) -> dict[str, Any]:
    mem = memory_dir(project_root)
    raw = {
        "schema_version": 1,
        "run_id": run_id_from_dir(run_dir),
        "indexed_at": now_iso(),
        "run_dir": str(run_dir),
        "artifacts": artifact_paths(run_dir),
    }
    append_jsonl(mem / RAW_INDEX, raw)
    case = extract_case(project_root, run_dir)
    append_jsonl(mem / PARSED_CASES, case)
    wisdom = wisdom_from_case(case)
    merge_knowledge(project_root, wisdom)
    summary = {"raw_indexed": True, "case_id": case.get("case_id"), "fault_class": case.get("fault_class"), "wisdom_records_considered": len(wisdom)}
    write_json(run_dir / "hcc_memory_update.json", summary)
    return summary


def score_knowledge(row: dict[str, Any], query_terms: set[str], fault_class: str) -> float:
    score = 0.0
    if row.get("fault_class") == fault_class:
        score += 5.0
    blob = json.dumps(row, ensure_ascii=False).lower()
    score += sum(0.25 for term in query_terms if term and term in blob)
    score += float(row.get("confidence") or 0.0)
    if row.get("kind") == "negative":
        score += 0.2
    return score


def retrieve_repair_knowledge(project_root: Path, context: dict[str, Any], limit: int = 5) -> list[dict[str, Any]]:
    mem = memory_dir(project_root)
    rows = read_jsonl(mem / LEARNED_KNOWLEDGE)
    if not rows:
        return []
    primary = context.get("primary_failure") or {}
    selected = context.get("selected_repair_unit") or {}
    pseudo_case = {
        "scenario_id": context.get("scenario_id"),
        "failure_message": primary.get("message"),
        "changed_files": selected.get("files_to_change") or [],
    }
    fault_class = infer_fault_class(pseudo_case)
    text = " ".join(
        [
            str(context.get("scenario_id") or ""),
            str(primary.get("message") or ""),
            " ".join(str(path) for path in selected.get("files_to_change") or []),
        ]
    ).lower()
    terms = {term for term in re.findall(r"[a-z_][a-z0-9_]{2,}", text) if term not in {"the", "and", "with", "from", "error", "model"}}
    ranked = sorted(rows, key=lambda row: score_knowledge(row, terms, fault_class), reverse=True)
    useful = [row for row in ranked if score_knowledge(row, terms, fault_class) >= 1.0][:limit]
    return [
        {
            "knowledge_id": row.get("knowledge_id"),
            "kind": row.get("kind"),
            "fault_class": row.get("fault_class"),
            "recommended_strategy": row.get("recommended_strategy") or [],
            "forbidden_strategy": row.get("forbidden_strategy") or [],
            "preferred_repair_surface": row.get("preferred_repair_surface") or [],
            "validation_recipe": row.get("validation_recipe") or [],
            "risk_policy": row.get("risk_policy") or {},
            "confidence": row.get("confidence"),
            "evidence_case_count": len(row.get("evidence_cases") or []),
        }
        for row in useful
    ]
