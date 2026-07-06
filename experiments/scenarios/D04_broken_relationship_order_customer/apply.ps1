$ErrorActionPreference = "Stop"

$ProjectRoot = Resolve-Path (Join-Path $PSScriptRoot "..\..\..")
$Target = Join-Path $ProjectRoot "seeds\raw_orders.csv"
$Backup = "$Target.bak"

if (-not (Test-Path $Backup)) {
    Copy-Item -LiteralPath $Target -Destination $Backup
} else {
    Copy-Item -LiteralPath $Backup -Destination $Target -Force
}

Add-Content -LiteralPath $Target -Value "99902,999999,2018-02-02,completed"
Write-Host "Applied D04_broken_relationship_order_customer to $Target"
