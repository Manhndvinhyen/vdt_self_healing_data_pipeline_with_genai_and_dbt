param(
    [Parameter(Mandatory = $true)]
    [string]$BatchId,

    [Parameter(Mandatory = $true)]
    [string]$ReportDir
)

$ErrorActionPreference = "Stop"

$ProjectRoot = Resolve-Path (Join-Path $PSScriptRoot "..\..")
$WorkingRaw = Join-Path $ProjectRoot "data\working_raw"
$QuarantineRoot = Join-Path $ProjectRoot "data\quarantine\$BatchId"
$ReportQuarantine = Join-Path $ReportDir "quarantined_records.csv"
$Actions = New-Object System.Collections.Generic.List[string]

New-Item -ItemType Directory -Force -Path $QuarantineRoot | Out-Null

function Write-QuarantineRows {
    param(
        [string]$FileName,
        [object[]]$Rows,
        [string]$Reason
    )
    if (-not $Rows -or $Rows.Count -eq 0) {
        return
    }
    $target = Join-Path $QuarantineRoot $FileName
    $Rows | Export-Csv -LiteralPath $target -NoTypeInformation
    foreach ($row in $Rows) {
        [pscustomobject]@{
            batch_id = $BatchId
            source_file = $FileName
            reason = $Reason
            row_json = ($row | ConvertTo-Json -Compress)
        } | Export-Csv -LiteralPath $ReportQuarantine -NoTypeInformation -Append
    }
}

$customersPath = Join-Path $WorkingRaw "raw_customers.csv"
if (Test-Path $customersPath) {
    $customers = @(Import-Csv -LiteralPath $customersPath)
    $badCustomers = @($customers | Where-Object { -not "$($_.id)".Trim() })
    if ($badCustomers.Count -gt 0) {
        $cleanCustomers = @($customers | Where-Object { "$($_.id)".Trim() })
        $cleanCustomers | Export-Csv -LiteralPath $customersPath -NoTypeInformation
        Write-QuarantineRows -FileName "raw_customers.csv" -Rows $badCustomers -Reason "blank_customer_id"
        $Actions.Add("Quarantined $($badCustomers.Count) customer row(s) with blank id.")
    }
}

$ordersPath = Join-Path $WorkingRaw "raw_orders.csv"
if (Test-Path $ordersPath) {
    $orders = @(Import-Csv -LiteralPath $ordersPath)
    $seen = @{}
    $cleanOrders = @()
    $badOrders = @()
    foreach ($order in $orders) {
        $key = "$($order.id)".Trim()
        if ($seen.ContainsKey($key)) {
            $badOrders += $order
        } else {
            $seen[$key] = $true
            $cleanOrders += $order
        }
    }
    if ($badOrders.Count -gt 0) {
        $cleanOrders | Export-Csv -LiteralPath $ordersPath -NoTypeInformation
        Write-QuarantineRows -FileName "raw_orders.csv" -Rows $badOrders -Reason "duplicate_order_id"
        $Actions.Add("Quarantined $($badOrders.Count) duplicate order row(s), keeping first occurrence.")
    }
}

$paymentsPath = Join-Path $WorkingRaw "raw_payments.csv"
if (Test-Path $paymentsPath) {
    $header = (Get-Content -LiteralPath $paymentsPath -First 1).Split(",")
    if (($header -contains "payment_amount") -and -not ($header -contains "amount")) {
        $payments = @(Import-Csv -LiteralPath $paymentsPath)
        $normalized = foreach ($payment in $payments) {
            [pscustomobject]@{
                id = $payment.id
                order_id = $payment.order_id
                payment_method = $payment.payment_method
                amount = $payment.payment_amount
            }
        }
        $normalized | Export-Csv -LiteralPath $paymentsPath -NoTypeInformation
        "batch_id,source_file,reason,row_json" | Set-Content -LiteralPath (Join-Path $ReportDir "schema_drift_action.csv")
        [pscustomobject]@{
            batch_id = $BatchId
            source_file = "raw_payments.csv"
            reason = "safe_rename_payment_amount_to_amount"
            row_json = "{}"
        } | Export-Csv -LiteralPath (Join-Path $ReportDir "schema_drift_action.csv") -NoTypeInformation -Append
        $Actions.Add("Normalized schema drift: raw_payments.payment_amount -> amount.")
    }
}

if ($Actions.Count -eq 0) {
    $Actions.Add("No controlled quarantine or schema normalization action was required.")
}

$Actions | Set-Content -LiteralPath (Join-Path $ReportDir "repair_actions.txt")
$Actions
