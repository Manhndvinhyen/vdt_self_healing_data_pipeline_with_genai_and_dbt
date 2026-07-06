$ErrorActionPreference = "Stop"

$ProjectRoot = Resolve-Path (Join-Path $PSScriptRoot "..\..\..")
$Target = Join-Path $ProjectRoot "models\orders.sql"
$Backup = "$Target.bak"

if (-not (Test-Path $Backup)) {
    Copy-Item -LiteralPath $Target -Destination $Backup
} else {
    Copy-Item -LiteralPath $Backup -Destination $Target -Force
}

$Content = Get-Content -LiteralPath $Target -Raw
if ($Content -notmatch "ref\('stg_orders'\)") {
    throw "Expected ref('stg_orders') was not found in $Target"
}
$Content = $Content -replace "ref\('stg_orders'\)", "ref('stg_orders_wrong')"
Set-Content -LiteralPath $Target -Value $Content
Write-Host "Applied T01_wrong_ref_model to $Target"
