param(
    [Parameter(Mandatory = $true)]
    [string]$ScenarioId
)

$ErrorActionPreference = "Stop"

$ProjectRoot = Resolve-Path (Join-Path $PSScriptRoot "..\..")
$RunScript = Join-Path $ProjectRoot "experiments\scripts\run_scenario.ps1"
$DiagnoseScript = Join-Path $ProjectRoot "experiments\scripts\diagnose_scenario.ps1"
$DiagnosisPath = Join-Path $ProjectRoot "experiments\results\$ScenarioId\diagnosis.json"

if (-not (Test-Path $RunScript)) {
    throw "Scenario runner not found: $RunScript"
}
if (-not (Test-Path $DiagnoseScript)) {
    throw "Diagnosis wrapper not found: $DiagnoseScript"
}

Push-Location $ProjectRoot
try {
    Write-Host "Running scenario $ScenarioId..."
    & $RunScript $ScenarioId
    $ScenarioExitCode = $LASTEXITCODE
    Write-Host "Scenario runner exit code: $ScenarioExitCode"

    Write-Host "Running diagnosis agent..."
    & $DiagnoseScript $ScenarioId
    if ($LASTEXITCODE -ne 0) {
        exit $LASTEXITCODE
    }

    if (-not (Test-Path $DiagnosisPath)) {
        throw "Diagnosis file was not created: $DiagnosisPath"
    }

    $Diagnosis = Get-Content -LiteralPath $DiagnosisPath -Raw | ConvertFrom-Json
    Write-Host ""
    Write-Host "Diagnosis summary"
    Write-Host "Root cause: $($Diagnosis.root_cause)"
    Write-Host "Suggested fix: $($Diagnosis.suggested_fix)"
    Write-Host "Diagnosis saved to: $DiagnosisPath"
    exit 0
} finally {
    Pop-Location
}
