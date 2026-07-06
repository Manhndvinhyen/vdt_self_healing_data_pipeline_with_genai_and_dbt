$ErrorActionPreference = "Stop"
$ProjectRoot = Resolve-Path (Join-Path $PSScriptRoot "..\..\..")
$Target = Join-Path $ProjectRoot "models\staging\stg_payments.sql"
$Backup = "$Target.bak"
if (-not (Test-Path $Backup)) { Copy-Item -LiteralPath $Target -Destination $Backup } else { Copy-Item -LiteralPath $Backup -Destination $Target -Force }
$Content = Get-Content -LiteralPath $Target -Raw
$Content = "{{ config(materialized='not_a_real_materialization') }}`n" + $Content
Set-Content -LiteralPath $Target -Value $Content
Write-Host "Applied C22_wrong_materialization to $Target"
