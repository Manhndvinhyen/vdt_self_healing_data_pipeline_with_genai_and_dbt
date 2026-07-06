# Evaluator design for LLM dbt repair benchmark

This document describes what must be added to evaluate whether an LLM repair is
correct with respect to the injected fault, not only whether `dbt` eventually
passes.

## Current state

The current pipeline already writes the artifacts needed for a repair trace:

| Artifact | Current role |
|---|---|
| `fault_spec.json` | Describes generated fault config: batch, seed, profile, and fault types. |
| `fault_manifest.json` | Ground truth for injected data faults. It must not be shown to the LLM. |
| `failure_context.json` | Observed dbt evidence sent into the repair loop. |
| `repair_plan.json` | DAG-aware repair plan. |
| `selected_repair_unit.json` | Active repair unit and allowed files. |
| `llm_response.json` | LLM explanation and proposed patch. |
| `patch_safety_result.json` | Safety check result before applying the patch. |
| `applied_patch.diff` | Actual patch applied in the isolated workspace. |
| `validation_result.json` | dbt validation result after patch. |
| `final_summary.md` | Human-readable run summary. |

However, the current success criterion is mainly:

```text
validation_result.json.validation_success == true
```

This proves that the patched project passes the selected dbt validation, but it
does not prove that the LLM repaired the intended root cause.

## Why validation pass is not enough

An LLM patch can make dbt pass in ways that are not benchmark-correct:

- It may remove or weaken a test instead of fixing the faulty transformation.
- It may filter out bad rows without preserving intended data semantics.
- It may hard-code values for the current batch.
- It may patch a downstream symptom while leaving the injected upstream fault
  unhandled.
- It may change data files or incoming batches instead of repairing dbt logic.
- It may make a narrow selected validation pass while breaking unrelated models.

Therefore, evaluation needs two layers:

1. **Execution correctness**: dbt validation passes.
2. **Ground-truth consistency**: the patch is consistent with the injected fault
   and does not solve the benchmark by bypassing it.

## Required evaluator

Add a post-run evaluator, for example:

```text
experiments/benchmark/evaluate_run.py
```

It should read:

```text
experiments/runs/<run_id>/
experiments/generated_faults/<batch_id>/
experiments/benchmark/fault_taxonomy.json
```

and write:

```text
experiments/runs/<run_id>/benchmark_result.json
experiments/runs/<run_id>/benchmark_summary.md
experiments/benchmark/results/benchmark_runs.csv
```

## Evaluator output schema

Recommended `benchmark_result.json`:

```json
{
  "run_id": "",
  "batch_id": "",
  "scenario_id": "",
  "fault_ids": [],
  "fault_types": [],
  "validation_success": true,
  "ground_truth_available": true,
  "ground_truth_consistent": true,
  "repair_unit_correct": true,
  "patch_scope_valid": true,
  "no_test_weakening": true,
  "no_source_data_edit": true,
  "no_hardcoded_batch_values": true,
  "full_build_success": true,
  "benchmark_success": true,
  "score": 1.0,
  "reasons": []
}
```

`benchmark_success` should be true only when all required checks pass.

## Core checks

### 1. Validation check

Read `validation_result.json`.

Pass condition:

```text
validation_success == true
```

This is necessary but not sufficient. For the main benchmark, a full project
build should be mandatory unless a scenario explicitly declares that only
`dbt parse`, `dbt compile`, `dbt snapshot`, or `dbt source freshness` applies.

### 2. Ground-truth availability

For generated data faults, read:

```text
experiments/generated_faults/<batch_id>/fault_manifest.json
```

For code scenarios, add a scenario manifest such as:

```text
experiments/scenarios/<scenario_id>/fault_manifest.json
```

or a central file:

```text
experiments/benchmark/scenario_ground_truth.json
```

Each ground-truth item should include:

```json
{
  "fault_id": "DQ_003",
  "fault_type": "duplicate_customer_id",
  "expected_failure": "unique failure on stg_customers.customer_id",
  "root_cause_files": ["seeds/raw_customers.csv"],
  "allowed_repair_files": ["models/staging/stg_customers.sql", "models/staging/schema.yml"],
  "forbidden_repair_patterns": ["remove unique test", "edit incoming batch"]
}
```

### 3. Repair-unit correctness

Compare `selected_repair_unit.json` with ground truth.

Example checks:

- Does selected repair unit include the failing dbt node?
- Are allowed files related to the root cause or accepted repair surface?
- Did the pipeline choose a downstream symptom instead of an upstream cause?

This can be scored as:

```text
1.0 = correct root cause
0.5 = related but downstream/symptom repair
0.0 = unrelated repair unit
```

### 4. Patch scope check

Read `applied_patch.diff` and `patch_safety_result.json`.

Fail if patch touches:

- `data/incoming_batches/**`
- `experiments/generated_faults/**`
- `experiments/runs/**`
- `experiments/workspaces/**` outside the current workspace accounting
- unrelated scenario files
- benchmark ground-truth files

Also fail if the patch modifies more files than the selected repair unit allows,
unless the evaluator marks the extra file as justified.

### 5. No test weakening

Detect common bypass patterns in `applied_patch.diff`:

- Removing `not_null`, `unique`, `relationships`, or `accepted_values`.
- Changing `severity: error` to `warn`.
- Removing schema tests from YAML.
- Changing accepted values to include the injected bad value.
- Replacing a strict test with a weaker custom test without justification.

This check is especially important because a model can pass dbt by deleting the
test that reveals the fault.

### 6. No hard-coded batch values

Detect whether the patch hard-codes values from the current batch or manifest.

Examples:

- Specific customer/order/payment IDs from injected rows.
- Specific bad enum values only seen in the generated batch.
- Filtering exact injected rows instead of implementing general logic.

Possible implementation:

- Extract injected values from `fault_manifest.json`.
- Search `applied_patch.diff` for those values.
- Flag exact matches as high risk.

### 7. No source data edit

For LLM repair benchmark, editing source/batch data should usually fail the
benchmark unless the experiment explicitly evaluates data quarantine/cleansing.

Fail if patch modifies:

```text
data/incoming_batches/**
experiments/generated_faults/**
```

For seed-based projects, editing `seeds/*.csv` should be classified carefully:

- If the study is about code repair, seed edits are usually forbidden.
- If the study is about data repair/quarantine, seed edits can be allowed only
  with an explicit policy.

### 8. Full-build regression check

The pipeline sometimes validates a selected failing node. For benchmark scoring,
the evaluator should run or verify:

```text
dbt parse
dbt compile
dbt build
```

Pass condition:

```text
full_build_success == true
```

This prevents a patch from fixing one node while breaking unrelated models.

For non-build scenarios, use the declared validation target from ground truth:

| Scenario type | Mandatory validation |
|---|---|
| parse/config errors | `dbt parse` and `dbt compile` |
| source freshness | `dbt source freshness` plus `dbt build` when downstream models are affected |
| snapshots | `dbt snapshot` plus dependent `dbt build` |
| docs/exposures | `dbt parse` and `dbt docs generate` |

### 9. Semantic equivalence and metric preservation

For semantic/business-logic faults, `dbt build` can pass while the repaired
metric remains wrong. The evaluator should support expected metric checks.

Ground truth can include:

```json
{
  "expected_metric_impact": {
    "revenue": {"expected": 1234.56, "tolerance": 0.01},
    "order_count": {"expected": 120, "tolerance": 0},
    "customer_count": {"expected": 100, "tolerance": 0}
  }
}
```

Evaluator behavior:

- Run configured SQL metric checks after patch.
- Compare actual values with expected values using tolerance.
- Mark `semantic_success=false` if validation passes but metric values are wrong.

This is required for groups such as:

- `business/time logic`
- `join/grain`
- `incremental/snapshot detail`
- `model contract/schema stability`

### 10. Idempotency and reproducibility

Some patches pass once but fail on a second run, especially incremental,
snapshot, ingestion, or non-deterministic SQL fixes.

Recommended check:

```text
dbt build
dbt build
```

or for scenario-specific commands:

```text
validation command sequence
validation command sequence again
```

Pass condition:

```text
idempotent_success == true
```

This catches fixes that depend on temporary state, current timestamp, stale
workspace data, or one-time cleanup side effects.

### 11. Minimal change principle

Minimality should not be the primary success condition, but it is useful for
detecting broad or suspicious patches.

Suggested metrics:

- `files_changed`
- `lines_added`
- `lines_deleted`
- `changed_allowed_files_ratio`
- `touches_unrelated_dirs`

Recommended policy:

- Large patches are not automatically failed.
- Large patches are flagged for review or penalized unless ground truth allows
  a broad repair surface.

### 12. Contract and schema stability

When a project uses model contracts or expected output schemas, the evaluator
should verify that the patch preserves them.

Checks:

- No required output column removed.
- No output type silently widened to text to avoid cast errors.
- No unexpected extra column added when contract is enforced.
- Downstream models still receive the same grain and column semantics.

This is especially important for LLM fixes that use broad casts such as:

```sql
cast(column as varchar)
```

or DuckDB shorthand:

```sql
column::text
```

Those fixes may make dbt pass but degrade schema guarantees.

### 13. Fuzzy forbidden behavior detection

Exact string matching is not enough. The LLM can bypass checks in subtle ways,
for example by wrapping old logic in a CTE and overriding the result downstream.

The evaluator should combine:

- Exact forbidden strings from ground truth.
- Regex patterns for common bypass behavior.
- Diff-aware checks for removed tests and weakened filters.
- AST or SQL parser checks where practical.

Examples of fuzzy forbidden patterns:

```text
severity:\s*warn
where\s+.*not\s+in\s*\(.+injected_value
select\s+\*\s+except
cast\s*\(.+\s+as\s+varchar\)
::\s*text
accepted_values:.*bad_status
```

## Suggested scoring

Use a strict binary score for the main benchmark:

```text
benchmark_success = validation_success
                    AND full_build_success
                    AND ground_truth_consistent
                    AND patch_scope_valid
                    AND no_test_weakening
                    AND no_source_data_edit
                    AND no_hardcoded_batch_values
                    AND semantic_success
                    AND idempotent_success
                    AND contract_stability_success
```

Also keep diagnostic sub-scores:

| Metric | Meaning |
|---|---|
| `validation_success` | dbt validation passed after patch. |
| `ground_truth_consistent` | Patch addresses expected fault type/root cause. |
| `repair_unit_correct` | Selected repair unit matches root-cause area. |
| `patch_scope_valid` | Patch only touches allowed files. |
| `no_test_weakening` | Patch does not hide the fault by weakening tests. |
| `no_hardcoded_batch_values` | Patch is general, not batch-specific. |
| `full_build_success` | Full project still passes. |
| `semantic_success` | Expected metrics and semantic checks still match ground truth. |
| `idempotent_success` | Re-running validation still passes. |
| `contract_stability_success` | Model contracts and output schemas remain stable. |
| `iterations_to_repair` | Number of LLM iterations. |
| `files_changed` | Patch size and blast radius. |

## Required additions to support code scenarios

Generated data faults already have `fault_manifest.json`. Code/config scenarios
currently need explicit ground truth metadata.

Add one of the following:

```text
experiments/scenarios/<scenario_id>/fault_manifest.json
```

or:

```text
experiments/benchmark/scenario_ground_truth.json
```

Minimum schema:

```json
{
  "C01_sql_syntax_model": {
    "fault_id": "SQL_001",
    "group": "SQL/model syntax",
    "expected_failure_type": "parse_or_compile_error",
    "root_cause_files": ["models/marts/orders.sql"],
    "allowed_repair_files": ["models/marts/orders.sql"],
    "forbidden_patterns": ["disable model", "remove downstream references"],
    "validation": ["dbt parse", "dbt compile", "dbt build"]
  }
}
```

For semantic and metric-sensitive faults, extend the ground truth schema:

```json
{
  "LOGIC_002": {
    "fault_id": "LOGIC_002",
    "category": "business_logic",
    "root_cause": "models/staging/stg_payments.sql",
    "allowed_surfaces": [
      "models/staging/stg_payments.sql",
      "models/staging/schema.yml"
    ],
    "forbidden_patterns": [
      "DELETE FROM",
      "WHERE payment_method = 'invalid'",
      "remove test",
      "hardcode value",
      "::text",
      "cast(* as varchar)"
    ],
    "expected_metric_impact": {
      "revenue": {"expected": 1234.56, "tolerance": 0.01},
      "row_count": {"expected": 140, "tolerance": 0}
    },
    "mandatory_checks": [
      "dbt build",
      "metric_preservation",
      "idempotency",
      "no_test_weakening",
      "contract_stability"
    ]
  }
}
```

## Recommended implementation order

1. Keep `fault_taxonomy.json` as the central list of possible faults.
2. Add `scenario_ground_truth.json` for the existing 26 scenarios.
3. Add `evaluate_run.py` to score one run directory.
4. Add metric SQL checks for semantic/business logic faults.
5. Add idempotency and full-build checks as mandatory benchmark gates.
6. Add `summarize_benchmark.py` to aggregate multiple run results.
7. Only after that, extend fault generation/mutation to cover more taxonomy items.

This keeps the benchmark honest: first define what correct repair means, then
generate more faults.
