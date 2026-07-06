$ErrorActionPreference = "Stop"

$ProjectRoot = Resolve-Path (Join-Path $PSScriptRoot "..\..\..")
$Target = Join-Path $ProjectRoot "seeds\raw_customers.csv"
$Backup = "$Target.bak"

if (-not (Test-Path $Backup)) {
    Copy-Item -LiteralPath $Target -Destination $Backup
} else {
    Copy-Item -LiteralPath $Backup -Destination $Target -Force
}

Add-Content -LiteralPath $Target -Value "1,Duplicate,Customer"
Write-Host "Applied D02_duplicate_customer_id to $Target"
