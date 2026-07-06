# DAG-based LLM Repair Flow

This document describes the intended self-healing flow for dbt failures.

## Goal

Move from one large LLM patch attempt to a repair loop that:

- diagnoses visible dbt failures,
- maps failures to dbt nodes and files,
- groups related failures into repair units,
- orders repair units by dbt DAG/dependency order,
- repairs one unit at a time,
- validates and rebuilds the diagnosis after every repair.

## High-level Flow

```text
dbt command fails
-> collect dbt artifacts and command output
-> build diagnosis.json
-> build dependency_impact.json from failed dbt DAG relationships
-> build suppressed_symptoms.json for downstream failures blocked by failed upstream nodes
-> build repair_plan.json from dbt DAG
-> select one repair unit
-> call LLM with focused context
-> LLM returns JSON with edits and/or diff
-> apply structured edits first, fallback to diff
-> validate selected repair unit
-> rerun/rebuild context
-> repeat until pass or MaxIterations is exhausted
```

## Exact Current Execution Flow

The current implementation is a hybrid pipeline:

- rule/code builds the diagnosis, DAG ordering, repair plan, selected repair unit, and file context;
- LLM builds the repair response: root cause explanation, structured edits, and/or fallback diff;
- rule/code applies the repair and validates it.

In short:

```text
dbt artifacts/logs
-> rule-built diagnosis.json
-> rule-built dependency_impact.json
-> rule-built suppressed_symptoms.json
-> rule-built repair_plan.json
-> rule-built selected_repair_unit.json
-> rule-built failure_context.json
-> LLM-built llm_response.json
-> rule-applied structured_edits.json or generated_patch.diff
-> rule-run validation_result.json
```

## Rule-built Files

These files are created deterministically by Python code in `experiments/agent/llm_patch_pipeline.py`.

### `failure_context.json`

Built by:

```text
build_failure_context()
```

Inputs:

```text
run_results.json
manifest.json
dbt.log
dbt command output
seed/working_raw scans
previous repair feedback, if any
```

What it contains:

```text
primary_failure
extra_failures
failing_nodes
relevant_dbt_log_excerpt
patch_source_files
diagnosis
repair_plan
selected_repair_unit
available_dbt_models
suspected_invalid_rows
validation_command_history
```

Role:

This is the full structured context passed into the LLM prompt on the first attempt for an iteration.

It also carries:

```text
dependency_impact
suppressed_symptoms
files_allowed_to_change
files_read_only
```

The LLM is only allowed to modify `files_allowed_to_change`. Files in `files_read_only` are included only so the model can understand downstream symptoms without repairing them directly.

### `project_status_summary.json`

Built by:

```text
ensure_project_status_summary()
build_project_status_summary()
```

Inputs:

```text
failure_context.json
pipeline state
command history
```

Role:

This is a stable run-level summary. It is created once per run and reused in retry prompts so later calls do not need the full context again.

### `diagnosis.json`

Built by:

```text
build_diagnosis_and_repair_plan()
```

Inputs:

```text
failures extracted from run_results.json / dbt.log / command output
manifest.json
workspace files
```

Each diagnosis item includes:

```json
{
  "error_id": "ERR_001",
  "unique_id": "...",
  "failure_type": "...",
  "status": "...",
  "dbt_nodes": [],
  "file_candidates": [],
  "dag_rank": 0,
  "blocking": false,
  "evidence": "...",
  "root_cause_hypothesis": ""
}
```

How it is built:

- If dbt provides a model/test node, the pipeline maps the failure to that node.
- If a test fails, the pipeline maps it to the model it depends on.
- If dbt returns an unknown parse/config error, the pipeline marks it as blocking and adds config/schema candidate files.
- Evidence comes from dbt error messages and command/log snippets.

Important: this file is currently rule-built, not LLM-built.

### `dependency_impact.json`

Built by:

```text
build_dependency_impact()
```

Inputs:

```text
diagnosis items
manifest.json
```

What it contains:

```json
{
  "items": [
    {
      "error_id": "ERR_001",
      "unique_id": "model.xxx.stg_orders",
      "dbt_nodes": ["model.xxx.stg_orders"],
      "failed_upstream_error_ids": [],
      "failed_upstream_nodes": [],
      "failed_downstream_error_ids": ["ERR_002"],
      "failed_downstream_nodes": ["model.xxx.fct_orders"],
      "has_failed_upstream": false,
      "has_failed_downstream": true,
      "is_potential_root_cause": true,
      "is_potential_downstream_symptom": false,
      "reason": "This failed node has downstream failed nodes and no failed upstream node."
    }
  ]
}
```

How it is built:

- For each visible diagnosis error, the pipeline maps the error to `dbt_nodes`.
- It uses `manifest.json` and `depends_on.nodes` to compute transitive upstream nodes.
- If another failed node is upstream of the current failed node, the current error is marked as a potential downstream symptom.
- If the current failed node has failed downstream nodes and no failed upstream nodes, it is marked as a potential root-cause candidate.
- Blocking parse/config errors remain active even when they do not map cleanly to a DAG node.

This file is advisory and rule-built. It does not claim a final root cause.

### `suppressed_symptoms.json`

Built by:

```text
build_suppressed_symptoms()
```

Inputs:

```text
diagnosis items
dependency_impact.json
```

What it contains:

```json
{
  "suppressed_errors": [
    {
      "error_id": "ERR_002",
      "unique_id": "model.xxx.fct_orders",
      "suppressed_by_error_ids": ["ERR_001"],
      "suppressed_by_nodes": ["model.xxx.stg_orders"],
      "reason": "This error is downstream of a currently failing upstream node.",
      "reactivate_if": "After rerun, this error still appears while the upstream suppressor error no longer appears."
    }
  ]
}
```

Role:

Suppression is temporary and per iteration. The suppressed error stays visible in `diagnosis.json`, but it is not converted into an active repair unit for the current iteration. After validation/rerun, the pipeline rebuilds diagnosis, dependency impact, and suppression from fresh dbt artifacts. If the upstream suppressor disappears and the downstream error still fails, the downstream error becomes active again.

### `repair_plan.json`

Built by:

```text
build_diagnosis_and_repair_plan()
```

Inputs:

```text
diagnosis items
manifest.json DAG
file candidates
failure types
```

Each repair unit includes:

```json
{
  "unit_id": "RU_001",
  "kind": "...",
  "error_ids": ["ERR_001"],
  "dbt_nodes": [],
  "files_to_change": [],
  "dag_rank": 0,
  "blocking": false,
  "why_grouped": "...",
  "validation_commands": []
}
```

How DAG rank is computed:

```text
manifest_node_rank()
```

The logic is recursive:

```text
node with no dependencies -> rank 0
node with dependencies -> 1 + max(rank of upstream dependencies)
```

How repair units are grouped:

```text
dag_rank + dbt_nodes + file_candidates + failure_type
```

Only active, non-suppressed diagnosis items are grouped into repair units.

How repair units are ordered:

```text
blocking units first
then potential upstream/root-cause candidates
then lower dag_rank first
then unit_id
```

Each repair unit may include:

```json
{
  "unit_id": "RU_001",
  "kind": "model_failure",
  "error_ids": ["ERR_001"],
  "suppressed_related_error_ids": ["ERR_002"],
  "dbt_nodes": ["model.xxx.stg_orders"],
  "files_to_change": ["models/staging/stg_orders.sql"],
  "dag_rank": 1,
  "blocking": false,
  "potential_root_cause": true,
  "why_grouped": "Selected as active upstream candidate. Downstream errors ERR_002 are suppressed for this iteration.",
  "validation_commands": ["dbt build --select stg_orders+"]
}
```

Role:

This file decides which logical repair groups exist and in what order they should be attempted.

### `selected_repair_unit.json`

Built by:

```text
build_diagnosis_and_repair_plan()
```

How it is selected:

```text
selected = first repair unit after sorting
```

Role:

Only this selected repair unit is sent to the LLM for repair in the current iteration.

### `patch_source_files`

Stored inside:

```text
failure_context.json
```

Built by:

```text
patch_source_files()
failure_file_candidates()
config_candidate_files()
collect_file_content()
```

How it is built:

- first, collect files related to dbt failures;
- then add files from the selected repair unit;
- if the failure is parse/config/unknown, also add likely config/schema files:

```text
dbt_project.yml
models/schema.yml
models/staging/schema.yml
models/sources.yml
models/staging/sources.yml
```

Role:

These are the exact file contents LLM should base its repair on.

### `structured_edits.json`

Built by rule/code after receiving LLM output.

Built by:

```text
apply_structured_edits_to_workspace()
```

Inputs:

```text
llm_response.json -> edits[]
workspace files
allowed path rules
supported operation rules
```

Role:

Records whether structured edits were accepted and which files were touched.

Supported operations:

```text
replace_exact
delete_exact_line
insert_after_exact
insert_before_exact
```

### `generated_patch.diff`

Can be built in two ways:

1. If LLM returns `patch_unified_diff`, it is copied from LLM output.
2. If structured edits are applied, Python generates an audit diff from before/after file contents.

Role:

Audit trail for what changed.

### `patch_safety_result.json`

Built by:

```text
check_patch_safety()
validate_patch_safety()
```

Role:

Determines whether a diff patch is safe to apply.

For structured edits, the pipeline writes a passing safety result after deterministic edit validation succeeds.

### `validation_result.json`

Built by:

```text
run_validation()
```

Inputs:

```text
repair_target
files touched
selected dbt node
validation strategy
```

Role:

Records validation commands and success/failure after applying the repair.

## LLM-built Files

These files contain content returned by the LLM.

### `llm_request.json`

Built by rule/code, but contains the exact prompt sent to LLM.

Built by:

```text
generate_patch()
build_llm_prompt()
build_llm_feedback_prompt()
build_llm_retry_prompt()
```

Role:

Audit of the LLM input.

### `llm_response.json`

Built from LLM output.

Expected schema:

```json
{
  "root_cause": "",
  "failure_type": "",
  "repair_target": "",
  "files_to_change": [],
  "edits": [],
  "patch_unified_diff": "",
  "assumptions": [],
  "risks": [],
  "validation_plan": []
}
```

Role:

This is the LLM's repair proposal for the selected repair unit.

Important:

- LLM does not currently build the global `diagnosis.json`.
- LLM does not currently build the global `repair_plan.json`.
- LLM only repairs the selected repair unit prepared by rule/code.

### `patch_unified_diff`

This is a field inside `llm_response.json`.

If structured edits are absent or invalid, the pipeline falls back to this diff.

## What Happens Per Iteration

Each iteration does:

```text
1. build_failure_context()
2. build diagnosis.json / repair_plan.json / selected_repair_unit.json
3. put selected repair unit files into patch_source_files
4. generate_patch() calls LLM
5. normalize llm_response.json
6. try apply_structured_edits_to_workspace()
7. if no valid edits, validate/apply patch_unified_diff
8. run_validation()
9. if validation fails, save repair_feedback_for_next_iteration.json
10. next iteration rebuilds diagnosis and repair plan from fresh artifacts
```

## Current Limitations

The current DAG repair planner is still simple:

- It computes DAG rank from upstream dependencies.
- It groups by `dag_rank + dbt_nodes + file_candidates + failure_type`.
- It does not yet fully suppress downstream symptoms when an upstream failure already explains them.
- It does not yet use LLM as a global diagnosis planner.
- It repairs one selected repair unit per iteration.

This is intentional for safety: small repair units are easier to validate and less likely to produce overly broad patches.

## Trigger

Use the dbt wrapper:

```powershell
.\experiments\scripts\dbt_with_llm.ps1 build -MaxIterations 20
```

For all scenario faults in one run:

```powershell
.\experiments\scripts\run_llm_patch_all_scenarios.ps1 -MaxIterations 20
```

## Main Code Files

```text
experiments/agent/llm_patch_pipeline.py
experiments/scripts/dbt_with_llm.ps1
experiments/scripts/run_llm_patch_all_scenarios.ps1
```

## Artifacts

All artifacts are written under:

```text
experiments/runs/<run_id>/
```

Important files:

```text
failure_context.json
project_status_summary.json
diagnosis.json
repair_plan.json
selected_repair_unit.json
llm_request.json
llm_response.json
structured_edits.json
generated_patch.diff
patch_safety_result.json
validation_result.json
final_summary.md
```

Each iteration also writes:

```text
iteration_<n>_failure_context.json
iteration_<n>_diagnosis.json
iteration_<n>_repair_plan.json
iteration_<n>_selected_repair_unit.json
iteration_<n>_llm_request.json
iteration_<n>_llm_response.json
iteration_<n>_structured_edits.json
iteration_<n>_generated_patch.diff
iteration_<n>_validation_result.json
```

## Diagnosis

`diagnosis.json` is the normalized list of visible dbt failures.

Each error includes:

```json
{
  "error_id": "ERR_001",
  "unique_id": "model.jaffle_shop.customers",
  "failure_type": "model_failure",
  "dbt_nodes": ["model.jaffle_shop.customers"],
  "file_candidates": ["models/customers.sql", "models/schema.yml"],
  "dag_rank": 3,
  "blocking": false,
  "evidence": "...",
  "root_cause_hypothesis": ""
}
```

For parse/config failures where dbt cannot provide a node or file path, the pipeline adds config/schema candidates such as:

```text
dbt_project.yml
models/schema.yml
models/staging/schema.yml
```

## Repair Plan

`repair_plan.json` groups diagnosis items into repair units.

Repair units are ordered primarily by:

```text
blocking parse/config errors first
then upstream dbt DAG nodes
then downstream dbt DAG nodes
```

Example:

```json
{
  "unit_id": "RU_001",
  "kind": "model_failure",
  "error_ids": ["ERR_001"],
  "dbt_nodes": ["model.jaffle_shop.customers"],
  "files_to_change": ["models/customers.sql", "models/schema.yml"],
  "dag_rank": 3,
  "blocking": false,
  "why_grouped": "Grouped by dbt DAG node, candidate files, and failure type.",
  "validation_commands": ["dbt build --select customers+"]
}
```

## LLM Response

The LLM still returns one JSON object, but it now supports structured edits in addition to diff:

```json
{
  "root_cause": "",
  "failure_type": "",
  "repair_target": "dbt_model",
  "files_to_change": [],
  "edits": [],
  "patch_unified_diff": "",
  "assumptions": [],
  "risks": [],
  "validation_plan": []
}
```

Supported structured edit operations:

```text
replace_exact
delete_exact_line
insert_after_exact
insert_before_exact
```

Example:

```json
{
  "file": "dbt_project.yml",
  "operation": "delete_exact_line",
  "match": "models: ["
}
```

The pipeline applies `edits` first. If no valid edits are supplied, it falls back to `patch_unified_diff`.

## Expected Result

The system should become more stable for:

- config/parse errors,
- multi-file model contract errors,
- upstream/downstream dbt DAG failures,
- all-scenarios runs where many faults exist at once.

The target behavior is not to fix every visible failure in one huge patch. The target behavior is to repair one DAG-ordered unit, validate, rebuild diagnosis, then continue.
