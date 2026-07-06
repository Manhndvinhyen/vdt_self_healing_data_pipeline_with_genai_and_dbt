# Expected Result

`dbt run` should fail when `stg_orders` selects `order_date` from `raw_orders`, because the seed column was renamed to `order_dt`.
