param(
    [string]$RunId = "",
    [int]$Limit = 0
)

$ErrorActionPreference = "Stop"

$ProjectRoot = Resolve-Path (Join-Path $PSScriptRoot "..\..")
$Python = Join-Path $ProjectRoot ".venv\Scripts\python.exe"
if (-not (Test-Path -LiteralPath $Python)) {
    $Python = "python"
}

$Script = @'
import argparse
import sys
from pathlib import Path

parser = argparse.ArgumentParser()
parser.add_argument("--project-root", required=True)
parser.add_argument("--run-id", default="")
parser.add_argument("--limit", type=int, default=0)
args = parser.parse_args()

project_root = Path(args.project_root)
run_id = args.run_id
limit = args.limit
sys.path.insert(0, str(project_root / "experiments" / "agent"))
import hcc_memory

runs_root = project_root / "experiments" / "runs"
if run_id:
    run_dirs = [runs_root / run_id]
else:
    run_dirs = [path for path in runs_root.iterdir() if path.is_dir()]
    run_dirs = sorted(run_dirs, key=lambda path: path.stat().st_mtime, reverse=True)
    if limit > 0:
        run_dirs = run_dirs[:limit]

updated = 0
for run_dir in run_dirs:
    if not run_dir.exists():
        print(f"SKIP missing run: {run_dir}")
        continue
    try:
        summary = hcc_memory.update_memory_from_run(project_root, run_dir)
        updated += 1
        print(f"OK {run_dir.name} fault_class={summary.get('fault_class')} wisdom={summary.get('wisdom_records_considered')}")
    except Exception as exc:
        print(f"ERROR {run_dir.name}: {exc}")

print(f"Updated HCC memory from {updated} run(s).")
'@

$TempScript = Join-Path $env:TEMP "update_hcc_memory_$PID.py"
try {
    Set-Content -LiteralPath $TempScript -Value $Script -Encoding UTF8
    $ArgsList = @($TempScript, "--project-root", $ProjectRoot, "--limit", $Limit)
    if ($RunId) {
        $ArgsList += @("--run-id", $RunId)
    }
    & $Python @ArgsList
    exit $LASTEXITCODE
} finally {
    Remove-Item -LiteralPath $TempScript -ErrorAction SilentlyContinue
}
