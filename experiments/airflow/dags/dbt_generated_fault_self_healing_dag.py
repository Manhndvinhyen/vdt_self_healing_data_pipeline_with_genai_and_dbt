"""Airflow DAG template for generated DuckDB/dbt self-healing batches.

Copy or symlink this file into your Airflow DAGs folder and update PROJECT_ROOT
for the machine running Airflow.
"""

from __future__ import annotations

from datetime import datetime

from airflow import DAG
from airflow.operators.bash import BashOperator


PROJECT_ROOT = r"D:\UniResources\Semester6\Viettel\jaffle_shop\jaffle_shop_duckdb"


with DAG(
    dag_id="dbt_generated_fault_self_healing",
    start_date=datetime(2026, 1, 1),
    schedule=None,
    catchup=False,
    params={
        "batch_id": "airflow_generated_batch_001",
        "seed": 12345,
        "fault_profile": "basic_data_quality",
        "max_iterations": 5,
    },
) as dag:
    generate_and_repair = BashOperator(
        task_id="generate_batch_and_run_self_healing",
        bash_command=(
            'powershell -ExecutionPolicy Bypass -File "'
            + PROJECT_ROOT
            + r'\experiments\scripts\run_generated_fault_batch.ps1" '
            + '-BatchId "{{ params.batch_id }}" '
            + '-Seed {{ params.seed }} '
            + '-FaultProfile "{{ params.fault_profile }}" '
            + '-MaxIterations {{ params.max_iterations }}'
        ),
        cwd=PROJECT_ROOT,
    )
