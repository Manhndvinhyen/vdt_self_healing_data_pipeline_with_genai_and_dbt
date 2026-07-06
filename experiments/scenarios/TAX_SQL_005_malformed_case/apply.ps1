$ErrorActionPreference = "Stop"
$ProjectRoot = Resolve-Path (Join-Path $PSScriptRoot "..\..\..")
$Target = Join-Path $ProjectRoot 'models\orders.sql'
$Backup = "$Target.bak"
if (-not (Test-Path -LiteralPath $Backup)) { Copy-Item -LiteralPath $Target -Destination $Backup } else { Copy-Item -LiteralPath $Backup -Destination $Target -Force }
$Content = Get-Content -LiteralPath $Target -Raw
$Content = $Content -replace "`r`n", "`n"
$Content = $Content.Replace('orders.status,', 'case when orders.status = ''placed'' then orders.status as status,')
Set-Content -LiteralPath $Target -Value $Content
Write-Host "Applied taxonomy scenario to $Target"
