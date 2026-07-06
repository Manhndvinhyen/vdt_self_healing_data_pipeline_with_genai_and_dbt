$ErrorActionPreference = "Stop"
$ProjectRoot = Resolve-Path (Join-Path $PSScriptRoot "..\..\..")
$Target = Join-Path $ProjectRoot "models\staging\stg_orders.sql"
$Backup = "$Target.bak"
if (-not (Test-Path $Backup)) { Copy-Item -LiteralPath $Target -Destination $Backup } else { Copy-Item -LiteralPath $Backup -Destination $Target -Force }
$Content = Get-Content -LiteralPath $Target -Raw
$Content = $Content -replace "ref\('raw_orders'\)", "source('raw', 'orders')"
Set-Content -LiteralPath $Target -Value $Content
Write-Host "Applied C04_bad_source_declaration to $Target"
