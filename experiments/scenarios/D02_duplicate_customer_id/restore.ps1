$ErrorActionPreference = "Stop"

$ProjectRoot = Resolve-Path (Join-Path $PSScriptRoot "..\..\..")
$Target = Join-Path $ProjectRoot "seeds\raw_customers.csv"
$Backup = "$Target.bak"

if (Test-Path $Backup) {
    Copy-Item -LiteralPath $Backup -Destination $Target -Force
    Write-Host "Restored $Target from $Backup"
} else {
    Write-Host "No backup found for $Target; nothing to restore."
}
