$ErrorActionPreference = "Stop"
$ProjectRoot = Resolve-Path (Join-Path $PSScriptRoot "..\..\..")
$Target = Join-Path $ProjectRoot "models\sources.yml"
$Backup = "$Target.bak"
if (Test-Path $Backup) { Copy-Item -LiteralPath $Backup -Destination $Target -Force; Write-Host "Restored $Target" }
elseif (Test-Path $Target) { Remove-Item -LiteralPath $Target -Force; Write-Host "Removed $Target" }
else { Write-Host "No source file to restore." }
