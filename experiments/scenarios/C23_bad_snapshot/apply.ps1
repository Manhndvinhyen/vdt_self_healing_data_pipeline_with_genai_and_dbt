$ErrorActionPreference = "Stop"
$ProjectRoot = Resolve-Path (Join-Path $PSScriptRoot "..\..\..")
$SnapshotsDir = Join-Path $ProjectRoot "snapshots"
New-Item -ItemType Directory -Force -Path $SnapshotsDir | Out-Null
$Target = Join-Path $SnapshotsDir "bad_orders_snapshot.sql"
@"
{% snapshot bad_orders_snapshot %}

{{
    config(
      target_schema='snapshots',
      unique_key='missing_order_key',
      strategy='timestamp',
      updated_at='missing_updated_at'
    )
}}

select * from {{ ref('orders') }}

{% endsnapshot %}
"@ | Set-Content -LiteralPath $Target
Write-Host "Applied C23_bad_snapshot to $Target"
