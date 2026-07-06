$ErrorActionPreference = "Stop"
$ProjectRoot = Resolve-Path (Join-Path $PSScriptRoot "..\..\..")
$Target = Join-Path $ProjectRoot "dbt_project.yml"
$Backup = "$Target.bak"
if (Test-Path $Backup) { Copy-Item -LiteralPath $Backup -Destination $Target -Force; Write-Host "Restored $Target" } else { Write-Host "No backup found for $Target" }
