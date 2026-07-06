$ErrorActionPreference = "Stop"
$ProjectRoot = Resolve-Path (Join-Path $PSScriptRoot "..\..\..")
$Target = Join-Path $ProjectRoot 'models\staging\stg_payments.sql'
$Backup = "$Target.bak"
if (-not (Test-Path -LiteralPath $Backup)) { Copy-Item -LiteralPath $Target -Destination $Backup } else { Copy-Item -LiteralPath $Backup -Destination $Target -Force }
$Content = Get-Content -LiteralPath $Target -Raw
$Content = $Content -replace "`r`n", "`n"
$Content = $Content.Replace('with source as (', '{{ config(materialized=''not_a_materialization'') }}

with source as (')
Set-Content -LiteralPath $Target -Value $Content
Write-Host "Applied taxonomy scenario to $Target"
