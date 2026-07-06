$ErrorActionPreference = "Stop"
$ProjectRoot = Resolve-Path (Join-Path $PSScriptRoot "..\..\..")
$Target = Join-Path $ProjectRoot 'tests\tax_test_005_relationship.sql'
$Backup = "$Target.bak"
$Parent = Split-Path -Parent $Target
New-Item -ItemType Directory -Force -Path $Parent | Out-Null
if ((Test-Path -LiteralPath $Target) -and -not (Test-Path -LiteralPath $Backup)) { Copy-Item -LiteralPath $Target -Destination $Backup }
@'
select o.* from {{ ref('orders') }} o left join {{ ref('customers') }} c on o.customer_id = c.customer_id where c.customer_id is not null
'@ | Set-Content -LiteralPath $Target

Write-Host "Applied taxonomy scenario to $Target"
