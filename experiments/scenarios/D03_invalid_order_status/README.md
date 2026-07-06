# D03_invalid_order_status

Injects a raw order row with `status = unknown_status`.

Run:

```powershell
.\experiments\scripts\run_scenario.ps1 D03_invalid_order_status
```

Expected dbt command:

```powershell
dbt seed --full-refresh
dbt test
```
