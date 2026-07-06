"""Build a runnable benchmark suite from the dbt fault taxonomy.

The taxonomy is broader than the hand-authored scenarios. Faults with a
dedicated scenario are mapped directly. The remaining faults are mapped to the
closest runnable representative scenario so the suite can exercise every
taxonomy row while still recording that the scenario is representative rather
than a one-to-one injected fault.
"""

from __future__ import annotations

import argparse
import json
from collections import defaultdict
from pathlib import Path
from typing import Any


PROJECT_ROOT = Path(__file__).resolve().parents[2]
BENCHMARK_DIR = PROJECT_ROOT / "experiments" / "benchmark"
SCENARIO_DIR = PROJECT_ROOT / "experiments" / "scenarios"
DEFAULT_OUTPUT = BENCHMARK_DIR / "taxonomy_benchmark_suite.json"


REPRESENTATIVE_SCENARIO_BY_FAULT_ID = {
    "SQL_001": "C01_sql_syntax_model",
    "SQL_002": "C01_sql_syntax_model",
    "SQL_003": "C01_sql_syntax_model",
    "SQL_004": "C01_sql_syntax_model",
    "SQL_005": "C01_sql_syntax_model",
    "SQL_006": "C01_sql_syntax_model",
    "SQL_007": "C01_sql_syntax_model",
    "SQL_008": "C02_wrong_column_name",
    "SQL_009": "C18_wrong_model_grain",
    "SQL_010": "C02_wrong_column_name",
    "DEP_001": "T01_wrong_ref_model",
    "DEP_002": "T01_wrong_ref_model",
    "DEP_003": "C04_bad_source_declaration",
    "DEP_004": "C04_bad_source_declaration",
    "DEP_005": "C04_bad_source_declaration",
    "DEP_006": "C04_bad_source_declaration",
    "DEP_007": "T01_wrong_ref_model",
    "DEP_008": "T01_wrong_ref_model",
    "YAML_001": "C05_malformed_schema_yml",
    "YAML_002": "C05_malformed_schema_yml",
    "YAML_003": "C06_test_missing_column",
    "YAML_004": "C06_test_missing_column",
    "YAML_005": "D04_broken_relationship_order_customer",
    "YAML_006": "C06_test_missing_column",
    "YAML_008": "C05_malformed_schema_yml",
    "CFG_001": "C25_bad_dbt_project_config",
    "CFG_002": "C22_wrong_materialization",
    "CFG_003": "C22_wrong_materialization",
    "CFG_004": "C21_bad_incremental_config",
    "CFG_005": "C21_bad_incremental_config",
    "CFG_006": "C23_bad_snapshot",
    "CFG_007": "C23_bad_snapshot",
    "CFG_008": "C11_wrong_data_type",
    "CFG_009": "C25_bad_dbt_project_config",
    "CFG_010": "C24_source_freshness_fail",
    "SCHEMA_001": "C02_wrong_column_name",
    "SCHEMA_002": "S01_missing_column_order_date",
    "SCHEMA_003": "C02_wrong_column_name",
    "SCHEMA_004": "C02_wrong_column_name",
    "SCHEMA_005": "C19_wrong_metric_logic",
    "SCHEMA_006": "S01_missing_column_order_date",
    "SCHEMA_008": "C11_wrong_data_type",
    "DQ_001": "D01_null_customer_id",
    "DQ_002": "D04_broken_relationship_order_customer",
    "DQ_003": "D02_duplicate_customer_id",
    "DQ_004": "C13_duplicate_staging_data",
    "DQ_005": "D03_invalid_order_status",
    "DQ_006": "D03_invalid_order_status",
    "DQ_007": "D04_broken_relationship_order_customer",
    "DQ_008": "C16_join_fanout",
    "DQ_009": "C19_wrong_metric_logic",
    "DQ_010": "C20_wrong_time_logic",
    "TYPE_001": "C11_wrong_data_type",
    "TYPE_002": "C12_cast_failure",
    "TYPE_003": "C20_wrong_time_logic",
    "TYPE_004": "C20_wrong_time_logic",
    "TYPE_005": "D03_invalid_order_status",
    "TYPE_006": "C19_wrong_metric_logic",
    "TYPE_007": "C12_cast_failure",
    "NORM_001": "C14_unstandardized_null_values",
    "NORM_002": "C15_text_normalization_missing",
    "NORM_003": "C14_unstandardized_null_values",
    "NORM_004": "C15_text_normalization_missing",
    "NORM_005": "C15_text_normalization_missing",
    "NORM_006": "C15_text_normalization_missing",
    "NORM_007": "C13_duplicate_staging_data",
    "JOIN_001": "C16_join_fanout",
    "JOIN_002": "C17_inner_join_data_loss",
    "JOIN_003": "C18_wrong_model_grain",
    "JOIN_004": "C17_inner_join_data_loss",
    "JOIN_005": "C16_join_fanout",
    "JOIN_006": "C18_wrong_model_grain",
    "JOIN_007": "C16_join_fanout",
    "JOIN_008": "C18_wrong_model_grain",
    "LOGIC_001": "C19_wrong_metric_logic",
    "LOGIC_002": "C19_wrong_metric_logic",
    "LOGIC_003": "C19_wrong_metric_logic",
    "LOGIC_004": "C19_wrong_metric_logic",
    "LOGIC_005": "C19_wrong_metric_logic",
    "LOGIC_006": "C20_wrong_time_logic",
    "LOGIC_007": "C20_wrong_time_logic",
    "LOGIC_008": "C17_inner_join_data_loss",
    "LOGIC_009": "C18_wrong_model_grain",
    "LOGIC_010": "C18_wrong_model_grain",
    "LOGIC_011": "C20_wrong_time_logic",
    "LOGIC_012": "C19_wrong_metric_logic",
    "LOGIC_013": "C23_bad_snapshot",
    "LOGIC_014": "C16_join_fanout",
    "LOGIC_015": "C20_wrong_time_logic",
    "LOGIC_016": "C19_wrong_metric_logic",
    "LOGIC_017": "C19_wrong_metric_logic",
    "LOGIC_018": "C20_wrong_time_logic",
    "INCR_001": "C21_bad_incremental_config",
    "INCR_002": "C21_bad_incremental_config",
    "INCR_003": "C21_bad_incremental_config",
    "INCR_004": "C21_bad_incremental_config",
    "INCR_005": "C21_bad_incremental_config",
    "INCR_006": "C23_bad_snapshot",
    "INCR_007": "C23_bad_snapshot",
    "INCR_008": "C23_bad_snapshot",
    "INCR_009": "C21_bad_incremental_config",
    "INCR_010": "C21_bad_incremental_config",
    "CONTRACT_001": "S01_missing_column_order_date",
    "CONTRACT_002": "C11_wrong_data_type",
    "CONTRACT_003": "C02_wrong_column_name",
    "CONTRACT_004": "C02_wrong_column_name",
    "CONTRACT_005": "S01_missing_column_order_date",
    "CONTRACT_006": "C11_wrong_data_type",
    "CONTRACT_007": "C18_wrong_model_grain",
    "CONTRACT_008": "C11_wrong_data_type",
    "PERF_001": "C02_wrong_column_name",
    "PERF_002": "C16_join_fanout",
    "PERF_003": "C20_wrong_time_logic",
    "PERF_004": "C01_sql_syntax_model",
    "PERF_005": "C19_wrong_metric_logic",
    "PERF_006": "C16_join_fanout",
    "PERF_007": "C22_wrong_materialization",
    "DOC_001": "T01_wrong_ref_model",
    "DOC_002": "S01_missing_column_order_date",
    "DOC_003": "C05_malformed_schema_yml",
    "DOC_004": "C05_malformed_schema_yml",
    "DOC_005": "T01_wrong_ref_model",
    "TEST_001": "C06_test_missing_column",
    "TEST_002": "C19_wrong_metric_logic",
    "TEST_003": "C06_test_missing_column",
    "TEST_004": "C19_wrong_metric_logic",
    "TEST_005": "D04_broken_relationship_order_customer",
    "DUCKDB_001": "C20_wrong_time_logic",
    "DUCKDB_002": "C20_wrong_time_logic",
    "DUCKDB_003": "C12_cast_failure",
    "DUCKDB_004": "C20_wrong_time_logic",
    "DUCKDB_005": "C12_cast_failure",
    "DUCKDB_006": "C12_cast_failure",
    "INGEST_001": "S01_missing_column_order_date",
    "INGEST_002": "S01_missing_column_order_date",
    "INGEST_003": "S01_missing_column_order_date",
    "INGEST_004": "S01_missing_column_order_date",
    "INGEST_005": "D02_duplicate_customer_id",
    "INGEST_006": "D02_duplicate_customer_id",
    "INGEST_007": "S01_missing_column_order_date",
    "INGEST_008": "C24_source_freshness_fail",
    "INGEST_009": "C24_source_freshness_fail",
    "MACRO_001": "C01_sql_syntax_model",
    "MACRO_002": "C01_sql_syntax_model",
    "MACRO_003": "T01_wrong_ref_model",
    "MACRO_004": "T01_wrong_ref_model",
    "MACRO_005": "C06_test_missing_column",
    "MACRO_006": "C04_bad_source_declaration",
    "MACRO_007": "C04_bad_source_declaration",
    "MACRO_008": "C11_wrong_data_type",
    "JINJA_001": "C01_sql_syntax_model",
    "JINJA_002": "C01_sql_syntax_model",
    "JINJA_003": "C01_sql_syntax_model",
    "JINJA_004": "C01_sql_syntax_model",
    "JINJA_005": "T01_wrong_ref_model",
    "JINJA_006": "C01_sql_syntax_model",
    "JINJA_008": "C25_bad_dbt_project_config",
}


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def scenario_is_runnable(scenario_id: str) -> bool:
    scenario_path = SCENARIO_DIR / scenario_id
    return scenario_path.is_dir() and (scenario_path / "apply.ps1").exists()


def scenario_payload(scenario_id: str, truth: dict[str, Any], materialization_kind: str) -> dict[str, Any]:
    return {
        "scenario_id": scenario_id,
        "runnable": scenario_is_runnable(scenario_id),
        "category": truth.get("category"),
        "root_cause": truth.get("root_cause"),
        "allowed_surfaces": truth.get("allowed_surfaces", []),
        "expected_repair": truth.get("expected_repair"),
        "materialization_kind": materialization_kind,
    }


def build_suite(taxonomy_path: Path, ground_truth_path: Path, include_representatives: bool = False) -> dict[str, Any]:
    taxonomy = read_json(taxonomy_path)
    ground_truth = read_json(ground_truth_path)
    scenarios = ground_truth.get("scenarios", {})

    scenarios_by_fault: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for scenario_id, truth in sorted(scenarios.items()):
        fault_id = str(truth.get("fault_id") or "")
        if not fault_id:
            continue
        scenarios_by_fault[fault_id].append(scenario_payload(scenario_id, truth, "direct"))

    cases: list[dict[str, Any]] = []
    for fault in taxonomy.get("faults", []):
        fault_id = str(fault.get("id") or "")
        mapped = scenarios_by_fault.get(fault_id, [])
        representative_scenario_id = REPRESENTATIVE_SCENARIO_BY_FAULT_ID.get(fault_id, "")
        if include_representatives and not mapped and representative_scenario_id:
            representative_truth = scenarios.get(representative_scenario_id, {})
            mapped = [scenario_payload(representative_scenario_id, representative_truth, "representative")]
        runnable = [item for item in mapped if item.get("runnable")]
        materialized = bool(runnable)
        cases.append(
            {
                "fault_id": fault_id,
                "group": fault.get("group"),
                "name": fault.get("name"),
                "generation_mode": fault.get("generation_mode"),
                "expected_signals": fault.get("expected_signals", []),
                "taxonomy_validation": fault.get("validation", []),
                "repair_surface": fault.get("repair_surface", []),
                "materialized": materialized,
                "status": "materialized" if materialized else "not_materialized",
                "scenario_variants": runnable,
                "unrunnable_mapped_scenarios": [item for item in mapped if not item.get("runnable")],
                "skip_reason": "" if materialized else "No direct scenario/apply.ps1 exists for this taxonomy fault yet.",
            }
        )

    taxonomy_fault_ids = {str(fault.get("id") or "") for fault in taxonomy.get("faults", [])}
    for fault_id in sorted(set(scenarios_by_fault) - taxonomy_fault_ids):
        mapped = scenarios_by_fault[fault_id]
        runnable = [item for item in mapped if item.get("runnable")]
        cases.append(
            {
                "fault_id": fault_id,
                "group": "ground-truth-only",
                "name": f"Ground-truth scenario not listed in fault_taxonomy.json: {fault_id}",
                "generation_mode": "hand_authored_scenario",
                "expected_signals": [],
                "taxonomy_validation": [],
                "repair_surface": [],
                "materialized": bool(runnable),
                "status": "materialized_ground_truth_only" if runnable else "not_materialized",
                "scenario_variants": runnable,
                "unrunnable_mapped_scenarios": [item for item in mapped if not item.get("runnable")],
                "skip_reason": "" if runnable else "Ground-truth scenario exists but no runnable apply.ps1 was found.",
            }
        )

    materialized_count = sum(1 for item in cases if item["materialized"])
    runnable_variant_count = sum(len(item["scenario_variants"]) for item in cases)
    direct_count = sum(
        1
        for item in cases
        if any(variant.get("materialization_kind") == "direct" for variant in item["scenario_variants"])
    )
    representative_count = sum(
        1
        for item in cases
        if item["materialized"] and not any(variant.get("materialization_kind") == "direct" for variant in item["scenario_variants"])
    )
    return {
        "schema_version": 1,
        "source_taxonomy": str(taxonomy_path.relative_to(PROJECT_ROOT)).replace("\\", "/"),
        "source_ground_truth": str(ground_truth_path.relative_to(PROJECT_ROOT)).replace("\\", "/"),
        "note": "Direct cases have one-to-one injected scenarios. Representative cases are included only when --include-representatives is used.",
        "counts": {
            "taxonomy_faults": len(taxonomy.get("faults", [])),
            "suite_cases": len(cases),
            "materialized_faults": materialized_count,
            "not_materialized_faults": len(cases) - materialized_count,
            "direct_materialized_cases": direct_count,
            "representative_materialized_cases": representative_count,
            "runnable_scenario_variants": runnable_variant_count,
        },
        "cases": cases,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Build taxonomy benchmark suite metadata.")
    parser.add_argument("--taxonomy", default=str(BENCHMARK_DIR / "fault_taxonomy.json"))
    parser.add_argument("--ground-truth", default=str(BENCHMARK_DIR / "scenario_ground_truth.json"))
    parser.add_argument("--output", default=str(DEFAULT_OUTPUT))
    parser.add_argument("--include-representatives", action="store_true")
    args = parser.parse_args()

    suite = build_suite(Path(args.taxonomy), Path(args.ground_truth), include_representatives=args.include_representatives)
    write_json(Path(args.output), suite)
    print(
        json.dumps(
            {
                "output": str(Path(args.output).resolve()),
                **suite["counts"],
            },
            indent=2,
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()
