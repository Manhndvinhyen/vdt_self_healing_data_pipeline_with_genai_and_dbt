# S01_missing_column_order_date

Renames the `order_date` column in `seeds/raw_orders.csv` to `order_dt`.

Run:

```powershell
.\experiments\scripts\run_scenario.ps1 S01_missing_column_order_date
```

Expected dbt command:

```powershell
dbt seed --full-refresh
dbt run
```
