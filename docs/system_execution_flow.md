# System Execution Flow

This project now uses an LLM-generated patching architecture for dbt self-healing experiments. The LLM no longer only diagnoses a failure or chooses a fixed repair handler. It receives a deterministic, compact `failure_context.json` and must return a real unified diff patch.

All mutation happens in an isolated workspace for each experiment run:

```text
experiments/workspaces/<run_id>/
```

Reports are written to:

```text
experiments/runs/<run_id>/
```

The source repository is copied into the workspace and is not patched directly.

## Old Architecture

The previous self-healing flow used known benchmark scenarios and controlled repair handlers.

```text
scenario_id
-> restore baseline in main repo
-> apply known fault in main repo
-> run dbt
-> diagnose with LLM
-> choose/apply controlled repair handler
-> validate
```

Examples of old components:

- `experiments/agent/dbt_error_agent.py`: diagnosis-oriented LLM call.
- `experiments/agent/dbt_fix_agent.py`: hard-coded handlers such as changing a wrong `ref`, removing duplicate IDs, or replacing invalid statuses.
- `experiments/scripts/heal_scenario.ps1`: wrapper for the controlled repair path.
- `scripts/ingestion/run_ingestion_simulation.ps1`: older batch simulation that can call deterministic quarantine repair directly.

These components are now deprecated or bypassed by the new runner. They may remain for historical comparison, but the LLM-generated patch runner does not import or call them.

## New Architecture

The active runner is:

```text
experiments/agent/llm_patch_pipeline.py
```

PowerShell wrappers:

```text
experiments/scripts/run_llm_patch_scenario.ps1
experiments/scripts/run_llm_patch_batch.ps1
```

The new flow is:

```text
run_id
-> create isolated workspace
-> run fault injection or batch ingestion inside workspace
-> run dbt inside workspace
-> collect artifacts into experiments/runs/<run_id>/
-> build compact failure_context.json
-> retrieve relevant HCC repair wisdom when available
-> call Ollama/qwen2.5-coder:7b for JSON patch response
-> write generated_patch.diff
-> validate patch safety deterministically
-> apply patch only inside workspace if safe
-> run real dbt validation
-> write repair guard / HiL risk report
-> retry with fresh artifacts if validation fails
-> update HCC memory from the completed run
-> save final report
```

## Component Responsibilities

`llm_patch_pipeline.py` owns run creation, workspace copy, command execution, report writing, retry orchestration, and final summaries.

The deterministic failure context builder reads dbt artifacts and related source files, then writes a minimal `failure_context.json`. It does not pass the full manifest, full run results, full dbt log, or full project to the LLM.

The LLM patch generator calls Ollama at `http://localhost:11434/api/generate` by default with model `qwen2.5-coder:7b`. The response must follow this schema:

```json
{
  "root_cause": "",
  "failure_type": "",
  "repair_target": "dbt_model | schema_yml | source_yml | macro | ingestion_script | quarantine_logic | validation_logic | config | no_safe_patch",
  "files_to_change": [],
  "patch_unified_diff": "",
  "assumptions": [],
  "risks": [],
  "validation_plan": []
}
```

The patch safety validator rejects unsafe or unrelated diffs before any apply step.

The patch applier uses `git apply` in the isolated workspace only.

The validation runner executes dbt commands for the changed target and records real exit codes. The system cannot claim success unless validation passes.

The HCC memory layer records each run at three levels:

- raw artifact index in `experiments/memory/raw_index.jsonl`
- parsed case summaries in `experiments/memory/parsed_cases.jsonl`
- reusable learned repair wisdom in `experiments/memory/learned_knowledge.jsonl`

The HiL guardrail writes `repair_guard_report.json` and `repair_guard_report.md` into each run directory. By default this is report-only. Set `REPAIR_GUARD_ENFORCE=1` to block automatic success for medium/high-risk repairs.

Detailed HCC and HiL architecture is documented in:

```text
docs/hcc_hil_architecture.md
```

## Scenario Fault Injection Mode

Command:

```powershell
.\experiments\scripts\run_llm_patch_scenario.ps1 -ScenarioId T01_wrong_ref_model -MaxIterations 3
```

Flow:

```text
scenario_id
-> create isolated workspace
-> restore all scenario baselines inside workspace
-> apply scenario fault inside workspace
-> run scenario dbt command inside workspace
-> collect artifacts
-> build failure_context.json
-> call LLM to generate patch
-> validate patch safety
-> apply patch only if safe
-> run dbt validation
-> save report
```

Existing scenario scripts are kept because they are fault injectors, not repair handlers:

```text
experiments/scenarios/<scenario_id>/restore.ps1
experiments/scenarios/<scenario_id>/apply.ps1
```

## Batch Ingestion Simulation Mode

Command:

```powershell
.\experiments\scripts\run_llm_patch_batch.ps1 -BatchId batch_002_null_customer_id -MaxIterations 3
```

Flow:

```text
batch_id
-> create isolated workspace
-> reset data/working_raw inside workspace
-> ingest data/incoming_batches/<batch_id>/ into working_raw inside workspace
-> sync working_raw into seeds because this project uses seed-backed raw data
-> run dbt debug/parse/compile/seed/build
-> collect artifacts
-> build failure_context.json
-> call LLM to generate patch
-> validate patch safety
-> apply patch only if safe
-> re-ingest/rebuild when the repair target is ingestion/quarantine logic
-> save report
```

The incoming batch under `data/incoming_batches/` is treated as immutable evidence. A patch that edits it directly is rejected. Safe fixes should target `data/working_raw/`, `data/quarantine/`, `scripts/ingestion/`, or dbt model/YAML logic depending on root cause.

## failure_context.json

The context includes the minimum useful repair context:

- `run_id`
- `mode`
- `scenario_id` or `batch_id`
- failing nodes with `status`, `message`, `execution_time`, `thread_id`
- `compiled_code` and `relation_name` when available
- manifest metadata for failing nodes
- `original_file_path` and `compiled_path`
- `depends_on.nodes`
- `refs` and `sources`
- `columns`
- attached tests
- 1-hop upstream and downstream nodes
- relevant `dbt.log` excerpt
- content of failing SQL/YAML/macro files
- directly related schema/source YAML when small
- ingestion scripts for ingestion-related failures
- incoming batch path, columns, and row counts
- suspected invalid rows when deterministic checks can identify them
- validation command history
- retrieved HCC repair knowledge when similar learned cases exist

The full `manifest.json`, full `run_results.json`, full `dbt.log`, and full project are not sent to the LLM because they are noisy, can be large, and increase the chance that the model edits unrelated files. Full or copied artifacts remain in the run report for audit when needed.

## HCC Memory and HiL

Each completed run can update the three-layer HCC memory:

```text
Layer 1: raw evidence index
Layer 2: parsed repair case
Layer 3: learned repair wisdom
```

Layer 3 stores reusable lessons rather than exact patches. A lesson can describe recommended strategies, forbidden shortcuts, preferred repair surfaces, validation recipes, and risk policy for a fault class.

Before calling the LLM, the pipeline retrieves similar wisdom and includes it in `failure_context.json` under:

```json
"retrieved_repair_knowledge": []
```

The LLM is instructed to treat retrieved knowledge as guidance, not as ground truth.

HiL uses the repair guard report to separate low-risk automatic repairs from medium/high-risk changes that need review. Risk is based on failure class, files touched, patch patterns, data-diff warnings, source-data edits, test weakening, and semantic impact.

Useful commands:

```powershell
.\experiments\scripts\list_pending_reviews.ps1
.\experiments\scripts\approve_repair.ps1 -RunId <run_id> -Decision approved -Notes "Reviewed"
.\experiments\scripts\update_hcc_memory.ps1 -Limit 50
```

## Patch Safety Policy

Allowed paths:

```text
models/
macros/
seeds/
data/working_raw/
data/quarantine/
scripts/ingestion/
scripts/validation/
experiments/
docs/
tests/
dbt_project.yml
```

The validator rejects patches that:

- are not unified diff format
- edit files outside allowed paths
- edit `.env`, credentials, `profiles.yml`, `.git`, or secret-like files
- contain shell commands or destructive operations
- delete dbt tests to hide failures
- remove important `select` clauses without replacement
- hard-code fake values to mask bad data
- edit `data/incoming_batches/` directly
- weaken data quality checks without a safe reason
- touch too many unrelated files

The result is written to:

```text
experiments/runs/<run_id>/patch_safety_result.json
```

## Validation Strategy

For dbt model/YAML/macro patches:

```text
dbt parse
dbt compile --select <failing_node>
dbt build --select <failing_node>+
```

If node selection fails, the runner falls back to:

```text
dbt compile
dbt build
```

For ingestion or quarantine patches:

```text
reset working_raw
re-ingest same batch
dbt seed --full-refresh
dbt build
```

For config/environment patches:

```text
dbt debug
dbt parse
dbt compile
```

If validation fails, the system copies the fresh validation artifacts, rebuilds `failure_context.json`, calls the LLM again, validates the new patch, and repeats up to `max_iterations`.

## Examples

Schema drift: `batch_004_schema_drift_payment_amount` changes a raw payment column header. The context includes incoming batch columns, expected working raw headers, failing dbt node metadata, log excerpts, and relevant SQL/YAML. A safe patch might normalize the drift in ingestion logic or update a staging model only if the business contract changed.

Null `customer_id`: `batch_002_null_customer_id` introduces a blank customer identifier. The system should not remove `not_null` tests. A safe patch can add quarantine logic that moves invalid records to `data/quarantine/` or rejects them before dbt seed/build.

Wrong `ref`: `T01_wrong_ref_model` breaks a dbt model reference. The LLM should return a tiny unified diff changing the bad `ref('stg_orders_wrong')` back to the valid model reference, then validation should run parse/compile/build in the workspace.

## Report Files

Each run writes:

```text
mode.txt
scenario_id.txt or batch_id.txt
dbt_command_history.txt
run_results.json
manifest_excerpt.json
dbt_log_excerpt.log
failure_context.json
llm_request.json
llm_response.json
generated_patch.diff
patch_safety_result.json
applied_patch.diff
validation_result.json
final_summary.md
removed_or_deprecated_components.md
```

Iteration-specific copies are also written as `iteration_<n>_*` files.
