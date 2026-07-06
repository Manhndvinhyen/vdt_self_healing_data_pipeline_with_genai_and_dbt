# LLM-Generated Patching Progress

Last updated: 2026-06-25

## Current Architecture

The active self-healing path is `experiments/agent/llm_patch_pipeline.py`.

It creates:

- isolated workspaces at `experiments/workspaces/<run_id>/`
- run reports at `experiments/runs/<run_id>/`
- compact `failure_context.json`
- `llm_response.json`
- `generated_patch.diff`
- `patch_safety_result.json`
- `applied_patch.diff` only when the patch is safe and applied in the workspace
- `validation_result.json`
- `final_summary.md`

## Components Added

- `experiments/agent/llm_patch_pipeline.py`: orchestrates scenario and batch modes, workspace isolation, artifact collection, failure context building, Ollama patch generation, patch safety validation, patch application, validation, and retry loop.
- `experiments/scripts/run_llm_patch_scenario.ps1`: scenario-mode wrapper.
- `experiments/scripts/run_llm_patch_batch.ps1`: batch-ingestion wrapper.
- `docs/system_execution_flow.md`: updated architecture documentation.
- README self-healing section: updated to point to the new patching flow.

## Context Compaction Update

The latest local edits changed `build_failure_context()` in `experiments/agent/llm_patch_pipeline.py` so the LLM-facing context is shorter and more repair-focused.

The context now prefers:

- `primary_failure` instead of full raw failing node payloads.
- `extra_failures` limited to a few compact failures.
- `target_files` / `related_files` as snippets, not full file contents.
- compact dbt error blocks from `dbt.log` and failed command output, not long debug excerpts.
- compact `validation_command_history` with short commands such as `dbt test`, not absolute executable paths.
- grouped `suspected_invalid_rows` with counts and max 5 sample rows.
- `incoming_batch` metadata with path, columns, and row count only.
- `deterministic_repair_hints` for cases like missing `ref`.

New helper functions added for this compaction:

- `compact_command()`
- `failed_command_error_block()`
- `compact_log_error_block()`
- `failure_needles()`
- `snippet_around_needles()`
- `related_file_snippets()`
- `compact_failure()`
- `compact_bad_row_summary()`
- `compact_validation_history()`

Important: full artifacts are still saved in the run report directory. The compaction only affects what is placed into `failure_context.json` and sent to the LLM prompt.

## Components Kept

- `experiments/scenarios/*/apply.ps1` and `restore.ps1`: still used inside isolated workspaces for scenario fault injection.
- `scripts/ingestion/reset_working_raw.ps1`: still used inside isolated workspaces.
- `scripts/ingestion/ingest_batch.ps1`: still used inside isolated workspaces.
- Generic artifact/report/validation behavior now lives in the new pipeline.

## Deprecated or Bypassed Components

The new runner does not import or call:

- `experiments/agent/dbt_fix_agent.py`
- `experiments/scripts/heal_scenario.ps1`
- `experiments/scripts/run_diagnose_and_heal_scenario.ps1`
- the controlled quarantine auto-repair path inside `scripts/ingestion/run_ingestion_simulation.ps1`

They are retained for historical comparison only. Future cleanup can move them under `experiments/deprecated/` if no reports or notebooks depend on the old paths.

## Usage

Scenario mode:

```powershell
.\experiments\scripts\run_llm_patch_scenario.ps1 -ScenarioId T01_wrong_ref_model -MaxIterations 3
```

Batch ingestion mode:

```powershell
.\experiments\scripts\run_llm_patch_batch.ps1 -BatchId batch_002_null_customer_id -MaxIterations 3
```

Reports are written to:

```text
experiments/runs/<run_id>/
```

Workspaces are written to:

```text
experiments/workspaces/<run_id>/
```

## Remaining Notes

- LLM provider is configurable with environment variables:
  - Local Ollama default: `LLM_PROVIDER=ollama`, `OLLAMA_MODEL=qwen2.5-coder:7b`, `OLLAMA_URL=http://localhost:11434/api/generate`.
  - DeepSeek API: `LLM_PROVIDER=deepseek`, `DEEPSEEK_API_KEY=<your_key>`, `DEEPSEEK_MODEL=deepseek-v4-flash`, `DEEPSEEK_BASE_URL=https://api.deepseek.com`.
- The safety validator rejects patches that touch secrets, `.git`, `profiles.yml`, `data/incoming_batches`, unrelated paths, destructive commands, test removal, obvious fake values, or broad unrelated edits.
- The source repository should not be mutated by experiment runs; generated patches are applied only under `experiments/workspaces/<run_id>/`.
- Verification status after context compaction:
  - `python -m py_compile experiments\agent\llm_patch_pipeline.py` passed.
  - `.\experiments\scripts\run_llm_patch_batch.ps1 -BatchId batch_001_clean -MaxIterations 1` passed with run id `20260625_170954_batch_001_clean_469b70fb`.
  - A follow-up `D01_null_customer_id` scenario run was started only to inspect compact failure context, but the user intentionally interrupted it. Do not assume scenario-failure compact context has been fully verified yet.

## Next Session Suggested Checks

1. Run a short failing scenario to inspect the new compact `failure_context.json`:

```powershell
.\experiments\scripts\run_llm_patch_scenario.ps1 -ScenarioId D01_null_customer_id -MaxIterations 1
```

2. Compare context size and relevance:

```powershell
Get-Content .\experiments\runs\<run_id>\failure_context.json
```

3. Check whether `llm_response.json` now receives enough focused context to generate a real unified diff:

```powershell
Get-Content .\experiments\runs\<run_id>\llm_response.json
Get-Content .\experiments\runs\<run_id>\generated_patch.diff
Get-Content .\experiments\runs\<run_id>\patch_safety_result.json
```
