$ErrorActionPreference = "Stop"
$ProjectRoot = Resolve-Path (Join-Path $PSScriptRoot "..\..\..")
$Schema = Join-Path $ProjectRoot "models\staging\schema.yml"
$Seed = Join-Path $ProjectRoot "seeds\raw_customers.csv"
foreach ($Target in @($Schema, $Seed)) {
    $Backup = "$Target.bak"
    if (-not (Test-Path $Backup)) { Copy-Item -LiteralPath $Target -Destination $Backup } else { Copy-Item -LiteralPath $Backup -Destination $Target -Force }
}
$Content = Get-Content -LiteralPath $Schema -Raw
$Insert = @"
      - name: first_name
        tests:
          - accepted_values:
              arguments:
                values: ['Michael', 'Shawn', 'Kathleen']
"@
$Content = $Content -replace "  - name: stg_orders", "$Insert`n  - name: stg_orders"
Set-Content -LiteralPath $Schema -Value $Content
Add-Content -LiteralPath $Seed -Value "10001,N/A,Customer"
Write-Host "Applied C14_unstandardized_null_values"
