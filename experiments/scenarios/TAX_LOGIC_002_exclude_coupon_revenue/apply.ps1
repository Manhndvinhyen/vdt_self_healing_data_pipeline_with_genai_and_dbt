$ErrorActionPreference = "Stop"
$ProjectRoot = Resolve-Path (Join-Path $PSScriptRoot "..\..\..")
$Target = Join-Path $ProjectRoot 'models\orders.sql'
$Backup = "$Target.bak"
if (-not (Test-Path -LiteralPath $Backup)) { Copy-Item -LiteralPath $Target -Destination $Backup } else { Copy-Item -LiteralPath $Backup -Destination $Target -Force }
$Content = Get-Content -LiteralPath $Target -Raw
$Content = $Content -replace "`r`n", "`n"
$Content = $Content.Replace('sum(amount) as total_amount', 'sum(case when payment_method != ''coupon'' then amount else 0 end) as total_amount')
Set-Content -LiteralPath $Target -Value $Content
Write-Host "Applied taxonomy scenario to $Target"

$ErrorActionPreference = "Stop"
$ProjectRoot = Resolve-Path (Join-Path $PSScriptRoot "..\..\..")
$Target = Join-Path $ProjectRoot 'tests\tax_logic_002_revenue_matches_payments.sql'
$Backup = "$Target.bak"
$Parent = Split-Path -Parent $Target
New-Item -ItemType Directory -Force -Path $Parent | Out-Null
if ((Test-Path -LiteralPath $Target) -and -not (Test-Path -LiteralPath $Backup)) { Copy-Item -LiteralPath $Target -Destination $Backup }
@'
select 1
where (select round(sum(amount), 2) from {{ ref('orders') }}) != (select round(sum(amount), 2) from {{ ref('stg_payments') }})
'@ | Set-Content -LiteralPath $Target

Write-Host "Applied taxonomy scenario to $Target"
