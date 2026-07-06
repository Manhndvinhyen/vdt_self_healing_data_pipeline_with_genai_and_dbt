param(
    [Parameter(Mandatory = $true)]
    [string]$ScenarioId
)

$ErrorActionPreference = "Stop"

Write-Warning "Deprecated legacy handler path. Use experiments\scripts\run_llm_patch_scenario.ps1 for LLM-generated patching."

$ProjectRoot = Resolve-Path (Join-Path $PSScriptRoot "..\..")
$FixAgent = Join-Path $ProjectRoot "experiments\agent\dbt_fix_agent.py"
$LocalPython = Join-Path $ProjectRoot ".venv\Scripts\python.exe"

if (-not (Test-Path $FixAgent)) {
    throw "Fix agent not found: $FixAgent"
}

if (Test-Path $LocalPython) {
    $Python = $LocalPython
} else {
    $PythonCommand = Get-Command python -ErrorAction SilentlyContinue
    if (-not $PythonCommand) {
        throw "Python was not found on PATH and .venv\Scripts\python.exe does not exist."
    }
    $Python = $PythonCommand.Source
}

Push-Location $ProjectRoot
try {
    & $Python $FixAgent --scenario $ScenarioId
    exit $LASTEXITCODE
} finally {
    Pop-Location
}
