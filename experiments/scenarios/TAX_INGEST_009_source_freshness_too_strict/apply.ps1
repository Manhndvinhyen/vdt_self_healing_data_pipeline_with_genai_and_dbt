$ErrorActionPreference = "Stop"
$ProjectRoot = Resolve-Path (Join-Path $PSScriptRoot "..\..\..")
$Target = Join-Path $ProjectRoot 'models\taxonomy_ingest_009.yml'
$Backup = "$Target.bak"
$Parent = Split-Path -Parent $Target
New-Item -ItemType Directory -Force -Path $Parent | Out-Null
if ((Test-Path -LiteralPath $Target) -and -not (Test-Path -LiteralPath $Backup)) { Copy-Item -LiteralPath $Target -Destination $Backup }
@'
version: 2

sources:
  - name: taxonomy_ingest_009
    schema: main
    tables:
      - name: raw_orders
        loaded_at_field: order_date
        freshness:
          error_after: {count: 1, period: hour}
'@ | Set-Content -LiteralPath $Target

Write-Host "Applied taxonomy scenario to $Target"
