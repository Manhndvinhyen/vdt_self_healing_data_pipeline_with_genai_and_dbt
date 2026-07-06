$ErrorActionPreference = "Stop"
$ProjectRoot = Resolve-Path (Join-Path $PSScriptRoot "..\..\..")
$Target = Join-Path $ProjectRoot "seeds\raw_orders.csv"
$Backup = "$Target.bak"
if (-not (Test-Path $Backup)) { Copy-Item -LiteralPath $Target -Destination $Backup } else { Copy-Item -LiteralPath $Backup -Destination $Target -Force }
Add-Content -LiteralPath $Target -Value "10002,1,2018-01-01,Placed"
Write-Host "Applied C15_text_normalization_missing to $Target"
