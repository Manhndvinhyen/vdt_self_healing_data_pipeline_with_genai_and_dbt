$ErrorActionPreference = "Stop"
$ProjectRoot = Resolve-Path (Join-Path $PSScriptRoot "..\..\..")
$Target = Join-Path $ProjectRoot "models\staging\schema.yml"
$Backup = "$Target.bak"
if (-not (Test-Path $Backup)) { Copy-Item -LiteralPath $Target -Destination $Backup } else { Copy-Item -LiteralPath $Backup -Destination $Target -Force }
$Content = Get-Content -LiteralPath $Target -Raw
$Content = $Content -replace "models:", "models"
Set-Content -LiteralPath $Target -Value $Content
Write-Host "Applied C05_malformed_schema_yml to $Target"
