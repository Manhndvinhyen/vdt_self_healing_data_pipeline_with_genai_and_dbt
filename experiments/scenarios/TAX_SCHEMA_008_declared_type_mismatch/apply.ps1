$ErrorActionPreference = "Stop"
$ProjectRoot = Resolve-Path (Join-Path $PSScriptRoot "..\..\..")
$Target = Join-Path $ProjectRoot 'seeds\raw_payments.csv'
$Backup = "$Target.bak"
if (-not (Test-Path -LiteralPath $Backup)) { Copy-Item -LiteralPath $Target -Destination $Backup } else { Copy-Item -LiteralPath $Backup -Destination $Target -Force }
Add-Content -LiteralPath $Target -Value '999001,1,credit_card,not_numeric'
Write-Host "Applied taxonomy scenario to $Target"
