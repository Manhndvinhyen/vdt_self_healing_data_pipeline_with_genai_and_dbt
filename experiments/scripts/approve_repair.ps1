param(
    [Parameter(Mandatory = $true)]
    [string]$RunId,

    [ValidateSet("approved", "rejected")]
    [string]$Decision = "approved",

    [string]$Reviewer = $env:USERNAME,

    [string]$Notes = ""
)

$ErrorActionPreference = "Stop"

$ProjectRoot = Resolve-Path (Join-Path $PSScriptRoot "..\..")
$RunDir = Join-Path $ProjectRoot "experiments\runs\$RunId"
$GuardReport = Join-Path $RunDir "repair_guard_report.json"
$ApprovalFile = Join-Path $RunDir "human_approval.json"

if (-not (Test-Path -LiteralPath $RunDir)) {
    throw "Run directory not found: $RunDir"
}

$Guard = $null
if (Test-Path -LiteralPath $GuardReport) {
    $Guard = Get-Content -LiteralPath $GuardReport -Raw | ConvertFrom-Json
}

$Approval = [PSCustomObject]@{
    run_id = $RunId
    decision = $Decision
    reviewer = $Reviewer
    reviewed_at = (Get-Date).ToString("o")
    notes = $Notes
    guard_risk_level = if ($Guard) { $Guard.risk_level } else { "" }
    guard_auto_apply_allowed = if ($Guard) { $Guard.auto_apply_allowed } else { $null }
    guard_requires_human_review = if ($Guard) { $Guard.requires_human_review } else { $null }
}

$Approval | ConvertTo-Json -Depth 10 | Set-Content -LiteralPath $ApprovalFile -Encoding UTF8
Write-Host "Wrote human approval decision: $ApprovalFile"
