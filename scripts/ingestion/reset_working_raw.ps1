param()

$ErrorActionPreference = "Stop"

$ProjectRoot = Resolve-Path (Join-Path $PSScriptRoot "..\..")
$WorkingRaw = Join-Path $ProjectRoot "data\working_raw"

New-Item -ItemType Directory -Force -Path $WorkingRaw | Out-Null
Get-ChildItem -LiteralPath $WorkingRaw -File -Filter "*.csv" -ErrorAction SilentlyContinue |
    Remove-Item -Force

Write-Host "Reset working raw layer: $WorkingRaw"
