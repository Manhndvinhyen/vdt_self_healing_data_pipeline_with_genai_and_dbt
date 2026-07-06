$ErrorActionPreference = "Stop"
$ProjectRoot = Resolve-Path (Join-Path $PSScriptRoot "..\..\..")
$Model = Join-Path $ProjectRoot "models\staging\stg_orders.sql"
$Backup = "$Model.bak"
if (Test-Path $Backup) { Copy-Item -LiteralPath $Backup -Destination $Model -Force; Write-Host "Restored $Model" } else { Write-Host "No backup found for $Model" }
$Test = Join-Path $ProjectRoot "tests\c20_order_date_granularity.sql"
if (Test-Path $Test) { Remove-Item -LiteralPath $Test -Force }
