# Expected Result

`dbt test` should fail a `relationships` test between `orders.customer_id` and `customers.customer_id`. This project already defines the relationship test in `models/schema.yml`.
