$ErrorActionPreference = "Stop"
$ProjectRoot = Resolve-Path (Join-Path $PSScriptRoot "..\..\..")
$Model = Join-Path $ProjectRoot "models\staging\stg_orders.sql"
$Seed = Join-Path $ProjectRoot "seeds\raw_orders.csv"
foreach ($Target in @($Model, $Seed)) {
    $Backup = "$Target.bak"
    if (-not (Test-Path $Backup)) { Copy-Item -LiteralPath $Target -Destination $Backup } else { Copy-Item -LiteralPath $Backup -Destination $Target -Force }
}
$Content = Get-Content -LiteralPath $Model -Raw
$Content = $Content -replace "\border_date,", "cast(order_date as date) as order_date,"
Set-Content -LiteralPath $Model -Value $Content
Add-Content -LiteralPath $Seed -Value "10001,1,not-a-date,placed"
Write-Host "Applied C12_cast_failure"
