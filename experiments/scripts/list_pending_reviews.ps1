param(
    [int]$Limit = 50
)

$ErrorActionPreference = "Stop"

$ProjectRoot = Resolve-Path (Join-Path $PSScriptRoot "..\..")
$RunsRoot = Join-Path $ProjectRoot "experiments\runs"

if (-not (Test-Path -LiteralPath $RunsRoot)) {
    throw "Runs directory not found: $RunsRoot"
}

$Rows = Get-ChildItem -LiteralPath $RunsRoot -Directory |
    Sort-Object LastWriteTime -Descending |
    ForEach-Object {
        $RunDir = $_
        $GuardPath = Join-Path $RunDir.FullName "repair_guard_report.json"
        if (-not (Test-Path -LiteralPath $GuardPath)) {
            return
        }
        $ApprovalPath = Join-Path $RunDir.FullName "human_approval.json"
        if (Test-Path -LiteralPath $ApprovalPath) {
            return
        }
        $Guard = Get-Content -LiteralPath $GuardPath -Raw | ConvertFrom-Json
        if (-not $Guard.requires_human_review) {
            return
        }
        [PSCustomObject]@{
            run_id = $RunDir.Name
            risk_level = $Guard.risk_level
            scenario_id = $Guard.scenario_id
            auto_apply_allowed = $Guard.auto_apply_allowed
            reasons = (($Guard.risk_reasons | Select-Object -First 3) -join " | ")
            report = Join-Path $RunDir.FullName "repair_guard_report.md"
        }
    } |
    Select-Object -First $Limit

if (-not $Rows) {
    Write-Host "No pending human reviews found."
    exit 0
}

$Rows | Format-Table -AutoSize
