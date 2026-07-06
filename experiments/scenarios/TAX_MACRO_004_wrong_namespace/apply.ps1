$ErrorActionPreference = "Stop"
$ProjectRoot = Resolve-Path (Join-Path $PSScriptRoot "..\..\..")
$Target = Join-Path $ProjectRoot 'models\taxonomy_macro_004.sql'
$Backup = "$Target.bak"
$Parent = Split-Path -Parent $Target
New-Item -ItemType Directory -Force -Path $Parent | Out-Null
if ((Test-Path -LiteralPath $Target) -and -not (Test-Path -LiteralPath $Backup)) { Copy-Item -LiteralPath $Target -Destination $Backup }
@'
select {{ wrong_namespace.taxonomy_identity(1) }} as value
'@ | Set-Content -LiteralPath $Target

Write-Host "Applied taxonomy scenario to $Target"
