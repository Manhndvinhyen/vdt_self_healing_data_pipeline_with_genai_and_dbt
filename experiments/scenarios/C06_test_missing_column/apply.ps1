$ErrorActionPreference = "Stop"
$ProjectRoot = Resolve-Path (Join-Path $PSScriptRoot "..\..\..")
$Target = Join-Path $ProjectRoot "models\staging\schema.yml"
$Backup = "$Target.bak"
if (-not (Test-Path $Backup)) { Copy-Item -LiteralPath $Target -Destination $Backup } else { Copy-Item -LiteralPath $Backup -Destination $Target -Force }
$Content = Get-Content -LiteralPath $Target -Raw
$Insert = @"
      - name: missing_customer_segment
        tests:
          - not_null
"@
$Content = $Content -replace "  - name: stg_orders", "$Insert`n  - name: stg_orders"
Set-Content -LiteralPath $Target -Value $Content
Write-Host "Applied C06_test_missing_column to $Target"
