param(
    [string]$ExperimentsRoot = "",
    [int]$KeepNewest = 20,
    [switch]$Apply
)

$ErrorActionPreference = "Stop"

if (-not $ExperimentsRoot) {
    $ExperimentsRoot = Resolve-Path -LiteralPath (Join-Path $PSScriptRoot "..")
}

$root = Resolve-Path -LiteralPath $ExperimentsRoot
$workspaceRoot = Join-Path $root "workspaces"

if (-not (Test-Path -LiteralPath $workspaceRoot)) {
    Write-Host "No workspaces folder found at $workspaceRoot"
    exit 0
}

$workspaces = Get-ChildItem -LiteralPath $workspaceRoot -Directory -Force |
    Sort-Object LastWriteTime -Descending

$toKeep = @($workspaces | Select-Object -First $KeepNewest)
$toDelete = @($workspaces | Select-Object -Skip $KeepNewest)

$allStats = Get-ChildItem -LiteralPath $workspaceRoot -Recurse -Force -File -ErrorAction SilentlyContinue |
    Measure-Object Length -Sum
$deleteStats = $toDelete | ForEach-Object {
    Get-ChildItem -LiteralPath $_.FullName -Recurse -Force -File -ErrorAction SilentlyContinue
} | Measure-Object Length -Sum

Write-Host "Experiments root : $root"
Write-Host "Workspaces total : $($workspaces.Count)"
Write-Host "Keeping newest   : $($toKeep.Count)"
Write-Host "Deleting older   : $($toDelete.Count)"
Write-Host ("Current size     : {0:N2} MB" -f ($allStats.Sum / 1MB))
Write-Host ("Reclaim estimate : {0:N2} MB" -f ($deleteStats.Sum / 1MB))

if (-not $Apply) {
    Write-Host ""
    Write-Host "Dry run only. Re-run with -Apply to delete the older workspaces."
    exit 0
}

foreach ($dir in $toDelete) {
    $resolved = Resolve-Path -LiteralPath $dir.FullName
    if (-not $resolved.Path.StartsWith($workspaceRoot, [System.StringComparison]::OrdinalIgnoreCase)) {
        throw "Refusing to delete path outside workspace root: $resolved"
    }
    Remove-Item -LiteralPath $resolved.Path -Recurse -Force
}

Write-Host "Cleanup completed."
