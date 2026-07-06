$ErrorActionPreference = "Stop"
$ProjectRoot = Resolve-Path (Join-Path $PSScriptRoot "..\..\..")
$Target = Join-Path $ProjectRoot 'macros\taxonomy_macro_001.sql'
$Backup = "$Target.bak"
$Parent = Split-Path -Parent $Target
New-Item -ItemType Directory -Force -Path $Parent | Out-Null
if ((Test-Path -LiteralPath $Target) -and -not (Test-Path -LiteralPath $Backup)) { Copy-Item -LiteralPath $Target -Destination $Backup }
@'
{% macro taxonomy_current_macro(new_arg) %}
{{ return(new_arg) }}
{% endmacro %}
'@ | Set-Content -LiteralPath $Target

Write-Host "Applied taxonomy scenario to $Target"

$ErrorActionPreference = "Stop"
$ProjectRoot = Resolve-Path (Join-Path $PSScriptRoot "..\..\..")
$Target = Join-Path $ProjectRoot 'models\taxonomy_macro_001.sql'
$Backup = "$Target.bak"
$Parent = Split-Path -Parent $Target
New-Item -ItemType Directory -Force -Path $Parent | Out-Null
if ((Test-Path -LiteralPath $Target) -and -not (Test-Path -LiteralPath $Backup)) { Copy-Item -LiteralPath $Target -Destination $Backup }
@'
select {{ taxonomy_current_macro(old_arg=1) }} as value
'@ | Set-Content -LiteralPath $Target

Write-Host "Applied taxonomy scenario to $Target"
