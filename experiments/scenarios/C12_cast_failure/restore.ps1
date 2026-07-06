$ErrorActionPreference = "Stop"
$ProjectRoot = Resolve-Path (Join-Path $PSScriptRoot "..\..\..")
foreach ($Target in @((Join-Path $ProjectRoot "models\staging\stg_orders.sql"), (Join-Path $ProjectRoot "seeds\raw_orders.csv"))) {
    $Backup = "$Target.bak"
    if (Test-Path $Backup) { Copy-Item -LiteralPath $Backup -Destination $Target -Force; Write-Host "Restored $Target" } else { Write-Host "No backup found for $Target" }
}
