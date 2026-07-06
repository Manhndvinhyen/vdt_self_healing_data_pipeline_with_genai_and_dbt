param(
    [Parameter(Mandatory = $true)]
    [string]$BatchId,

    [switch]$TryOllama
)

$ErrorActionPreference = "Stop"

Write-Warning "Legacy ingestion simulation path. For LLM-generated patching, use experiments\scripts\run_llm_patch_batch.ps1."

$ProjectRoot = Resolve-Path (Join-Path $PSScriptRoot "..\..")
$Timestamp = Get-Date -Format "yyyyMMdd_HHmmss"
$ReportDir = Join-Path $ProjectRoot "experiments\ingestion_runs\${Timestamp}_${BatchId}"
$CommandHistory = Join-Path $ReportDir "dbt_command_history.txt"
$SeedBackupDir = Join-Path $ReportDir "seed_backups"
$SeedDir = Join-Path $ProjectRoot "seeds"
$WorkingRaw = Join-Path $ProjectRoot "data\working_raw"
$RequiredSeedFiles = @("raw_customers.csv", "raw_orders.csv", "raw_payments.csv")

New-Item -ItemType Directory -Force -Path $ReportDir | Out-Null
New-Item -ItemType Directory -Force -Path $SeedBackupDir | Out-Null
"$BatchId" | Set-Content -LiteralPath (Join-Path $ReportDir "batch_id.txt")
"batch_ingestion_simulation" | Set-Content -LiteralPath (Join-Path $ReportDir "mode.txt")

function Get-Python {
    $local = Join-Path $ProjectRoot ".venv\Scripts\python.exe"
    if (Test-Path $local) {
        return $local
    }
    $command = Get-Command python -ErrorAction SilentlyContinue
    if (-not $command) {
        throw "Python was not found on PATH and .venv\Scripts\python.exe does not exist."
    }
    return $command.Source
}

function Get-DbtInvocation {
    $local = Join-Path $ProjectRoot ".venv\Scripts\dbt.exe"
    if (Test-Path $local) {
        return @{ Executable = $local; Prefix = @() }
    }
    $dbt = Get-Command dbt -ErrorAction SilentlyContinue
    if ($dbt) {
        return @{ Executable = $dbt.Source; Prefix = @() }
    }
    $uv = Get-Command uv -ErrorAction SilentlyContinue
    if ($uv) {
        return @{ Executable = $uv.Source; Prefix = @("run", "dbt") }
    }
    throw "Neither dbt nor uv was found on PATH."
}

function Invoke-LoggedCommand {
    param(
        [string]$Label,
        [string]$Executable,
        [string[]]$Arguments,
        [string]$OutputName
    )
    $outputPath = Join-Path $ReportDir $OutputName
    $commandLine = "$Executable $($Arguments -join ' ')"
    "### $Label" | Add-Content -LiteralPath $CommandHistory
    $commandLine | Add-Content -LiteralPath $CommandHistory
    Push-Location $ProjectRoot
    try {
        $PreviousErrorActionPreference = $ErrorActionPreference
        $ErrorActionPreference = "Continue"
        & $Executable @Arguments 2>&1 |
            Tee-Object -FilePath $outputPath |
            Out-Null
        $exitCode = $LASTEXITCODE
    } finally {
        $ErrorActionPreference = $PreviousErrorActionPreference
        Pop-Location
    }
    "exit_code=$exitCode" | Add-Content -LiteralPath $CommandHistory
    "" | Add-Content -LiteralPath $CommandHistory
    return $exitCode
}

function Invoke-DbtStep {
    param(
        [string]$Label,
        [string[]]$DbtArguments,
        [string]$OutputName
    )
    $dbt = Get-DbtInvocation
    $args = @($dbt.Prefix) + $DbtArguments
    return Invoke-LoggedCommand -Label $Label -Executable $dbt.Executable -Arguments $args -OutputName $OutputName
}

function Copy-Artifact {
    param([string]$Source, [string]$DestinationName)
    if (Test-Path $Source) {
        Copy-Item -LiteralPath $Source -Destination (Join-Path $ReportDir $DestinationName) -Force
    }
}

function Sync-WorkingRawToSeeds {
    foreach ($file in $RequiredSeedFiles) {
        $source = Join-Path $WorkingRaw $file
        if (-not (Test-Path $source)) {
            throw "Working raw file is missing: $source"
        }
        Copy-Item -LiteralPath $source -Destination (Join-Path $SeedDir $file) -Force
    }
}

function Write-Summary {
    param([bool]$InitialSuccess, [bool]$ValidationSuccess)
    $diagnosisPath = Join-Path $ReportDir "diagnosis.json"
    $diagnosis = $null
    if (Test-Path $diagnosisPath) {
        $diagnosis = Get-Content -LiteralPath $diagnosisPath -Raw | ConvertFrom-Json
    }
    $lines = @(
        "# Ingestion Simulation Summary",
        "",
        "- Batch: ``$BatchId``",
        "- Mode: ``batch_ingestion_simulation``",
        "- Initial dbt success: ``$InitialSuccess``",
        "- Validation success: ``$ValidationSuccess``"
    )
    if ($diagnosis) {
        $lines += "- Failure category: ``$($diagnosis.failure_category)``"
        $lines += "- Root cause: $($diagnosis.root_cause)"
        $lines += "- Suggested action: $($diagnosis.suggested_action)"
    }
    $lines += ""
    $lines += "Artifacts and reports are saved in this directory."
    $lines | Set-Content -LiteralPath (Join-Path $ReportDir "summary.md")
}

$python = Get-Python
$seedRestoreNeeded = $false
$initialSuccess = $false
$validationSuccess = $false

try {
    foreach ($file in $RequiredSeedFiles) {
        Copy-Item -LiteralPath (Join-Path $SeedDir $file) -Destination (Join-Path $SeedBackupDir $file) -Force
    }
    $seedRestoreNeeded = $true

    & (Join-Path $PSScriptRoot "reset_working_raw.ps1")
    & (Join-Path $PSScriptRoot "ingest_batch.ps1") -BatchId $BatchId
    Copy-Item -Path (Join-Path $WorkingRaw "*.csv") -Destination $ReportDir -Force
    Sync-WorkingRawToSeeds

    $exitCodes = [ordered]@{}
    $exitCodes["debug"] = Invoke-DbtStep -Label "dbt debug" -DbtArguments @("debug") -OutputName "dbt_debug_output.txt"
    $exitCodes["parse"] = Invoke-DbtStep -Label "dbt parse" -DbtArguments @("parse") -OutputName "dbt_parse_output.txt"
    $exitCodes["compile"] = Invoke-DbtStep -Label "dbt compile" -DbtArguments @("compile") -OutputName "dbt_compile_output.txt"
    $exitCodes["seed"] = Invoke-DbtStep -Label "dbt seed --full-refresh" -DbtArguments @("seed", "--full-refresh") -OutputName "dbt_seed_output.txt"
    $exitCodes["build"] = Invoke-DbtStep -Label "dbt build" -DbtArguments @("build") -OutputName "dbt_build_output.txt"
    $initialSuccess = -not ($exitCodes.Values | Where-Object { $_ -ne 0 })

    Copy-Artifact (Join-Path $ProjectRoot "target\run_results.json") "run_results.json"
    Copy-Artifact (Join-Path $ProjectRoot "target\manifest.json") "manifest.json"
    Copy-Artifact (Join-Path $ProjectRoot "logs\dbt.log") "dbt.log"

    & $python (Join-Path $PSScriptRoot "build_failure_context.py") --project-root $ProjectRoot --report-dir $ReportDir --batch-id $BatchId
    $diagnoseArgs = @((Join-Path $PSScriptRoot "diagnose_ingestion.py"), "--report-dir", $ReportDir, "--batch-id", $BatchId)
    if ($TryOllama) {
        $diagnoseArgs += "--try-ollama"
    }
    & $python @diagnoseArgs

    $diagnosis = Get-Content -LiteralPath (Join-Path $ReportDir "diagnosis.json") -Raw | ConvertFrom-Json
    if ($diagnosis.failure_category -ne "No failure detected") {
        & (Join-Path $PSScriptRoot "quarantine_bad_records.ps1") -BatchId $BatchId -ReportDir $ReportDir | Out-Host
        Sync-WorkingRawToSeeds
        $validationSeed = Invoke-DbtStep -Label "validation dbt seed --full-refresh" -DbtArguments @("seed", "--full-refresh") -OutputName "validation_seed_output.txt"
        $validationBuild = Invoke-DbtStep -Label "validation dbt build" -DbtArguments @("build") -OutputName "validation_build_output.txt"
        $validationSuccess = ($validationSeed -eq 0 -and $validationBuild -eq 0)
        Copy-Artifact (Join-Path $ProjectRoot "target\run_results.json") "validation_run_results.json"
        Copy-Artifact (Join-Path $ProjectRoot "target\manifest.json") "validation_manifest.json"
        Copy-Artifact (Join-Path $ProjectRoot "logs\dbt.log") "validation_dbt.log"
        @{
            batch_id = $BatchId
            validation_success = $validationSuccess
            validation_exit_codes = @($validationSeed, $validationBuild)
            validation_commands = @("dbt seed --full-refresh", "dbt build")
        } | ConvertTo-Json -Depth 6 | Set-Content -LiteralPath (Join-Path $ReportDir "validation_result.json")
    } else {
        $validationSuccess = $initialSuccess
        @{
            batch_id = $BatchId
            validation_success = $validationSuccess
            validation_exit_codes = @()
            validation_commands = @("No repair validation required; initial run passed.")
        } | ConvertTo-Json -Depth 6 | Set-Content -LiteralPath (Join-Path $ReportDir "validation_result.json")
    }

    Write-Summary -InitialSuccess $initialSuccess -ValidationSuccess $validationSuccess
    Write-Host ""
    Write-Host "Ingestion simulation report: $ReportDir"
    if (-not $validationSuccess) {
        exit 1
    }
    exit 0
} finally {
    if ($seedRestoreNeeded) {
        foreach ($file in $RequiredSeedFiles) {
            $backup = Join-Path $SeedBackupDir $file
            if (Test-Path $backup) {
                Copy-Item -LiteralPath $backup -Destination (Join-Path $SeedDir $file) -Force
            }
        }
    }
}
