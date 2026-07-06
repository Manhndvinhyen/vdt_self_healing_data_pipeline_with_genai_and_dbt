$ErrorActionPreference = "Stop"
$ProjectRoot = Resolve-Path (Join-Path $PSScriptRoot "..\..\..")
$Target = Join-Path $ProjectRoot "snapshots\bad_orders_snapshot.sql"
if (Test-Path $Target) { Remove-Item -LiteralPath $Target -Force; Write-Host "Removed $Target" } else { Write-Host "No snapshot to remove." }
