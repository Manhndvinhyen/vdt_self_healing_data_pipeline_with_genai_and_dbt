$ErrorActionPreference = "Stop"
$ProjectRoot = Resolve-Path (Join-Path $PSScriptRoot "..\..\..")
$Target = Join-Path $ProjectRoot 'seeds\raw_orders.csv'
$Backup = "$Target.bak"
if (Test-Path -LiteralPath $Backup) { Copy-Item -LiteralPath $Backup -Destination $Target -Force } elseif (Test-Path -LiteralPath $Target) { Remove-Item -LiteralPath $Target -Force }
$Target = Join-Path $ProjectRoot 'tests\tax_dq_010_no_future_order_date.sql'
$Backup = "$Target.bak"
if (Test-Path -LiteralPath $Backup) { Copy-Item -LiteralPath $Backup -Destination $Target -Force } elseif (Test-Path -LiteralPath $Target) { Remove-Item -LiteralPath $Target -Force }
Write-Host "Restored taxonomy scenario files"
