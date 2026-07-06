$ErrorActionPreference = "Stop"
$ProjectRoot = Resolve-Path (Join-Path $PSScriptRoot "..\..\..")
$Model = Join-Path $ProjectRoot "models\staging\stg_orders.sql"
$Backup = "$Model.bak"
if (-not (Test-Path $Backup)) { Copy-Item -LiteralPath $Model -Destination $Backup } else { Copy-Item -LiteralPath $Backup -Destination $Model -Force }
$Content = Get-Content -LiteralPath $Model -Raw
$Content = $Content -replace "\border_date,", "date_trunc('month', cast(order_date as date)) as order_date,"
Set-Content -LiteralPath $Model -Value $Content
$TestsDir = Join-Path $ProjectRoot "tests"
New-Item -ItemType Directory -Force -Path $TestsDir | Out-Null
$Test = Join-Path $TestsDir "c20_order_date_granularity.sql"
@"
select 1
where (select count(distinct order_date) from {{ ref('stg_orders') }}) < 10
"@ | Set-Content -LiteralPath $Test
Write-Host "Applied C20_wrong_time_logic"
