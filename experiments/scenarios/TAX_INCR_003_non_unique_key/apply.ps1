$ErrorActionPreference = "Stop"
$ProjectRoot = Resolve-Path (Join-Path $PSScriptRoot "..\..\..")
$Target = Join-Path $ProjectRoot 'models\orders.sql'
$Backup = "$Target.bak"
if (-not (Test-Path -LiteralPath $Backup)) { Copy-Item -LiteralPath $Target -Destination $Backup } else { Copy-Item -LiteralPath $Backup -Destination $Target -Force }
$Content = Get-Content -LiteralPath $Target -Raw
$Content = $Content -replace "`r`n", "`n"
$Content = $Content.Replace('{% set payment_methods', '{{ config(materialized=''incremental'', unique_key=''customer_id'') }}

{% set payment_methods')
Set-Content -LiteralPath $Target -Value $Content
Write-Host "Applied taxonomy scenario to $Target"

$ErrorActionPreference = "Stop"
$ProjectRoot = Resolve-Path (Join-Path $PSScriptRoot "..\..\..")
$Target = Join-Path $ProjectRoot 'tests\tax_incr_003_unique_incremental_key.sql'
$Backup = "$Target.bak"
$Parent = Split-Path -Parent $Target
New-Item -ItemType Directory -Force -Path $Parent | Out-Null
if ((Test-Path -LiteralPath $Target) -and -not (Test-Path -LiteralPath $Backup)) { Copy-Item -LiteralPath $Target -Destination $Backup }
@'
select customer_id from {{ ref('orders') }} group by customer_id having count(*) > 1
'@ | Set-Content -LiteralPath $Target

Write-Host "Applied taxonomy scenario to $Target"
