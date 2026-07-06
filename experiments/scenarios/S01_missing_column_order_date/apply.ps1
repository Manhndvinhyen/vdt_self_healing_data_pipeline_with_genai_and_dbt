$ErrorActionPreference = "Stop"

$ProjectRoot = Resolve-Path (Join-Path $PSScriptRoot "..\..\..")
$Target = Join-Path $ProjectRoot "seeds\raw_orders.csv"
$Backup = "$Target.bak"

if (-not (Test-Path $Backup)) {
    Copy-Item -LiteralPath $Target -Destination $Backup
} else {
    Copy-Item -LiteralPath $Backup -Destination $Target -Force
}

$Lines = Get-Content -LiteralPath $Target
if ($Lines.Count -eq 0) {
    throw "Cannot modify empty file: $Target"
}
$Lines[0] = $Lines[0] -replace "order_date", "order_dt"
Set-Content -LiteralPath $Target -Value $Lines
Write-Host "Applied S01_missing_column_order_date to $Target"
