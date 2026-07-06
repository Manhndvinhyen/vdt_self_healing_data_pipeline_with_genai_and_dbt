param(
    [Parameter(Mandatory = $true)]
    [string]$BatchId
)

$ErrorActionPreference = "Stop"

$ProjectRoot = Resolve-Path (Join-Path $PSScriptRoot "..\..")
$BatchDir = Join-Path $ProjectRoot "data\incoming_batches\$BatchId"
$WorkingRaw = Join-Path $ProjectRoot "data\working_raw"
$RequiredFiles = @("raw_customers.csv", "raw_orders.csv", "raw_payments.csv")

if (-not (Test-Path $BatchDir)) {
    throw "Unknown batch_id: $BatchId. Directory not found: $BatchDir"
}

New-Item -ItemType Directory -Force -Path $WorkingRaw | Out-Null

foreach ($file in $RequiredFiles) {
    $source = Join-Path $BatchDir $file
    if (-not (Test-Path $source)) {
        throw "Batch $BatchId is missing required file: $file"
    }
    Copy-Item -LiteralPath $source -Destination (Join-Path $WorkingRaw $file) -Force
}

Write-Host "Ingested batch $BatchId into $WorkingRaw"
