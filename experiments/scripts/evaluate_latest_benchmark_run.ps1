param(
    [string]$RunId = "",
    [string]$ScenarioId = "",
    [switch]$NoAggregate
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
$Python = Join-Path $ProjectRoot ".venv\Scripts\python.exe"
if (-not (Test-Path -LiteralPath $Python)) {
    $Python = "python"
}

$ArgsList = @(Join-Path $ProjectRoot "experiments\benchmark\evaluate_run.py")
if ($RunId) { $ArgsList += @("--run-id", $RunId) }
if ($ScenarioId) { $ArgsList += @("--scenario-id", $ScenarioId) }
if ($NoAggregate) { $ArgsList += "--no-aggregate" }

$Process = Start-Process -FilePath $Python -ArgumentList $ArgsList -WorkingDirectory $ProjectRoot -NoNewWindow -PassThru
try {
    Wait-Process -Id $Process.Id
    $Process.Refresh()
    exit $Process.ExitCode
} finally {
    Stop-ProcessTree -RootProcessId $Process.Id
}
