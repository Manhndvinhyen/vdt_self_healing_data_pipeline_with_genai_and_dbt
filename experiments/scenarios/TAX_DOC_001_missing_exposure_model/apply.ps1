$ErrorActionPreference = "Stop"
$ProjectRoot = Resolve-Path (Join-Path $PSScriptRoot "..\..\..")
$Target = Join-Path $ProjectRoot 'models\taxonomy_doc_001.yml'
$Backup = "$Target.bak"
$Parent = Split-Path -Parent $Target
New-Item -ItemType Directory -Force -Path $Parent | Out-Null
if ((Test-Path -LiteralPath $Target) -and -not (Test-Path -LiteralPath $Backup)) { Copy-Item -LiteralPath $Target -Destination $Backup }
@'
version: 2

exposures:
  - name: taxonomy_doc_001_dashboard
    type: dashboard
    maturity: low
    owner:
      name: analytics
      email: analytics@example.com
    depends_on:
      - ref('missing_taxonomy_doc_model')
'@ | Set-Content -LiteralPath $Target

Write-Host "Applied taxonomy scenario to $Target"
