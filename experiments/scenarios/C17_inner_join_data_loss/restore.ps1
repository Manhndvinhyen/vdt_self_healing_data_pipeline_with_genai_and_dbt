$ErrorActionPreference = "Stop"
$ProjectRoot = Resolve-Path (Join-Path $PSScriptRoot "..\..\..")
$Model = Join-Path $ProjectRoot "models\orders.sql"
$Backup = "$Model.bak"
if (Test-Path $Backup) { Copy-Item -LiteralPath $Backup -Destination $Model -Force; Write-Host "Restored $Model" } else { Write-Host "No backup found for $Model" }
$Orders = Join-Path $ProjectRoot "seeds\raw_orders.csv"
$OrdersBackup = "$Orders.bak"
if (Test-Path $OrdersBackup) { Copy-Item -LiteralPath $OrdersBackup -Destination $Orders -Force; Write-Host "Restored $Orders" } else { Write-Host "No backup found for $Orders" }
$Test = Join-Path $ProjectRoot "tests\c17_no_order_loss.sql"
if (Test-Path $Test) { Remove-Item -LiteralPath $Test -Force }
