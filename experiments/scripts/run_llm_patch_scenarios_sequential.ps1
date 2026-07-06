param(
    [int]$MaxIterations = 5,
    [string[]]$ScenarioIds = @(),
    [switch]$StopOnFailure
)

$ErrorActionPreference = "Stop"

$ProjectRoot = Resolve-Path (Join-Path $PSScriptRoot "..\..")
$RunScript = Join-Path $ProjectRoot "experiments\scripts\run_llm_patch_scenario.ps1"
$EvalScript = Join-Path $ProjectRoot "experiments\scripts\evaluate_latest_benchmark_run.ps1"
$ScenarioRoot = Join-Path $ProjectRoot "experiments\scenarios"
$RunsRoot = Join-Path $ProjectRoot "experiments\runs"
$ResultRoot = Join-Path $ProjectRoot "experiments\benchmark\results"

if (-not (Test-Path -LiteralPath $RunScript)) { throw "Missing runner: $RunScript" }
if (-not (Test-Path -LiteralPath $EvalScript)) { throw "Missing evaluator: $EvalScript" }

if (-not $ScenarioIds -or $ScenarioIds.Count -eq 0) {
    $ScenarioIds = Get-ChildItem -LiteralPath $ScenarioRoot -Directory |
        Sort-Object Name |
        Select-Object -ExpandProperty Name
}

New-Item -ItemType Directory -Force -Path $ResultRoot | Out-Null
$Stamp = Get-Date -Format "yyyyMMdd_HHmmss"
$SummaryCsv = Join-Path $ResultRoot "sequential_$Stamp.csv"
$Rows = @()

foreach ($ScenarioId in $ScenarioIds) {
    Write-Host ""
    Write-Host "=== Running $ScenarioId ==="

    $Before = @{}
    if (Test-Path -LiteralPath $RunsRoot) {
        Get-ChildItem -LiteralPath $RunsRoot -Directory | ForEach-Object { $Before[$_.Name] = $true }
    }

    $RunExitCode = 0
    try {
        & $RunScript -ScenarioId $ScenarioId -MaxIterations $MaxIterations
        $RunExitCode = $LASTEXITCODE
    } catch {
        $RunExitCode = 1
        Write-Warning "Scenario runner failed for $ScenarioId`: $($_.Exception.Message)"
    }

    $Run = Get-ChildItem -LiteralPath $RunsRoot -Directory |
        Where-Object { -not $Before.ContainsKey($_.Name) -and $_.Name -like "*_${ScenarioId}_*" } |
        Sort-Object LastWriteTime -Descending |
        Select-Object -First 1

    if (-not $Run) {
        $Run = Get-ChildItem -LiteralPath $RunsRoot -Directory -Filter "*_${ScenarioId}_*" |
            Sort-Object LastWriteTime -Descending |
            Select-Object -First 1
    }

    $EvalExitCode = 0
    $BenchmarkSuccess = $false
    $ValidationSuccess = $false
    $Score = ""
    $RiskLevel = ""
    $AutoApplyAllowed = ""
    $RequiresHumanReview = ""
    $Reasons = ""

    if ($Run) {
        try {
            & $EvalScript -RunId $Run.Name -ScenarioId $ScenarioId
            $EvalExitCode = $LASTEXITCODE
            $Benchmark = Get-Content -LiteralPath (Join-Path $Run.FullName "benchmark_result.json") | ConvertFrom-Json
            $BenchmarkSuccess = [bool]$Benchmark.benchmark_success
            $ValidationSuccess = [bool]$Benchmark.validation_success
            $Score = $Benchmark.score
            $RiskLevel = $Benchmark.risk_level
            $AutoApplyAllowed = $Benchmark.auto_apply_allowed
            $RequiresHumanReview = $Benchmark.requires_human_review
            $Reasons = ($Benchmark.reasons -join " | ")
        } catch {
            $EvalExitCode = 1
            $Reasons = "Evaluator failed: $($_.Exception.Message)"
            Write-Warning $Reasons
        }
    } else {
        $Reasons = "No run directory was created for scenario"
        Write-Warning $Reasons
    }

    $Row = [PSCustomObject]@{
        scenario_id = $ScenarioId
        run_id = if ($Run) { $Run.Name } else { "" }
        runner_exit_code = $RunExitCode
        evaluator_exit_code = $EvalExitCode
        validation_success = $ValidationSuccess
        benchmark_success = $BenchmarkSuccess
        score = $Score
        risk_level = $RiskLevel
        auto_apply_allowed = $AutoApplyAllowed
        requires_human_review = $RequiresHumanReview
        reasons = $Reasons
    }
    $Rows += $Row
    $Rows | Export-Csv -LiteralPath $SummaryCsv -NoTypeInformation -Encoding UTF8

    if ($StopOnFailure -and (-not $BenchmarkSuccess)) {
        Write-Warning "Stopping after failed benchmark scenario: $ScenarioId"
        break
    }
}

Write-Host ""
Write-Host "Sequential benchmark summary: $SummaryCsv"
$Rows | Format-Table -AutoSize
