param(
    [int]$MaxIterations = 3,
    [string[]]$ScenarioIds = @(),
    [switch]$StopOnFailure
)

$ErrorActionPreference = "Stop"

$ProjectRoot = Resolve-Path (Join-Path $PSScriptRoot "..\..")
$SequentialScript = Join-Path $ProjectRoot "experiments\scripts\run_llm_patch_scenarios_sequential.ps1"

if (-not (Test-Path -LiteralPath $SequentialScript)) {
    throw "Sequential scenario runner not found: $SequentialScript"
}

Push-Location $ProjectRoot
try {
    $Arguments = @{
        MaxIterations = $MaxIterations
    }
    if ($ScenarioIds -and $ScenarioIds.Count -gt 0) {
        $Arguments["ScenarioIds"] = $ScenarioIds
    }
    if ($StopOnFailure) {
        $Arguments["StopOnFailure"] = $true
    }

    & $SequentialScript @Arguments
    exit $LASTEXITCODE
} finally {
    Pop-Location
}
