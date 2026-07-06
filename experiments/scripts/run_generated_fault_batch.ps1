param(
    [Parameter(Mandatory = $true)]
    [string]$BatchId,

    [Parameter(Mandatory = $true)]
    [int]$Seed,

    [string]$FaultProfile = "basic_data_quality",

    [string]$FaultTypes = "",

    [int]$MaxIterations = 5
)

$ErrorActionPreference = "Stop"

$ProjectRoot = Resolve-Path (Join-Path $PSScriptRoot "..\..")
$LocalPython = Join-Path $ProjectRoot ".venv\Scripts\python.exe"
$GeneratorScript = Join-Path $ProjectRoot "experiments\fault_generator\generate_faulty_batch.py"
$PipelineScript = Join-Path $ProjectRoot "experiments\agent\llm_patch_pipeline.py"

if (-not (Test-Path $GeneratorScript)) {
    throw "Fault generator not found: $GeneratorScript"
}

if (-not (Test-Path $PipelineScript)) {
    throw "LLM patch pipeline not found: $PipelineScript"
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
    $GeneratorArgs = @(
        $GeneratorScript,
        "--batch-id", $BatchId,
        "--seed", $Seed,
        "--fault-profile", $FaultProfile
    )
    if ($FaultTypes.Trim()) {
        $GeneratorArgs += @("--fault-types", $FaultTypes)
    }

    & $Python @GeneratorArgs
    if ($LASTEXITCODE -ne 0) {
        exit $LASTEXITCODE
    }

    & $Python $PipelineScript batch --batch-id $BatchId --max-iterations $MaxIterations
    exit $LASTEXITCODE
} finally {
    Pop-Location
}
