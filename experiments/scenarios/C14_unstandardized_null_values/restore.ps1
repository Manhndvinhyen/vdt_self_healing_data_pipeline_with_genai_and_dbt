$ErrorActionPreference = "Stop"
$ProjectRoot = Resolve-Path (Join-Path $PSScriptRoot "..\..\..")
foreach ($Target in @((Join-Path $ProjectRoot "models\staging\schema.yml"), (Join-Path $ProjectRoot "seeds\raw_customers.csv"))) {
    $Backup = "$Target.bak"
    if (Test-Path $Backup) { Copy-Item -LiteralPath $Backup -Destination $Target -Force; Write-Host "Restored $Target" } else { Write-Host "No backup found for $Target" }
}
