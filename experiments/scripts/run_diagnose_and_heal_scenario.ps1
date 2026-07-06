param(
    [Parameter(Mandatory = $true)]
    [string]$ScenarioId
)

$ErrorActionPreference = "Stop"

Write-Warning "Deprecated legacy handler path. Use experiments\scripts\run_llm_patch_scenario.ps1 for LLM-generated patching."

$ProjectRoot = Resolve-Path (Join-Path $PSScriptRoot "..\..")
$RunAndDiagnoseScript = Join-Path $ProjectRoot "experiments\scripts\run_and_diagnose_scenario.ps1"
$HealScript = Join-Path $ProjectRoot "experiments\scripts\heal_scenario.ps1"
$HealingResultPath = Join-Path $ProjectRoot "experiments\results\$ScenarioId\healing_result.json"

if (-not (Test-Path $RunAndDiagnoseScript)) {
    throw "Run-and-diagnose script not found: $RunAndDiagnoseScript"
}
if (-not (Test-Path $HealScript)) {
    throw "Heal script not found: $HealScript"
}

Push-Location $ProjectRoot
try {
    Write-Host "Running scenario and diagnosis for $ScenarioId..."
    & $RunAndDiagnoseScript $ScenarioId
    if ($LASTEXITCODE -ne 0) {
        exit $LASTEXITCODE
    }

    Write-Host "Applying controlled self-healing fix..."
    & $HealScript $ScenarioId
    $HealExitCode = $LASTEXITCODE

    if (Test-Path $HealingResultPath) {
        $HealingResult = Get-Content -LiteralPath $HealingResultPath -Raw | ConvertFrom-Json
        Write-Host ""
        Write-Host "Healing summary"
        Write-Host "Recovery success: $($HealingResult.recovery_success)"
        Write-Host "Validation command: $($HealingResult.validation_command)"
        Write-Host "Healing result: $HealingResultPath"
        Write-Host "Healing artifacts: $($HealingResult.healing_artifact_dir)"
    }

    exit $HealExitCode
} finally {
    Pop-Location
}
