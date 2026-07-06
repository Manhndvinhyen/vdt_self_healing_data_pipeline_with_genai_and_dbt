# D01_null_customer_id

Injects a raw customer row with an empty `id`.

Run:

```powershell
.\experiments\scripts\run_scenario.ps1 D01_null_customer_id
```

Expected dbt command:

```powershell
dbt seed --full-refresh
dbt test
```
