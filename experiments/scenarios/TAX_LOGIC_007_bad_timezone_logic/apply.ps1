$ErrorActionPreference = "Stop"
$ProjectRoot = Resolve-Path (Join-Path $PSScriptRoot "..\..\..")
$Target = Join-Path $ProjectRoot 'models\taxonomy_bad_timezone.sql'
$Backup = "$Target.bak"
$Parent = Split-Path -Parent $Target
New-Item -ItemType Directory -Force -Path $Parent | Out-Null
if ((Test-Path -LiteralPath $Target) -and -not (Test-Path -LiteralPath $Backup)) { Copy-Item -LiteralPath $Target -Destination $Backup }
@'
select convert_timezone('UTC', 'Asia/Ho_Chi_Minh', current_timestamp) as converted_at
'@ | Set-Content -LiteralPath $Target

Write-Host "Applied taxonomy scenario to $Target"
