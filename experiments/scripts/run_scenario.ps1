param(
    [Parameter(Mandatory = $true)]
    [string]$ScenarioId
)

$ErrorActionPreference = "Stop"

$ProjectRoot = Resolve-Path (Join-Path $PSScriptRoot "..\..")
$ScenarioDir = Join-Path $ProjectRoot "experiments\scenarios\$ScenarioId"
$ResultsDir = Join-Path $ProjectRoot "experiments\results\$ScenarioId"
$OutputFile = Join-Path $ResultsDir "command_output.txt"

if (-not (Test-Path $ScenarioDir)) {
    throw "Unknown scenario: $ScenarioId"
}

New-Item -ItemType Directory -Force -Path $ResultsDir | Out-Null
Remove-Item -LiteralPath $OutputFile -Force -ErrorAction SilentlyContinue

function Write-Log {
    param([string]$Message)
    $Message | Tee-Object -FilePath $OutputFile -Append | Out-Null
}

function Invoke-StepScript {
    param([string]$ScriptPath)
    if (Test-Path $ScriptPath) {
        Write-Log ""
        Write-Log "### Running $ScriptPath"
        & $ScriptPath 2>&1 | Tee-Object -FilePath $OutputFile -Append
    }
}

function Invoke-AllRestores {
    Get-ChildItem -LiteralPath (Join-Path $ProjectRoot "experiments\scenarios") -Directory |
        ForEach-Object {
            Invoke-StepScript (Join-Path $_.FullName "restore.ps1")
        }
}

function Invoke-Dbt {
    param([string[]]$Arguments)

    $LocalDbt = Join-Path $ProjectRoot ".venv\Scripts\dbt.exe"
    $Dbt = Get-Command dbt -ErrorAction SilentlyContinue
    if (Test-Path $LocalDbt) {
        $Executable = $LocalDbt
        $CommandArgs = $Arguments
    } elseif ($Dbt) {
        $Executable = $Dbt.Source
        $CommandArgs = $Arguments
    } else {
        $Uv = Get-Command uv -ErrorAction SilentlyContinue
        if (-not $Uv) {
            throw "Neither dbt nor uv was found on PATH."
        }
        $Executable = $Uv.Source
        $CommandArgs = @("run", "dbt") + $Arguments
    }

    Write-Log ""
    Write-Log "### Running dbt $($Arguments -join ' ')"
    Push-Location $ProjectRoot
    try {
        $PreviousErrorActionPreference = $ErrorActionPreference
        $ErrorActionPreference = "Continue"
        & $Executable @CommandArgs 2>&1 |
            ForEach-Object { $_ | Tee-Object -FilePath $OutputFile -Append } |
            Out-Null
        $ExitCode = $LASTEXITCODE
        return $ExitCode
    } finally {
        $ErrorActionPreference = $PreviousErrorActionPreference
        Pop-Location
    }
}

function Copy-Artifact {
    param(
        [string]$Source,
        [string]$DestinationName
    )
    if (Test-Path $Source) {
        Copy-Item -LiteralPath $Source -Destination (Join-Path $ResultsDir $DestinationName) -Force
    }
}

Invoke-AllRestores
Invoke-StepScript (Join-Path $ScenarioDir "apply.ps1")

$ExitCodes = @()
switch ($ScenarioId) {
    "D01_null_customer_id" {
        $ExitCodes += Invoke-Dbt -Arguments @("seed", "--full-refresh")
        $ExitCodes += Invoke-Dbt -Arguments @("test")
    }
    "D02_duplicate_customer_id" {
        $ExitCodes += Invoke-Dbt -Arguments @("seed", "--full-refresh")
        $ExitCodes += Invoke-Dbt -Arguments @("test")
    }
    "D03_invalid_order_status" {
        $ExitCodes += Invoke-Dbt -Arguments @("seed", "--full-refresh")
        $ExitCodes += Invoke-Dbt -Arguments @("test")
    }
    "D04_broken_relationship_order_customer" {
        $ExitCodes += Invoke-Dbt -Arguments @("seed", "--full-refresh")
        $ExitCodes += Invoke-Dbt -Arguments @("test")
    }
    "S01_missing_column_order_date" {
        $ExitCodes += Invoke-Dbt -Arguments @("seed", "--full-refresh")
        $ExitCodes += Invoke-Dbt -Arguments @("run")
    }
    "T01_wrong_ref_model" {
        $ExitCodes += Invoke-Dbt -Arguments @("compile")
    }
    default {
        throw "No dbt command is configured for scenario: $ScenarioId"
    }
}

Copy-Artifact (Join-Path $ProjectRoot "target\run_results.json") "run_results.json"
Copy-Artifact (Join-Path $ProjectRoot "target\manifest.json") "manifest.json"
Copy-Artifact (Join-Path $ProjectRoot "logs\dbt.log") "dbt.log"
Copy-Artifact (Join-Path $ProjectRoot "dbt.log") "dbt.log"

$Detected = $ExitCodes | Where-Object { $_ -ne 0 }
Write-Log ""
Write-Log "### Scenario $ScenarioId finished with exit codes: $($ExitCodes -join ', ')"
Write-Log "### Artifacts copied to $ResultsDir"

if ($Detected.Count -gt 0) {
    exit 1
}
exit 0
