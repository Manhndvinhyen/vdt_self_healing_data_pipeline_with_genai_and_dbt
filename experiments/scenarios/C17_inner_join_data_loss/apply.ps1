$ErrorActionPreference = "Stop"
$ProjectRoot = Resolve-Path (Join-Path $PSScriptRoot "..\..\..")
$Model = Join-Path $ProjectRoot "models\orders.sql"
$Backup = "$Model.bak"
if (-not (Test-Path $Backup)) { Copy-Item -LiteralPath $Model -Destination $Backup } else { Copy-Item -LiteralPath $Backup -Destination $Model -Force }
$Content = Get-Content -LiteralPath $Model -Raw
$Content = $Content -replace "left join order_payments", "inner join order_payments"
Set-Content -LiteralPath $Model -Value $Content

$Orders = Join-Path $ProjectRoot "seeds\raw_orders.csv"
$OrdersBackup = "$Orders.bak"
if (-not (Test-Path $OrdersBackup)) { Copy-Item -LiteralPath $Orders -Destination $OrdersBackup } else { Copy-Item -LiteralPath $OrdersBackup -Destination $Orders -Force }
$OrderLines = Get-Content -LiteralPath $Orders
if (-not ($OrderLines | Where-Object { $_ -like "999999,*" })) {
    Add-Content -LiteralPath $Orders -Value "999999,1,2018-01-01,placed"
}

$TestsDir = Join-Path $ProjectRoot "tests"
New-Item -ItemType Directory -Force -Path $TestsDir | Out-Null
$Test = Join-Path $TestsDir "c17_no_order_loss.sql"
@"
select 1
where (select count(*) from {{ ref('orders') }}) < (select count(*) from {{ ref('stg_orders') }})
"@ | Set-Content -LiteralPath $Test
Write-Host "Applied C17_inner_join_data_loss"
