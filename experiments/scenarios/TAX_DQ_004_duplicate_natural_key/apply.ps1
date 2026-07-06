$ErrorActionPreference = "Stop"
$ProjectRoot = Resolve-Path (Join-Path $PSScriptRoot "..\..\..")
$Target = Join-Path $ProjectRoot 'seeds\raw_customers.csv'
$Backup = "$Target.bak"
if (-not (Test-Path -LiteralPath $Backup)) { Copy-Item -LiteralPath $Target -Destination $Backup } else { Copy-Item -LiteralPath $Backup -Destination $Target -Force }
Add-Content -LiteralPath $Target -Value '999004, Michael ,P.'
Write-Host "Applied taxonomy scenario to $Target"

$ErrorActionPreference = "Stop"
$ProjectRoot = Resolve-Path (Join-Path $PSScriptRoot "..\..\..")
$Target = Join-Path $ProjectRoot 'tests\tax_dq_004_no_duplicate_customer_names.sql'
$Backup = "$Target.bak"
$Parent = Split-Path -Parent $Target
New-Item -ItemType Directory -Force -Path $Parent | Out-Null
if ((Test-Path -LiteralPath $Target) -and -not (Test-Path -LiteralPath $Backup)) { Copy-Item -LiteralPath $Target -Destination $Backup }
@'
select lower(trim(first_name)) as first_name, lower(trim(last_name)) as last_name
from {{ ref('stg_customers') }}
group by 1, 2
having count(*) > 1
'@ | Set-Content -LiteralPath $Target

Write-Host "Applied taxonomy scenario to $Target"
