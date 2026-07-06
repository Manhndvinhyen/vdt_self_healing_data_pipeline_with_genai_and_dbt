# T01_wrong_ref_model

Rewrites one model reference from `ref('stg_orders')` to `ref('stg_orders_wrong')`.

Run:

```powershell
.\experiments\scripts\run_scenario.ps1 T01_wrong_ref_model
```

Expected dbt command:

```powershell
dbt compile
```
