$ErrorActionPreference = "Stop"
$ProjectRoot = Resolve-Path (Join-Path $PSScriptRoot "..\..\..")
$Target = Join-Path $ProjectRoot 'models\staging\schema.yml'
$Backup = "$Target.bak"
if (-not (Test-Path -LiteralPath $Backup)) { Copy-Item -LiteralPath $Target -Destination $Backup } else { Copy-Item -LiteralPath $Backup -Destination $Target -Force }
$Content = Get-Content -LiteralPath $Target -Raw
$Content = $Content -replace "`r`n", "`n"
$Content = $Content.Replace('values: [''placed'', ''shipped'', ''completed'', ''return_pending'', ''returned'']', 'valuez: [''placed'', ''shipped'', ''completed'', ''return_pending'', ''returned'']')
Set-Content -LiteralPath $Target -Value $Content
Write-Host "Applied taxonomy scenario to $Target"
