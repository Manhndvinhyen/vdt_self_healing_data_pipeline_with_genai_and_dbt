$ErrorActionPreference = "Stop"
$ProjectRoot = Resolve-Path (Join-Path $PSScriptRoot "..\..\..")
$Target = Join-Path $ProjectRoot 'models\taxonomy_perf_006.sql'
$Backup = "$Target.bak"
if (Test-Path -LiteralPath $Backup) { Copy-Item -LiteralPath $Backup -Destination $Target -Force } elseif (Test-Path -LiteralPath $Target) { Remove-Item -LiteralPath $Target -Force }
$Target = Join-Path $ProjectRoot 'tests\tax_perf_006_no_fanout.sql'
$Backup = "$Target.bak"
if (Test-Path -LiteralPath $Backup) { Copy-Item -LiteralPath $Backup -Destination $Target -Force } elseif (Test-Path -LiteralPath $Target) { Remove-Item -LiteralPath $Target -Force }
Write-Host "Restored taxonomy scenario files"
