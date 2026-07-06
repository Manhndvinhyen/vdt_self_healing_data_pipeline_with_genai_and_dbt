$ErrorActionPreference = "Stop"
$ProjectRoot = Resolve-Path (Join-Path $PSScriptRoot "..\..\..")
$Target = Join-Path $ProjectRoot "seeds\raw_orders.csv"
$Backup = "$Target.bak"
if (-not (Test-Path $Backup)) { Copy-Item -LiteralPath $Target -Destination $Backup } else { Copy-Item -LiteralPath $Backup -Destination $Target -Force }
$Rows = Get-Content -LiteralPath $Target
Add-Content -LiteralPath $Target -Value $Rows[1]
Write-Host "Applied C13_duplicate_staging_data to $Target"
