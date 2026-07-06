$ErrorActionPreference = "Stop"
$ProjectRoot = Resolve-Path (Join-Path $PSScriptRoot "..\..\..")
$Model = Join-Path $ProjectRoot "models\staging\stg_payments.sql"
$Backup = "$Model.bak"
if (-not (Test-Path $Backup)) { Copy-Item -LiteralPath $Model -Destination $Backup } else { Copy-Item -LiteralPath $Backup -Destination $Model -Force }
$Content = Get-Content -LiteralPath $Model -Raw
$Content = $Content -replace "amount / 100 as amount", "amount / 1000 as amount"
Set-Content -LiteralPath $Model -Value $Content
$TestsDir = Join-Path $ProjectRoot "tests"
New-Item -ItemType Directory -Force -Path $TestsDir | Out-Null
$Test = Join-Path $TestsDir "c19_revenue_total_reasonable.sql"
@"
select 1
where (select sum(amount) from {{ ref('orders') }}) < 1000
"@ | Set-Content -LiteralPath $Test
Write-Host "Applied C19_wrong_metric_logic"
