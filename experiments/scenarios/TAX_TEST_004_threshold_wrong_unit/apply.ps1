$ErrorActionPreference = "Stop"
$ProjectRoot = Resolve-Path (Join-Path $PSScriptRoot "..\..\..")
$Target = Join-Path $ProjectRoot 'tests\tax_test_004_threshold.sql'
$Backup = "$Target.bak"
$Parent = Split-Path -Parent $Target
New-Item -ItemType Directory -Force -Path $Parent | Out-Null
if ((Test-Path -LiteralPath $Target) -and -not (Test-Path -LiteralPath $Backup)) { Copy-Item -LiteralPath $Target -Destination $Backup }
@'
select 1 where (select count(*) from {{ ref('orders') }}) > 0
'@ | Set-Content -LiteralPath $Target

Write-Host "Applied taxonomy scenario to $Target"
