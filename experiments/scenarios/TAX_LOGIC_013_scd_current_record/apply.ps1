$ErrorActionPreference = "Stop"
$ProjectRoot = Resolve-Path (Join-Path $PSScriptRoot "..\..\..")
$Target = Join-Path $ProjectRoot 'snapshots\taxonomy_logic_013_snapshot.sql'
$Backup = "$Target.bak"
$Parent = Split-Path -Parent $Target
New-Item -ItemType Directory -Force -Path $Parent | Out-Null
if ((Test-Path -LiteralPath $Target) -and -not (Test-Path -LiteralPath $Backup)) { Copy-Item -LiteralPath $Target -Destination $Backup }
@'
{% snapshot taxonomy_logic_013_snapshot %}
{{ config(target_schema='snapshots', unique_key='missing_customer_key', strategy='timestamp', updated_at='order_date') }}
select * from {{ ref('orders') }}
{% endsnapshot %}
'@ | Set-Content -LiteralPath $Target

Write-Host "Applied taxonomy scenario to $Target"
