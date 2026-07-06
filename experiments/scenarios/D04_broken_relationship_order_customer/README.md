# D04_broken_relationship_order_customer

Injects a raw order row whose `user_id` does not exist in `raw_customers`.

Run:

```powershell
.\experiments\scripts\run_scenario.ps1 D04_broken_relationship_order_customer
```

Expected dbt command:

```powershell
dbt seed --full-refresh
dbt test
```
