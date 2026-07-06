$ErrorActionPreference = "Stop"
$ProjectRoot = Resolve-Path (Join-Path $PSScriptRoot "..\..\..")
$Target = Join-Path $ProjectRoot "models\customers.sql"
$Backup = "$Target.bak"
if (-not (Test-Path $Backup)) { Copy-Item -LiteralPath $Target -Destination $Backup } else { Copy-Item -LiteralPath $Backup -Destination $Target -Force }
@"
with customers as (
    select * from {{ ref('stg_customers') }}
),
orders as (
    select * from {{ ref('stg_orders') }}
),
payments as (
    select * from {{ ref('stg_payments') }}
),
final as (
    select
        customers.customer_id,
        customers.first_name,
        customers.last_name,
        orders.order_date as first_order,
        orders.order_date as most_recent_order,
        1 as number_of_orders,
        payments.amount as customer_lifetime_value
    from customers
    left join orders
        on customers.customer_id = orders.customer_id
    left join payments
        on orders.order_id = payments.order_id
)
select * from final
"@ | Set-Content -LiteralPath $Target
Write-Host "Applied C16_join_fanout to $Target"
