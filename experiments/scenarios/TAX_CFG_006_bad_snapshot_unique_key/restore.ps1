$ErrorActionPreference = "Stop"
$ProjectRoot = Resolve-Path (Join-Path $PSScriptRoot "..\..\..")
$Target = Join-Path $ProjectRoot 'snapshots\taxonomy_bad_unique_key_snapshot.sql'
$Backup = "$Target.bak"
if (Test-Path -LiteralPath $Backup) { Copy-Item -LiteralPath $Backup -Destination $Target -Force } elseif (Test-Path -LiteralPath $Target) { Remove-Item -LiteralPath $Target -Force }
Write-Host "Restored taxonomy scenario files"
