$ErrorActionPreference = "Stop"
$ProjectRoot = Resolve-Path (Join-Path $PSScriptRoot "..\..\..")
$Target = Join-Path $ProjectRoot "models\orders.sql"
$Backup = "$Target.bak"
if (-not (Test-Path $Backup)) { Copy-Item -LiteralPath $Target -Destination $Backup } else { Copy-Item -LiteralPath $Backup -Destination $Target -Force }
@"
with orders as (
    select * from {{ ref('stg_orders') }}
),
payments as (
    select * from {{ ref('stg_payments') }}
),
final as (
    select
        orders.order_id,
        orders.customer_id,
        orders.order_date,
        orders.status,
        case when payments.payment_method = 'credit_card' then payments.amount else 0 end as credit_card_amount,
        case when payments.payment_method = 'coupon' then payments.amount else 0 end as coupon_amount,
        case when payments.payment_method = 'bank_transfer' then payments.amount else 0 end as bank_transfer_amount,
        case when payments.payment_method = 'gift_card' then payments.amount else 0 end as gift_card_amount,
        payments.amount as amount
    from orders
    left join payments
        on orders.order_id = payments.order_id
)
select * from final
"@ | Set-Content -LiteralPath $Target
Write-Host "Applied C18_wrong_model_grain to $Target"
