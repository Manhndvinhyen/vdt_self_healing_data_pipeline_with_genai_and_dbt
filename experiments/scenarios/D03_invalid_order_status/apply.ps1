$ErrorActionPreference = "Stop"

$ProjectRoot = Resolve-Path (Join-Path $PSScriptRoot "..\..\..")
$Target = Join-Path $ProjectRoot "seeds\raw_orders.csv"
$Backup = "$Target.bak"

if (-not (Test-Path $Backup)) {
    Copy-Item -LiteralPath $Target -Destination $Backup
} else {
    Copy-Item -LiteralPath $Backup -Destination $Target -Force
}

Add-Content -LiteralPath $Target -Value "99901,1,2018-02-01,unknown_status"
Write-Host "Applied D03_invalid_order_status to $Target"
