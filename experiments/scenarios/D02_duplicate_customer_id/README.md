# D02_duplicate_customer_id

Injects a raw customer row with an `id` that already exists.

Run:

```powershell
.\experiments\scripts\run_scenario.ps1 D02_duplicate_customer_id
```

Expected dbt command:

```powershell
dbt seed --full-refresh
dbt test
```
