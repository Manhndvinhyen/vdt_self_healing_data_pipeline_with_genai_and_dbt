# Generated Fault Batch and Airflow Flow

This document describes the controlled random data generation flow for the DuckDB dbt self-healing pipeline.

## Goal

Create reproducible incoming data batches with known injected faults, then run the normal dbt/self-healing flow:

```text
seed + fault profile
-> generate incoming CSV batch
-> write benchmark-only ground truth
-> ingest batch into working_raw
-> sync working_raw to dbt seeds
-> run dbt on DuckDB
-> if dbt passes, finish
-> if dbt fails, run LLM repair loop
-> write repair artifacts
```

The LLM must not see the injected-fault ground truth. It only sees natural dbt failure evidence.

## Files Added

### `experiments/fault_generator/generate_faulty_batch.py`

Role:

```text
Generate deterministic incoming CSV batches from a seed and a fault profile.
```

Inputs:

```text
--batch-id
--seed
--fault-profile
--fault-types
```

Outputs:

```text
data/incoming_batches/<batch_id>/raw_customers.csv
data/incoming_batches/<batch_id>/raw_orders.csv
data/incoming_batches/<batch_id>/raw_payments.csv

experiments/generated_faults/<batch_id>/fault_spec.json
experiments/generated_faults/<batch_id>/fault_manifest.json
```

The generated CSV files use the current dbt seed schemas:

```text
raw_customers.csv: id, first_name, last_name
raw_orders.csv: id, user_id, order_date, status
raw_payments.csv: id, order_id, payment_method, amount
```

### `experiments/generated_faults/<batch_id>/fault_manifest.json`

Role:

```text
Benchmark/evaluation ground truth only.
```

It records:

```text
batch_id
seed
fault_profile
fault_types
injected fault locations
expected dbt failure category
```

Important:

```text
This file must not be included in failure_context.json or LLM prompts.
```

It is used after the run to compare:

```text
injected faults
vs observed dbt failures
vs repair result
```

### `experiments/scripts/run_generated_fault_batch.ps1`

Role:

```text
One-command local runner for generated faulty batches.
```

It does:

```text
generate_faulty_batch.py
-> llm_patch_pipeline.py batch --batch-id <batch_id>
```

It does not pass `fault_manifest.json` into the repair pipeline.

### `experiments/airflow/dags/dbt_generated_fault_self_healing_dag.py`

Role:

```text
Airflow DAG template.
```

It calls:

```text
experiments/scripts/run_generated_fault_batch.ps1
```

The DAG is a template because `PROJECT_ROOT` must match the machine running Airflow.

## Supported Fault Profiles

The generator currently supports:

```text
clean
basic_data_quality
relationships_only
accepted_values_only
uniqueness_only
mixed_data_quality
```

Default:

```text
basic_data_quality
```

This injects:

```text
null_customer_id
duplicate_order_id
invalid_order_status
broken_order_customer_relationship
```

These map to the current dbt tests in `models/staging/schema.yml`:

```text
not_null
unique
accepted_values
relationships
```

## Local Commands

Generate only:

```powershell
cd D:\UniResources\Semester6\Viettel\jaffle_shop\jaffle_shop_duckdb
.\.venv\Scripts\python.exe .\experiments\fault_generator\generate_faulty_batch.py --batch-id generated_001 --seed 12345 --fault-profile basic_data_quality
```

Generate and run the self-healing batch flow:

```powershell
.\experiments\scripts\run_generated_fault_batch.ps1 -BatchId generated_001 -Seed 12345 -FaultProfile basic_data_quality -MaxIterations 5
```

Run explicit fault types:

```powershell
.\experiments\scripts\run_generated_fault_batch.ps1 -BatchId generated_002 -Seed 20260701 -FaultTypes "invalid_order_status,broken_order_customer_relationship" -MaxIterations 5
```

## Runtime Flow

```text
run_generated_fault_batch.ps1
-> generate_faulty_batch.py
   -> writes incoming batch CSVs
   -> writes fault_spec.json and fault_manifest.json
-> llm_patch_pipeline.py batch
   -> reset_working_raw.ps1
   -> ingest_batch.ps1
   -> sync working_raw CSVs into seeds
   -> dbt debug/parse/compile/seed/build
   -> if fail, build failure_context.json
   -> build diagnosis/dependency impact/suppression/repair plan
   -> call LLM only for selected repair unit
   -> apply structured edits or diff
   -> validate against DuckDB/dbt
```

## LLM Visibility Boundary

The repair pipeline may use:

```text
run_results.json
manifest.json
dbt.log
dbt command output
related dbt model/schema/source files
working_raw/seeds summaries and detected bad-row summaries
```

The repair pipeline must not use:

```text
experiments/generated_faults/<batch_id>/fault_spec.json
experiments/generated_faults/<batch_id>/fault_manifest.json
```

This avoids leakage. The LLM repairs from observed dbt evidence, not from injected-fault labels.

## Airflow Flow

Recommended Airflow status model:

```text
dbt passes first try
-> success

dbt fails, LLM repair validates
-> success_with_repair

dbt fails, LLM repair exhausted
-> failed_after_repair
```

The current template DAG runs generation and repair in one task:

```text
experiments/airflow/dags/dbt_generated_fault_self_healing_dag.py
```

For a fuller production-style DAG, split it into tasks:

```text
generate_batch
-> run_ingestion
-> run_dbt
-> branch_on_dbt_status
   -> success path
   -> self_healing_repair path
-> publish artifacts
```

At this stage, the one-task template is simpler and matches the existing local PowerShell/Python flow.

## DuckDB Notes

The dbt project uses DuckDB through the configured dbt profile. Generated CSVs are loaded as dbt seeds:

```text
data/incoming_batches/<batch_id>
-> data/working_raw
-> seeds
-> dbt seed --full-refresh
-> DuckDB relations
```

The self-healing pipeline validates repairs by rerunning dbt commands against DuckDB.

