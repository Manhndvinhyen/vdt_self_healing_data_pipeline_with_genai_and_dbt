param(
    [Parameter(Mandatory = $true)]
    [string]$ScenarioId,

    [int]$MaxIterations = 3
)

$ErrorActionPreference = "Stop"

function Get-ChildProcessIds {
    param(
        [Parameter(Mandatory = $true)]
        [int]$ParentProcessId
    )

    $children = @(Get-CimInstance Win32_Process -Filter "ParentProcessId = $ParentProcessId" -ErrorAction SilentlyContinue)
    foreach ($child in $children) {
        [int]$child.ProcessId
        Get-ChildProcessIds -ParentProcessId ([int]$child.ProcessId)
    }
}

function Stop-ProcessTree {
    param(
        [Parameter(Mandatory = $true)]
        [int]$RootProcessId
    )

    $processIds = @(Get-ChildProcessIds -ParentProcessId $RootProcessId)
    [array]::Reverse($processIds)
    foreach ($processId in $processIds) {
        try {
            Stop-Process -Id $processId -Force -ErrorAction Stop
            Write-Host "Stopped leftover child process: $processId"
        } catch {
            # The process may have already exited between discovery and cleanup.
        }
    }

    try {
        Stop-Process -Id $RootProcessId -Force -ErrorAction Stop
        Write-Host "Stopped leftover root process: $RootProcessId"
    } catch {
        # Normal path: the root Python process already exited.
    }
}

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
    $Arguments = @(
        $AgentScript,
        "scenario",
        "--scenario-id",
        $ScenarioId,
        "--max-iterations",
        [string]$MaxIterations
    )
    $Process = Start-Process -FilePath $Python -ArgumentList $Arguments -WorkingDirectory $ProjectRoot -NoNewWindow -PassThru
    try {
        Wait-Process -Id $Process.Id
        $Process.Refresh()
        exit $Process.ExitCode
    } finally {
        Stop-ProcessTree -RootProcessId $Process.Id
    }
} finally {
    Pop-Location
}
