param(
    [Parameter(Mandatory = $true)]
    [string]$BatchId,

    [int]$MaxIterations = 3
)

$ErrorActionPreference = "Stop"

$ProjectRoot = Resolve-Path (Join-Path $PSScriptRoot "..\..")
$AgentScript = Join-Path $ProjectRoot "experiments\agent\llm_patch_pipeline.py"
$LocalPython = Join-Path $ProjectRoot ".venv\Scripts\python.exe"

if (-not (Test-Path $AgentScript)) {
    throw "LLM patch pipeline not found: $AgentScript"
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
    & $Python $AgentScript batch --batch-id $BatchId --max-iterations $MaxIterations
    exit $LASTEXITCODE
} finally {
    Pop-Location
}
