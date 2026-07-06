"""Run dbt self-healing experiments with LLM-generated unified diff patches.

The pipeline intentionally works in an isolated copy under
experiments/workspaces/<run_id>/ and writes reports to experiments/runs/<run_id>/.
It never applies generated patches to the source repository.
"""

from __future__ import annotations

import argparse
import csv
import difflib
import fnmatch
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

import hcc_memory


PROJECT_ROOT = Path(__file__).resolve().parents[2]


def load_env_file(path: Path) -> None:
    if not path.exists():
        return
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


load_env_file(PROJECT_ROOT / ".env.local")

LLM_PROVIDER = os.environ.get("LLM_PROVIDER", "ollama").strip().lower()
OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://localhost:11434/api/generate")
OLLAMA_MODEL = os.environ.get("OLLAMA_MODEL", "qwen2.5-coder:7b")
DEEPSEEK_BASE_URL = os.environ.get("DEEPSEEK_BASE_URL", "https://api.deepseek.com").rstrip("/")
DEEPSEEK_MODEL = os.environ.get("DEEPSEEK_MODEL", "deepseek-v4-flash")
DEEPSEEK_API_KEY = os.environ.get("DEEPSEEK_API_KEY", "")
LLM_TIMEOUT_SECONDS = int(os.environ.get("LLM_TIMEOUT_SECONDS", "240"))

FAILING_STATUSES = {"error", "fail", "warn", "skipped"}
STATUS_PRIORITY = {"error": 0, "fail": 1, "warn": 2, "skipped": 3}
LOG_KEYWORDS = (
    "Database Error",
    "Compilation Error",
    "Runtime Error",
    "Failure",
    "Exception",
    "ERROR",
    "FAIL",
    "depends on a node",
    "not found",
)
EXPECTED_HEADERS = {
    "raw_customers.csv": ["id", "first_name", "last_name"],
    "raw_orders.csv": ["id", "user_id", "order_date", "status"],
    "raw_payments.csv": ["id", "order_id", "payment_method", "amount"],
}
SCENARIO_DBT_COMMANDS = {
    "C01_sql_syntax_model": [["seed", "--full-refresh"], ["build"]],
    "C02_wrong_column_name": [["seed", "--full-refresh"], ["build"]],
    "C04_bad_source_declaration": [["compile"]],
    "C05_malformed_schema_yml": [["parse"]],
    "C06_test_missing_column": [["seed", "--full-refresh"], ["build"]],
    "C11_wrong_data_type": [["seed", "--full-refresh"], ["build"]],
    "C12_cast_failure": [["seed", "--full-refresh"], ["build"]],
    "C13_duplicate_staging_data": [["seed", "--full-refresh"], ["build"]],
    "C14_unstandardized_null_values": [["seed", "--full-refresh"], ["build"]],
    "C15_text_normalization_missing": [["seed", "--full-refresh"], ["build"]],
    "C16_join_fanout": [["seed", "--full-refresh"], ["build"]],
    "C17_inner_join_data_loss": [["seed", "--full-refresh"], ["build"]],
    "C18_wrong_model_grain": [["seed", "--full-refresh"], ["build"]],
    "C19_wrong_metric_logic": [["seed", "--full-refresh"], ["build"]],
    "C20_wrong_time_logic": [["seed", "--full-refresh"], ["build"]],
    "C21_bad_incremental_config": [["seed", "--full-refresh"], ["build"], ["build"]],
    "C22_wrong_materialization": [["seed", "--full-refresh"], ["build"]],
    "C23_bad_snapshot": [["seed", "--full-refresh"], ["build"], ["snapshot"]],
    "C24_source_freshness_fail": [["seed", "--full-refresh"], ["source", "freshness"]],
    "C25_bad_dbt_project_config": [["parse"]],
    "D01_null_customer_id": [["seed", "--full-refresh"], ["build"]],
    "D02_duplicate_customer_id": [["seed", "--full-refresh"], ["build"]],
    "D03_invalid_order_status": [["seed", "--full-refresh"], ["build"]],
    "D04_broken_relationship_order_customer": [["seed", "--full-refresh"], ["build"]],
    "S01_missing_column_order_date": [["seed", "--full-refresh"], ["run"]],
    "T01_wrong_ref_model": [["compile"]],
}
ALLOWED_PATH_PREFIXES = (
    "models/",
    "macros/",
    "snapshots/",
    "seeds/",
    "data/working_raw/",
    "data/quarantine/",
    "scripts/ingestion/",
    "scripts/validation/",
    "experiments/",
    "docs/",
    "tests/",
)
EXACT_ALLOWED_FILES = {"dbt_project.yml", "packages.yml"}
BLOCKED_PATH_PATTERNS = (
    ".env",
    "*.env",
    "*credentials*",
    "*secret*",
    "profiles.yml",
    "*/profiles.yml",
    ".git/*",
    "*/.git/*",
    "data/incoming_batches/*",
    "target/*",
    "target*/**",
    "logs/*",
)
TEST_WEAKENING_TERMS = ("tests:", "not_null", "relationships", "accepted_values", "severity:", "warn")
ANTI_REPEAT_PATTERNS = (
    (r"model-paths\s*:\s*\[\s*\]", "Do not change model-paths to [] or hide models to bypass parse/config errors."),
    (r"enabled\s*:\s*false", "Do not disable models, tests, sources, snapshots, or packages to bypass failures."),
    (r"severity\s*:\s*warn", "Do not downgrade failing tests to warn severity."),
)
SHELL_OR_DESTRUCTIVE_PATTERNS = (
    r"\bInvoke-Expression\b",
    r"\bStart-Process\b",
    r"\bpowershell(\.exe)?\b",
    r"\bcmd\s+/c\b",
    r"\bbash\s+-c\b",
    r"\bcurl\s+",
    r"\bwget\s+",
    r"\brm\s+-rf\b",
    r"\bRemove-Item\b",
    r"\bdel\s+/[fq]\b",
    r"\bshutil\.rmtree\b",
    r"\bos\.remove\b",
    r"\bdrop\s+(database|schema)\b",
    r"\btruncate\s+table\b",
)
FAKE_VALUE_PATTERNS = (
    r"\bfake\b",
    r"\bdummy\b",
    r"\bhard.?code",
    r"coalesce\s*\([^)]*(customer_id|order_id|id)[^)]*,\s*['\"]?(0|unknown|test|dummy)",
)


@dataclass
class CommandRecord:
    label: str
    command: str
    exit_code: int
    output_file: str


@dataclass
class PipelineState:
    source_root: Path
    workspace: Path
    report_dir: Path
    run_id: str
    mode: str
    scenario_id: str | None = None
    batch_id: str | None = None
    max_iterations: int = 3
    initial_dbt_args: list[str] = field(default_factory=list)
    command_history: list[CommandRecord] = field(default_factory=list)


def eprint(message: str) -> None:
    print(message, file=sys.stderr)


def save_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def write_text_lf(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(normalized)


def load_json(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {}


def short_text(value: Any, limit: int = 5000) -> str:
    if value is None:
        return ""
    text = str(value)
    return text if len(text) <= limit else text[:limit] + "\n... [truncated]"


def compact_command(command: str) -> str:
    parts = command.split()
    lowered = [part.lower() for part in parts]
    if "dbt" in lowered:
        index = lowered.index("dbt")
        return " ".join(parts[index:])
    if "uv.exe" in lowered or "uv" in lowered:
        for index, part in enumerate(lowered):
            if Path(part).name in {"uv.exe", "uv"}:
                tail = parts[index + 1 :]
                if len(tail) >= 2 and tail[0] == "run" and tail[1] == "dbt":
                    return "dbt " + " ".join(tail[2:])
                return "uv " + " ".join(tail)
    if "powershell.exe" in lowered or "powershell" in lowered:
        script = ""
        for index, part in enumerate(parts):
            if part.lower() == "-file" and index + 1 < len(parts):
                script = Path(parts[index + 1]).name
                tail = parts[index + 2 :]
                return "powershell " + " ".join([script, *tail]).strip()
        return "powershell"
    return Path(parts[0]).name + (" " + " ".join(parts[1:]) if len(parts) > 1 else "")


def normalize_rel(path: str) -> str:
    path = path.replace("\\", "/")
    if path.startswith("a/") or path.startswith("b/"):
        path = path[2:]
    return path.lstrip("/")


def create_run_id(prefix: str) -> str:
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    return f"{stamp}_{prefix}_{uuid4().hex[:8]}"


def copy_project_to_workspace(source_root: Path, workspace: Path) -> None:
    def ignore(dir_path: str, names: list[str]) -> set[str]:
        ignored = {
            ".git",
            ".venv",
            "venv",
            "target",
            "logs",
            "__pycache__",
            ".pytest_cache",
        }
        current = Path(dir_path)
        if current.name == "experiments":
            ignored.update({"workspaces", "runs", "results", "ingestion_runs"})
        return {
            name
            for name in names
            if name in ignored
            or name.startswith("target")
            or name.startswith("logs")
            or name.endswith(".duckdb")
        }

    workspace.parent.mkdir(parents=True, exist_ok=True)
    if workspace.exists():
        shutil.rmtree(workspace)
    shutil.copytree(source_root, workspace, ignore=ignore)


def python_executable(project_root: Path) -> str:
    local = project_root / ".venv" / "Scripts" / "python.exe"
    if local.exists():
        return str(local)
    return sys.executable


def dbt_invocation(project_root: Path) -> list[str]:
    local_python = project_root / ".venv" / "Scripts" / "python.exe"
    if local_python.exists():
        return [str(local_python), "-m", "dbt.cli.main"]
    if importlib.util.find_spec("dbt.cli.main"):
        return [sys.executable, "-m", "dbt.cli.main"]
    local = project_root / ".venv" / "Scripts" / "dbt.exe"
    if os.environ.get("DBT_USE_LOCAL_VENV") == "1" and local.exists():
        return [str(local)]
    dbt = shutil.which("dbt")
    if dbt:
        return [dbt]
    uv = shutil.which("uv")
    if uv:
        return [uv, "run", "dbt"]
    raise RuntimeError("Neither dbt nor uv was found on PATH.")


def run_process(state: PipelineState, label: str, args: list[str], output_name: str) -> int:
    output_path = state.report_dir / output_name
    output_path.parent.mkdir(parents=True, exist_ok=True)
    command_line = " ".join(args)
    eprint(f"[run:{state.run_id}] {label}: {command_line}")
    completed = subprocess.run(
        args,
        cwd=state.workspace,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        check=False,
    )
    output_path.write_text(completed.stdout or "", encoding="utf-8", errors="replace")
    state.command_history.append(CommandRecord(label, command_line, completed.returncode, output_name))
    write_command_history(state)
    return completed.returncode


def run_powershell(state: PipelineState, script: Path, args: list[str], output_name: str) -> int:
    ps = shutil.which("powershell") or shutil.which("pwsh")
    if not ps:
        raise RuntimeError("PowerShell was not found on PATH.")
    return run_process(state, f"powershell {script.name}", [ps, "-ExecutionPolicy", "Bypass", "-File", str(script), *args], output_name)


def run_dbt(state: PipelineState, label: str, dbt_args: list[str], output_name: str) -> int:
    return run_process(state, label, [*dbt_invocation(state.source_root), *dbt_args], output_name)


def write_command_history(state: PipelineState) -> None:
    lines: list[str] = []
    for record in state.command_history:
        lines.extend(
            [
                f"### {record.label}",
                record.command,
                f"exit_code={record.exit_code}",
                f"output_file={record.output_file}",
                "",
            ]
        )
    (state.report_dir / "dbt_command_history.txt").write_text("\n".join(lines), encoding="utf-8")


def copy_artifacts(state: PipelineState, prefix: str = "") -> None:
    mapping = {
        state.workspace / "target" / "run_results.json": f"{prefix}run_results.json",
        state.workspace / "target" / "manifest.json": f"{prefix}manifest.json",
        state.workspace / "logs" / "dbt.log": f"{prefix}dbt.log",
    }
    for source, name in mapping.items():
        if source.exists():
            shutil.copy2(source, state.report_dir / name)
    write_log_excerpt_file(state, prefix=prefix)
    write_manifest_excerpt_file(state, prefix=prefix)


def write_log_excerpt_file(state: PipelineState, prefix: str = "") -> None:
    log_path = state.report_dir / f"{prefix}dbt.log"
    run_results = load_json(state.report_dir / f"{prefix}run_results.json")
    manifest = load_json(state.report_dir / f"{prefix}manifest.json")
    failures = collect_failures(run_results, manifest)
    excerpt = log_excerpt(log_path, failures)
    name = "dbt_log_excerpt.log" if not prefix else f"{prefix}dbt_log_excerpt.log"
    (state.report_dir / name).write_text(excerpt, encoding="utf-8")


def write_manifest_excerpt_file(state: PipelineState, prefix: str = "") -> None:
    manifest = load_json(state.report_dir / f"{prefix}manifest.json")
    run_results = load_json(state.report_dir / f"{prefix}run_results.json")
    failures = collect_failures(run_results, manifest)
    node_ids = {failure.get("unique_id") for failure in failures if failure.get("unique_id")}
    nodes = manifest.get("nodes", {})
    excerpt = {
        "metadata": manifest.get("metadata", {}),
        "nodes": {node_id: nodes.get(node_id) for node_id in node_ids if node_id in nodes},
    }
    name = "manifest_excerpt.json" if not prefix else f"{prefix}manifest_excerpt.json"
    save_json(state.report_dir / name, excerpt)


def read_csv_rows(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    if not path.exists():
        return [], []
    with path.open("r", encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        return list(reader.fieldnames or []), list(reader)


def detect_bad_rows(data_dir: Path, relative_prefix: str) -> list[dict[str, Any]]:
    findings: list[dict[str, Any]] = []
    customers_header, customers = read_csv_rows(data_dir / "raw_customers.csv")
    for index, row in enumerate(customers, start=2):
        if not (row.get("id") or "").strip():
            findings.append({"file": f"{relative_prefix}/raw_customers.csv", "line_number": index, "issue": "blank_customer_id", "row": row})

    _, orders = read_csv_rows(data_dir / "raw_orders.csv")
    seen_order_ids: set[str] = set()
    for index, row in enumerate(orders, start=2):
        order_id = (row.get("id") or "").strip()
        if order_id in seen_order_ids:
            findings.append({"file": f"{relative_prefix}/raw_orders.csv", "line_number": index, "issue": "duplicate_order_id", "row": row})
        if order_id:
            seen_order_ids.add(order_id)

    for file_name, expected in EXPECTED_HEADERS.items():
        header, _ = read_csv_rows(data_dir / file_name)
        if header and header != expected:
            findings.append(
                {
                    "file": f"{relative_prefix}/{file_name}",
                    "issue": "schema_drift",
                    "expected_header": expected,
                    "actual_header": header,
                }
            )
    _ = customers_header
    return findings


def node_label(nodes: dict[str, Any], unique_id: str) -> str:
    node = nodes.get(unique_id, {})
    resource_type = node.get("resource_type") or "unknown"
    name = node.get("name") or unique_id
    return f"{resource_type}:{name}"


def attached_tests(unique_id: str, nodes: dict[str, Any], child_map: dict[str, list[str]]) -> list[dict[str, Any]]:
    tests: list[dict[str, Any]] = []
    for child_id in child_map.get(unique_id, []):
        child = nodes.get(child_id, {})
        if child.get("resource_type") == "test":
            tests.append(
                {
                    "unique_id": child_id,
                    "name": child.get("name"),
                    "test_metadata": child.get("test_metadata"),
                    "original_file_path": child.get("original_file_path"),
                }
            )
    return tests


def manifest_context(unique_id: str, manifest: dict[str, Any]) -> dict[str, Any]:
    nodes = manifest.get("nodes", {})
    node = nodes.get(unique_id, {})
    parent_map = manifest.get("parent_map", {})
    child_map = manifest.get("child_map", {})
    upstream_ids = parent_map.get(unique_id) or node.get("depends_on", {}).get("nodes", [])
    downstream_ids = child_map.get(unique_id, [])
    return {
        "name": node.get("name"),
        "alias": node.get("alias"),
        "resource_type": node.get("resource_type"),
        "package_name": node.get("package_name"),
        "database": node.get("database"),
        "schema": node.get("schema"),
        "original_file_path": node.get("original_file_path"),
        "compiled_path": node.get("compiled_path"),
        "depends_on": {"nodes": node.get("depends_on", {}).get("nodes", [])},
        "refs": node.get("refs", []),
        "sources": node.get("sources", []),
        "columns": node.get("columns", {}),
        "attached_tests": attached_tests(unique_id, nodes, child_map),
        "upstream_1hop": [{"unique_id": item, "label": node_label(nodes, item)} for item in upstream_ids],
        "downstream_1hop": [{"unique_id": item, "label": node_label(nodes, item)} for item in downstream_ids],
    }


def collect_failures(run_results: dict[str, Any], manifest: dict[str, Any]) -> list[dict[str, Any]]:
    failures: list[dict[str, Any]] = []
    for result in run_results.get("results", []):
        status = str(result.get("status") or "").lower()
        if status not in FAILING_STATUSES:
            continue
        unique_id = result.get("unique_id") or ""
        failures.append(
            {
                "unique_id": unique_id,
                "status": status,
                "message": result.get("message") or "",
                "execution_time": result.get("execution_time"),
                "thread_id": result.get("thread_id"),
                "compiled_code": short_text(result.get("compiled_code") or result.get("compiled_sql")),
                "relation_name": result.get("relation_name"),
                "adapter_response": result.get("adapter_response"),
                "manifest_metadata": manifest_context(unique_id, manifest),
            }
        )
    return sorted(failures, key=lambda item: STATUS_PRIORITY.get(item["status"], 99))


def collect_text_only_failures(text: str) -> list[dict[str, Any]]:
    failures: list[dict[str, Any]] = []
    model_pattern = re.compile(
        r"Model\s+'(?P<unique_id>[^']+)'\s+\((?P<path>[^)]+)\)\s+(?P<message>[^\r\n]+)",
        flags=re.IGNORECASE,
    )
    for match in model_pattern.finditer(text):
        original_path = normalize_rel(match.group("path"))
        name = match.group("unique_id").split(".")[-1]
        failures.append(
            {
                "unique_id": match.group("unique_id"),
                "status": "error",
                "message": match.group("message"),
                "execution_time": None,
                "thread_id": None,
                "compiled_code": "",
                "relation_name": None,
                "adapter_response": None,
                "manifest_metadata": {
                    "name": name,
                    "alias": None,
                    "resource_type": "model",
                    "package_name": None,
                    "database": None,
                    "schema": None,
                    "original_file_path": original_path,
                    "compiled_path": None,
                    "depends_on": {"nodes": []},
                    "refs": [],
                    "sources": [],
                    "columns": {},
                    "attached_tests": [],
                    "upstream_1hop": [],
                    "downstream_1hop": [],
                },
            }
        )
    if failures:
        return failures

    generic_error = re.search(r"(Compilation Error|Runtime Error|Database Error)(?P<body>[\s\S]{0,1200})", text, flags=re.IGNORECASE)
    if generic_error:
        failures.append(
            {
                "unique_id": "unknown",
                "status": "error",
                "message": short_text(generic_error.group(0), 1200),
                "execution_time": None,
                "thread_id": None,
                "compiled_code": "",
                "relation_name": None,
                "adapter_response": None,
                "manifest_metadata": {
                    "name": "unknown",
                    "resource_type": "unknown",
                    "original_file_path": None,
                    "compiled_path": None,
                    "depends_on": {"nodes": []},
                    "refs": [],
                    "sources": [],
                    "columns": {},
                    "attached_tests": [],
                    "upstream_1hop": [],
                    "downstream_1hop": [],
                },
            }
        )
    return failures


def collect_log_only_failures(log_path: Path) -> list[dict[str, Any]]:
    if not log_path.exists():
        return []
    return collect_text_only_failures(log_path.read_text(encoding="utf-8", errors="replace"))


def failed_command_text(state: PipelineState, limit: int = 12000) -> str:
    chunks: list[str] = []
    for record in state.command_history:
        if record.exit_code == 0:
            continue
        path = state.report_dir / record.output_file
        if path.exists():
            chunks.append(f"### {record.label}\n{path.read_text(encoding='utf-8', errors='replace')}")
    return short_text("\n\n".join(chunks), limit)


def failed_command_error_block(state: PipelineState, limit: int = 2500) -> str:
    text = failed_command_text(state, limit=12000)
    if not text:
        return ""
    patterns = (
        r"(Compilation Error[\s\S]{0,900})",
        r"(Runtime Error[\s\S]{0,900})",
        r"(Database Error[\s\S]{0,900})",
        r"(Failure in [\s\S]{0,900})",
        r"(ERROR[\s\S]{0,900})",
    )
    blocks: list[str] = []
    for pattern in patterns:
        match = re.search(pattern, text, flags=re.IGNORECASE)
        if match:
            blocks.append(match.group(1).strip())
    if blocks:
        return short_text("\n\n".join(blocks), limit)
    lines = [line for line in text.splitlines() if line.strip()]
    return short_text("\n".join(lines[-40:]), limit)


def log_excerpt(log_path: Path, failures: list[dict[str, Any]], radius: int = 30) -> str:
    if not log_path.exists():
        return ""
    lines = log_path.read_text(encoding="utf-8", errors="replace").splitlines()
    needles = set(LOG_KEYWORDS)
    for failure in failures:
        if failure.get("unique_id"):
            needles.add(str(failure["unique_id"]))
        metadata = failure.get("manifest_metadata") or {}
        if metadata.get("name"):
            needles.add(str(metadata["name"]))

    selected: list[str] = []
    seen: set[int] = set()
    for index, line in enumerate(lines):
        if any(needle and needle in line for needle in needles):
            start = max(0, index - radius)
            end = min(len(lines), index + radius + 1)
            for line_number in range(start, end):
                if line_number not in seen:
                    selected.append(lines[line_number])
                    seen.add(line_number)
            selected.append("")
    if not selected:
        selected = lines[-200:]
    return short_text("\n".join(selected), limit=9000)


def compact_log_error_block(log_path: Path, failures: list[dict[str, Any]], limit: int = 2500) -> str:
    excerpt = log_excerpt(log_path, failures, radius=8)
    if not excerpt:
        return ""
    patterns = (
        r"(Compilation Error[\s\S]{0,900})",
        r"(Runtime Error[\s\S]{0,900})",
        r"(Database Error[\s\S]{0,900})",
        r"(Failure in [\s\S]{0,900})",
    )
    for pattern in patterns:
        match = re.search(pattern, excerpt, flags=re.IGNORECASE)
        if match:
            return short_text(match.group(1).strip(), limit)
    meaningful = [
        line
        for line in excerpt.splitlines()
        if line.strip()
        and "Sending event" not in line
        and "Flushing usage events" not in line
        and "running dbt with arguments" not in line
    ]
    return short_text("\n".join(meaningful[-30:]), limit)


def available_model_names(project_root: Path) -> list[str]:
    models_dir = project_root / "models"
    if not models_dir.exists():
        return []
    return sorted(path.stem for path in models_dir.rglob("*.sql"))


def collect_file_content(project_root: Path, relative: str, limit: int = 12000) -> dict[str, str] | None:
    relative = normalize_rel(relative)
    path = project_root / relative
    if not path.exists() or not path.is_file():
        return None
    try:
        return {"path": relative, "content": short_text(path.read_text(encoding="utf-8", errors="replace"), limit)}
    except OSError:
        return None


def related_files(project_root: Path, failures: list[dict[str, Any]], manifest: dict[str, Any], include_ingestion: bool) -> list[dict[str, str]]:
    files: list[dict[str, str]] = []
    seen: set[str] = set()

    def add(relative: str | None, limit: int = 12000) -> None:
        if not relative:
            return
        relative_norm = normalize_rel(relative)
        if relative_norm in seen:
            return
        item = collect_file_content(project_root, relative_norm, limit=limit)
        if item:
            files.append(item)
            seen.add(relative_norm)

    for failure in failures:
        metadata = failure.get("manifest_metadata") or {}
        message = "\n".join(
            [
                str(failure.get("message") or ""),
                str(failure.get("extra_message_context") or ""),
                str(failure.get("repair_feedback_context") or ""),
            ]
        )
        add(metadata.get("original_file_path"))
        for test in metadata.get("attached_tests") or []:
            add(test.get("original_file_path"), limit=8000)
        for neighbor_key in ("upstream_1hop", "downstream_1hop"):
            for neighbor in metadata.get(neighbor_key) or []:
                neighbor_id = neighbor.get("unique_id")
                neighbor_node = (manifest.get("nodes") or {}).get(neighbor_id, {})
                add(neighbor_node.get("original_file_path"), limit=8000)

        original = metadata.get("original_file_path")
        if original:
            parent = (project_root / original).parent
            for name in ("schema.yml", "schema.yaml", "sources.yml", "sources.yaml"):
                candidate = parent / name
                if candidate.exists() and candidate.stat().st_size <= 20000:
                    add(str(candidate.relative_to(project_root)))

        for path in macro_context_files(project_root, message):
            add(path, limit=8000)
        for path in package_context_candidates(project_root, message):
            add(path, limit=8000)
        for path in yaml_or_source_candidates_from_text(project_root, message)[:4]:
            add(path, limit=8000)

    if include_ingestion:
        for relative in (
            "scripts/ingestion/ingest_batch.ps1",
            "scripts/ingestion/reset_working_raw.ps1",
            "scripts/ingestion/quarantine_bad_records.ps1",
        ):
            add(relative)
    return files


def is_parse_or_unknown_failure(failures: list[dict[str, Any]]) -> bool:
    for failure in failures:
        message = str(failure.get("message") or "")
        metadata = failure.get("manifest_metadata") or {}
        if not metadata.get("original_file_path") and re.search(r"Syntax error|while parsing|Compilation Error|Runtime Error", message, flags=re.IGNORECASE):
            return True
    return False


def config_candidate_files(project_root: Path) -> list[dict[str, str]]:
    candidates = [
        "dbt_project.yml",
        "packages.yml",
        "models/schema.yml",
        "models/staging/schema.yml",
        "models/sources.yml",
        "models/staging/sources.yml",
    ]
    files: list[dict[str, str]] = []
    for relative in candidates:
        item = collect_file_content(project_root, relative, limit=16000)
        if item:
            files.append(item)
    return files


def dedupe_file_items(items: list[dict[str, str]]) -> list[dict[str, str]]:
    seen: set[str] = set()
    deduped: list[dict[str, str]] = []
    for item in items:
        path = normalize_rel(item.get("path") or "")
        if not path or path in seen:
            continue
        normalized = {**item, "path": path}
        deduped.append(normalized)
        seen.add(path)
    return deduped


def manifest_node_rank(unique_id: str, manifest: dict[str, Any], memo: dict[str, int] | None = None) -> int:
    memo = memo if memo is not None else {}
    if unique_id in memo:
        return memo[unique_id]
    nodes = manifest.get("nodes") or {}
    sources = manifest.get("sources") or {}
    node = nodes.get(unique_id) or sources.get(unique_id) or {}
    deps = (node.get("depends_on") or {}).get("nodes") or []
    if not deps:
        memo[unique_id] = 0
        return 0
    memo[unique_id] = 1 + max(manifest_node_rank(dep, manifest, memo) for dep in deps)
    return memo[unique_id]


def manifest_upstream_nodes(unique_id: str, manifest: dict[str, Any], memo: dict[str, set[str]] | None = None) -> set[str]:
    memo = memo if memo is not None else {}
    if unique_id in memo:
        return set(memo[unique_id])
    nodes = manifest.get("nodes") or {}
    sources = manifest.get("sources") or {}
    node = nodes.get(unique_id) or sources.get(unique_id) or {}
    direct = set((node.get("depends_on") or {}).get("nodes") or [])
    upstream = set(direct)
    for dep in direct:
        upstream.update(manifest_upstream_nodes(dep, manifest, memo))
    memo[unique_id] = upstream
    return set(upstream)


def diagnosis_node_set(item: dict[str, Any]) -> set[str]:
    return {str(node) for node in item.get("dbt_nodes") or [] if node}


def add_existing_path_candidate(project_root: Path, candidates: list[str], path: str | None) -> None:
    if not path:
        return
    normalized = normalize_rel(path.strip().strip("'\"`.,;:()[]{}"))
    if not normalized or normalized in candidates:
        return
    if normalized.startswith(("target/", "logs/")) or normalized.startswith("target"):
        return
    if (project_root / normalized).exists():
        candidates.append(normalized)


def add_existing_glob_candidates(project_root: Path, candidates: list[str], patterns: list[str], limit: int = 8) -> None:
    for pattern in patterns:
        for path in sorted(project_root.glob(pattern)):
            if len(candidates) >= limit:
                return
            if path.is_file():
                add_existing_path_candidate(project_root, candidates, str(path.relative_to(project_root)))


def candidate_score_for_message(project_root: Path, path: str, message: str) -> int:
    lowered = message.lower()
    score = 0
    if "/staging/" in path or path.startswith("models/staging/"):
        score += 2
    if path.endswith((".yml", ".yaml")) and re.search(r"yaml|schema|source|freshness|config", lowered):
        score += 2
    item = collect_file_content(project_root, path, limit=6000)
    content = (item or {}).get("content", "").lower()
    for column in re.findall(r"source column\s+([A-Za-z_][A-Za-z0-9_]*)", lowered, flags=re.IGNORECASE):
        if column.lower() in content:
            score += 8
    for quoted in re.findall(r"'([A-Za-z_][A-Za-z0-9_]*)'", lowered):
        if quoted.lower() in content:
            score += 3
    if Path(path).stem.lower().replace("stg_", "") in lowered:
        score += 3
    for needle in dict.fromkeys(re.findall(r"[A-Za-z_][A-Za-z0-9_]{2,}", lowered)):
        if needle in {"runtime", "error", "model", "column", "source", "line", "when", "from", "with", "could", "convert", "string"}:
            continue
        if needle in content:
            score += 1
    return score


def expand_path_candidates_from_text(project_root: Path, text: str) -> list[str]:
    candidates: list[str] = []
    if not text:
        return candidates

    raw_matches: list[str] = []
    raw_matches.extend(re.findall(r"Error reading [^:\r\n]+:\s+([^\r\n]+?\.ya?ml)", text, flags=re.IGNORECASE))
    raw_matches.extend(re.findall(r"([A-Za-z0-9_./\\-]+\.ya?ml)", text, flags=re.IGNORECASE))
    raw_matches.extend(re.findall(r"([A-Za-z0-9_./\\-]+\.sql)", text, flags=re.IGNORECASE))

    for raw in raw_matches:
        path = normalize_rel(raw)
        add_existing_path_candidate(project_root, candidates, path)
        if not path.startswith(("models/", "snapshots/", "seeds/", "macros/", "tests/")):
            add_existing_path_candidate(project_root, candidates, f"models/{path}")
            add_existing_path_candidate(project_root, candidates, f"seeds/{path}")
            add_existing_path_candidate(project_root, candidates, f"snapshots/{path}")
    return candidates


def model_candidates_from_text(project_root: Path, text: str) -> list[str]:
    candidates: list[str] = []
    names: list[str] = []
    patterns = [
        r"(?:model|node)\s+['\"]?([A-Za-z_][A-Za-z0-9_]*)['\"]?",
        r"depends on a node named ['\"]([^'\"]+)['\"]",
        r"ref\(\s*['\"]([^'\"]+)['\"]\s*\)",
    ]
    for pattern in patterns:
        names.extend(re.findall(pattern, text, flags=re.IGNORECASE))
    for name in dict.fromkeys(names):
        safe_name = re.sub(r"[^A-Za-z0-9_]", "", str(name))
        if safe_name:
            add_existing_glob_candidates(project_root, candidates, [f"models/**/{safe_name}.sql"], limit=12)
    return candidates


def yaml_or_source_candidates_from_text(project_root: Path, text: str) -> list[str]:
    if not re.search(r"\b(source|schema|freshness|accepted_values|relationships|not_null|unique|version|contract)\b", text, flags=re.IGNORECASE):
        return []
    candidates: list[str] = []
    add_existing_glob_candidates(
        project_root,
        candidates,
        [
            "models/**/sources.yml",
            "models/**/sources.yaml",
            "models/**/schema.yml",
            "models/**/schema.yaml",
        ],
        limit=12,
    )
    return candidates


def macro_names_from_text(text: str) -> list[str]:
    names: list[str] = []
    patterns = [
        r"macro ['\"](?:dbt_macro__)?([A-Za-z_][A-Za-z0-9_]*)['\"]",
        r"No macro named ['\"]([A-Za-z_][A-Za-z0-9_]*)['\"]",
        r"macro named ['\"]([A-Za-z_][A-Za-z0-9_]*)['\"]",
        r"adapter\.dispatch\(\s*['\"]([A-Za-z_][A-Za-z0-9_]*)['\"]",
    ]
    for pattern in patterns:
        names.extend(re.findall(pattern, text, flags=re.IGNORECASE))
    return [name for name in dict.fromkeys(names) if name]


def macro_candidate_files(project_root: Path, text: str) -> list[str]:
    names = macro_names_from_text(text)
    if not names:
        return []
    candidates: list[str] = []
    search_roots = [project_root / "macros", project_root / "models"]
    for root in search_roots:
        if not root.exists():
            continue
        for path in sorted(root.rglob("*.sql")):
            if len(candidates) >= 8:
                return candidates
            try:
                content = path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            for name in names:
                if re.search(r"{%-?\s*macro\s+" + re.escape(name) + r"\b", content):
                    add_existing_path_candidate(project_root, candidates, str(path.relative_to(project_root)))
                    break
    return candidates


def macro_context_files(project_root: Path, text: str) -> list[str]:
    names = macro_names_from_text(text)
    if not names:
        return []
    candidates = macro_candidate_files(project_root, text)
    search_roots = [project_root / "dbt_packages"]
    for root in search_roots:
        if not root.exists():
            continue
        for path in sorted(root.rglob("*.sql")):
            if len(candidates) >= 12:
                return candidates
            try:
                content = path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            for name in names:
                macro_pattern = r"{%-?\s*macro\s+(?:[A-Za-z0-9_]+__)?"
                if re.search(macro_pattern + re.escape(name) + r"\b", content):
                    add_existing_path_candidate(project_root, candidates, str(path.relative_to(project_root)))
                    break
    return candidates


def package_context_candidates(project_root: Path, text: str) -> list[str]:
    if not re.search(r"\b(package|namespace|dispatch|undefined|not installed|dbt deps)\b", text, flags=re.IGNORECASE):
        return []
    candidates: list[str] = []
    for relative in ("packages.yml", "dbt_project.yml"):
        add_existing_path_candidate(project_root, candidates, relative)
    return candidates


def class_specific_candidates_from_text(project_root: Path, text: str) -> list[str]:
    candidates: list[str] = []
    lowered = text.lower()
    if re.search(r"\b(jinja|macro|dispatch|undefined|namespace)\b", lowered):
        add_existing_glob_candidates(project_root, candidates, ["macros/**/*.sql"], limit=8)
        for relative in ("packages.yml", "dbt_project.yml"):
            add_existing_path_candidate(project_root, candidates, relative)
    if re.search(r"\b(snapshot|unique_key|strategy|updated_at|check_cols)\b", lowered):
        add_existing_glob_candidates(project_root, candidates, ["snapshots/**/*.sql", "snapshots/**/*.yml", "snapshots/**/*.yaml"], limit=8)
        add_existing_path_candidate(project_root, candidates, "dbt_project.yml")
    if re.search(r"\b(incremental|merge|delete\+insert|insert_overwrite|is_incremental)\b", lowered):
        add_existing_path_candidate(project_root, candidates, "dbt_project.yml")
        for path in model_candidates_from_text(project_root, text):
            add_existing_path_candidate(project_root, candidates, path)
    if re.search(r"\b(got \d+ result|not_null|unique|relationships|accepted_values|duplicate|null|fanout|grain|relationship)\b", lowered):
        add_existing_glob_candidates(project_root, candidates, ["tests/**/*.sql"], limit=8)
        for path in yaml_or_source_candidates_from_text(project_root, text):
            add_existing_path_candidate(project_root, candidates, path)
    if re.search(r"\b(referenced column|candidate bindings|ambiguous reference|column .*not found|schema drift|contract)\b", lowered):
        for path in model_candidates_from_text(project_root, text):
            add_existing_path_candidate(project_root, candidates, path)
        for path in yaml_or_source_candidates_from_text(project_root, text):
            add_existing_path_candidate(project_root, candidates, path)
    return candidates


def malformed_yaml_candidates(project_root: Path, text: str) -> list[str]:
    if not re.search(r"while parsing|could not find expected|Error reading|yaml|yml", text, flags=re.IGNORECASE):
        return []
    candidates: list[str] = []
    for item in config_candidate_files(project_root):
        path = item["path"]
        content = item.get("content") or ""
        if re.search(r"(?m)^\s*(models|sources|seeds|snapshots|columns|tests)\s*$", content):
            add_existing_path_candidate(project_root, candidates, path)
    return candidates


def failure_file_candidates(project_root: Path, failure: dict[str, Any], manifest: dict[str, Any]) -> list[str]:
    metadata = failure.get("manifest_metadata") or {}
    candidates: list[str] = []

    def add(path: str | None) -> None:
        add_existing_path_candidate(project_root, candidates, path)

    add(metadata.get("original_file_path"))
    for test in metadata.get("attached_tests") or []:
        add(test.get("original_file_path"))
    if metadata.get("resource_type") != "snapshot":
        for node_id in (metadata.get("depends_on") or {}).get("nodes", []):
            node = (manifest.get("nodes") or {}).get(node_id) or {}
            add(node.get("original_file_path"))

    message = "\n".join(
        [
            str(failure.get("message") or ""),
            str(failure.get("extra_message_context") or ""),
            str(failure.get("repair_feedback_context") or ""),
        ]
    )
    for path in expand_path_candidates_from_text(project_root, message):
        add(path)
    for path in model_candidates_from_text(project_root, message):
        add(path)
    for path in malformed_yaml_candidates(project_root, message):
        add(path)
    for path in yaml_or_source_candidates_from_text(project_root, message):
        add(path)
    for path in macro_candidate_files(project_root, message):
        add(path)
    for path in package_context_candidates(project_root, message):
        add(path)
    for path in class_specific_candidates_from_text(project_root, message):
        add(path)

    if not candidates and re.search(r"Syntax error|while parsing|dbt_project|models: \[", message, flags=re.IGNORECASE):
        for item in config_candidate_files(project_root):
            content = item.get("content") or ""
            if "models: [" in content or item["path"] == "dbt_project.yml":
                add(item["path"])
    return sorted(candidates, key=lambda path: (-candidate_score_for_message(project_root, path, message), candidates.index(path)))


def file_candidate_details(project_root: Path, failure: dict[str, Any], candidates: list[str]) -> list[dict[str, Any]]:
    metadata = failure.get("manifest_metadata") or {}
    message = "\n".join(
        [
            str(failure.get("message") or ""),
            str(failure.get("extra_message_context") or ""),
            str(failure.get("repair_feedback_context") or ""),
        ]
    )
    original = normalize_rel(str(metadata.get("original_file_path") or ""))
    attached = {normalize_rel(str(test.get("original_file_path") or "")) for test in metadata.get("attached_tests") or []}
    macro_names = macro_names_from_text(message)
    deps = set()
    for node_id in (metadata.get("depends_on") or {}).get("nodes", []):
        deps.add(str(node_id).split(".")[-1])
    details: list[dict[str, Any]] = []
    for index, path in enumerate(candidates):
        normalized = normalize_rel(path)
        score = candidate_score_for_message(project_root, normalized, message)
        reasons: list[str] = []
        confidence = "low"
        if normalized == original:
            confidence = "high"
            reasons.append("failing manifest node original_file_path")
        if normalized in attached:
            confidence = "medium" if confidence == "low" else confidence
            reasons.append("attached dbt test/schema file")
        if normalized in message.replace("\\", "/"):
            confidence = "high"
            reasons.append("path appears in dbt error/log text")
        if Path(normalized).stem in deps:
            confidence = "medium" if confidence == "low" else confidence
            reasons.append("dependency node file from manifest")
        if normalized.endswith((".yml", ".yaml")) and re.search(r"\b(yaml|schema|source|freshness|contract|accepted_values|relationships|not_null|unique)\b", message, flags=re.IGNORECASE):
            confidence = "medium" if confidence == "low" else confidence
            reasons.append("YAML/source/schema candidate for config-style failure")
        if normalized.startswith("macros/"):
            macro_match = False
            try:
                content = (project_root / normalized).read_text(encoding="utf-8", errors="replace")
                macro_match = any(re.search(r"{%-?\s*macro\s+" + re.escape(name) + r"\b", content) for name in macro_names)
            except OSError:
                macro_match = False
            if macro_match:
                confidence = "medium" if confidence == "low" else confidence
                reasons.append("macro definition candidate matching error text")
            else:
                reasons.append("macro context candidate")
        if normalized.startswith("dbt_packages/"):
            confidence = "low"
            reasons.append("package macro context; usually read-only")
        if normalized in {"dbt_project.yml", "packages.yml"} and re.search(r"\b(project|package|namespace|dispatch|source|models:|dbt deps)\b", message, flags=re.IGNORECASE):
            confidence = "medium" if confidence == "low" else confidence
            reasons.append("project/package config candidate")
        if score >= 8:
            confidence = "high"
            reasons.append(f"high textual relevance score={score}")
        elif score >= 3 and confidence == "low":
            confidence = "medium"
            reasons.append(f"medium textual relevance score={score}")
        if not reasons:
            reasons.append("low-confidence contextual candidate")
        details.append(
            {
                "path": normalized,
                "confidence": confidence,
                "score": score,
                "rank": index + 1,
                "reasons": sorted(dict.fromkeys(reasons)),
            }
        )
    return details


def repair_unit_file_sets(details: list[dict[str, Any]], max_change: int = 4, max_consider: int = 12) -> tuple[list[str], list[str]]:
    considered = [str(item.get("path")) for item in details if item.get("path")][:max_consider]
    editable = [
        str(item.get("path"))
        for item in details
        if item.get("path") and item.get("confidence") in {"high", "medium"} and not str(item.get("path")).startswith("dbt_packages/")
    ][:max_change]
    return editable, considered


def build_dependency_impact(diagnosis_items: list[dict[str, Any]], manifest: dict[str, Any]) -> dict[str, Any]:
    upstream_memo: dict[str, set[str]] = {}
    nodes_by_error = {item["error_id"]: diagnosis_node_set(item) for item in diagnosis_items}
    impact_items: list[dict[str, Any]] = []

    for item in diagnosis_items:
        error_id = item["error_id"]
        current_nodes = nodes_by_error[error_id]
        failed_upstream_error_ids: list[str] = []
        failed_upstream_nodes: list[str] = []
        failed_downstream_error_ids: list[str] = []
        failed_downstream_nodes: list[str] = []

        for other in diagnosis_items:
            other_error_id = other["error_id"]
            if other_error_id == error_id:
                continue
            other_nodes = nodes_by_error[other_error_id]
            if not current_nodes or not other_nodes:
                continue

            other_is_upstream = any(other_node in manifest_upstream_nodes(current_node, manifest, upstream_memo) for current_node in current_nodes for other_node in other_nodes)
            current_is_upstream = any(current_node in manifest_upstream_nodes(other_node, manifest, upstream_memo) for current_node in current_nodes for other_node in other_nodes)
            if other_is_upstream:
                failed_upstream_error_ids.append(other_error_id)
                failed_upstream_nodes.extend(sorted(other_nodes))
            if current_is_upstream:
                failed_downstream_error_ids.append(other_error_id)
                failed_downstream_nodes.extend(sorted(other_nodes))

        has_failed_upstream = bool(failed_upstream_error_ids)
        has_failed_downstream = bool(failed_downstream_error_ids)
        blocking = bool(item.get("blocking"))
        is_potential_downstream_symptom = has_failed_upstream and not blocking
        is_potential_root_cause = has_failed_downstream and not has_failed_upstream
        if blocking:
            reason = "Blocking parse/config failures are kept active even when no DAG node is available."
        elif is_potential_downstream_symptom:
            reason = "This failed node has at least one currently failing upstream node."
        elif is_potential_root_cause:
            reason = "This failed node has downstream failed nodes and no failed upstream node."
        else:
            reason = "No failed upstream/downstream relationship was detected among visible failures."

        impact_items.append(
            {
                "error_id": error_id,
                "unique_id": item.get("unique_id"),
                "dbt_nodes": sorted(current_nodes),
                "failed_upstream_error_ids": sorted(dict.fromkeys(failed_upstream_error_ids)),
                "failed_upstream_nodes": sorted(dict.fromkeys(failed_upstream_nodes)),
                "failed_downstream_error_ids": sorted(dict.fromkeys(failed_downstream_error_ids)),
                "failed_downstream_nodes": sorted(dict.fromkeys(failed_downstream_nodes)),
                "has_failed_upstream": has_failed_upstream,
                "has_failed_downstream": has_failed_downstream,
                "is_potential_root_cause": is_potential_root_cause,
                "is_potential_downstream_symptom": is_potential_downstream_symptom,
                "reason": reason,
            }
        )

    return {"items": impact_items}


def build_suppressed_symptoms(diagnosis_items: list[dict[str, Any]], dependency_impact: dict[str, Any]) -> dict[str, Any]:
    by_error = {item["error_id"]: item for item in diagnosis_items}
    suppressed: list[dict[str, Any]] = []
    for impact in dependency_impact.get("items") or []:
        error_id = str(impact.get("error_id") or "")
        item = by_error.get(error_id, {})
        if item.get("blocking") or not impact.get("is_potential_downstream_symptom"):
            continue
        suppressed.append(
            {
                "error_id": error_id,
                "unique_id": item.get("unique_id"),
                "suppressed_by_error_ids": impact.get("failed_upstream_error_ids") or [],
                "suppressed_by_nodes": impact.get("failed_upstream_nodes") or [],
                "reason": "This error is downstream of a currently failing upstream node.",
                "reactivate_if": "After rerun, this error still appears while the upstream suppressor error no longer appears.",
            }
        )
    return {"suppressed_errors": suppressed}


def build_diagnosis_and_repair_plan(state: PipelineState, failures: list[dict[str, Any]], manifest: dict[str, Any], iteration: int) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any], dict[str, Any], dict[str, Any]]:
    diagnosis_items: list[dict[str, Any]] = []
    repair_units: list[dict[str, Any]] = []
    rank_memo: dict[str, int] = {}

    for index, failure in enumerate(failures):
        metadata = failure.get("manifest_metadata") or {}
        unique_id = str(failure.get("unique_id") or metadata.get("unique_id") or f"unknown_{index + 1}")
        message = str(failure.get("message") or "")
        resource_type = metadata.get("resource_type") or "unknown"
        file_candidates = failure_file_candidates(state.workspace, failure, manifest)
        candidate_details = file_candidate_details(state.workspace, failure, file_candidates)
        files_to_change, files_to_consider = repair_unit_file_sets(candidate_details)
        blocking = resource_type == "unknown" or bool(re.search(r"Syntax error|while parsing|Compilation Error|Runtime Error", message, flags=re.IGNORECASE))
        if resource_type == "test" and (metadata.get("depends_on") or {}).get("nodes"):
            dbt_nodes = list((metadata.get("depends_on") or {}).get("nodes") or [])
        elif unique_id.startswith(("model.", "seed.", "snapshot.")):
            dbt_nodes = [unique_id]
        else:
            dbt_nodes = list((metadata.get("depends_on") or {}).get("nodes") or [])
        dag_rank = -100 if blocking and not dbt_nodes else min((manifest_node_rank(node, manifest, rank_memo) for node in dbt_nodes), default=999)
        failure_type = "parse_or_config_error" if blocking and not dbt_nodes else f"{resource_type}_failure"
        error_id = f"ERR_{index + 1:03d}"
        diagnosis_items.append(
            {
                "error_id": error_id,
                "unique_id": unique_id,
                "failure_type": failure_type,
                "status": failure.get("status"),
                "dbt_nodes": dbt_nodes,
                "file_candidates": file_candidates,
                "file_candidate_details": candidate_details,
                "files_to_change": files_to_change,
                "files_to_consider": files_to_consider,
                "dag_rank": dag_rank,
                "blocking": blocking,
                "active": True,
                "suppressed_by_error_ids": [],
                "evidence": short_text(message, 1200),
                "root_cause_hypothesis": "",
            }
        )

    dependency_impact = build_dependency_impact(diagnosis_items, manifest)
    suppressed_symptoms = build_suppressed_symptoms(diagnosis_items, dependency_impact)
    impact_by_error = {item["error_id"]: item for item in dependency_impact.get("items") or []}
    suppressed_by_error = {item["error_id"]: item for item in suppressed_symptoms.get("suppressed_errors") or []}
    for item in diagnosis_items:
        impact = impact_by_error.get(item["error_id"], {})
        suppressed = suppressed_by_error.get(item["error_id"])
        item["has_failed_upstream"] = bool(impact.get("has_failed_upstream"))
        item["has_failed_downstream"] = bool(impact.get("has_failed_downstream"))
        item["is_potential_root_cause"] = bool(impact.get("is_potential_root_cause"))
        item["is_potential_downstream_symptom"] = bool(impact.get("is_potential_downstream_symptom"))
        if suppressed:
            item["active"] = False
            item["suppressed_by_error_ids"] = suppressed.get("suppressed_by_error_ids") or []

    suppressed_related_by_error: dict[str, list[str]] = {}
    for suppressed in suppressed_symptoms.get("suppressed_errors") or []:
        suppressed_id = suppressed.get("error_id")
        for suppressor_id in suppressed.get("suppressed_by_error_ids") or []:
            suppressed_related_by_error.setdefault(str(suppressor_id), []).append(str(suppressed_id))

    grouped: dict[tuple[int, tuple[str, ...], tuple[str, ...], str], dict[str, Any]] = {}
    for item in diagnosis_items:
        if not item.get("active", True):
            continue
        files = tuple(item.get("files_to_change") or item["file_candidates"][:4])
        consider_files = list(item.get("files_to_consider") or item.get("file_candidates") or [])
        nodes = tuple(item["dbt_nodes"][:4])
        kind = item["failure_type"]
        key = (int(item["dag_rank"]), nodes, files, kind)
        unit = grouped.setdefault(
            key,
            {
                "unit_id": f"RU_{len(grouped) + 1:03d}",
                "kind": kind,
                "error_ids": [],
                "suppressed_related_error_ids": [],
                "dbt_nodes": list(nodes),
                "files_to_change": list(files),
                "files_to_consider": consider_files,
                "file_candidate_details": item.get("file_candidate_details") or [],
                "dag_rank": item["dag_rank"],
                "blocking": item["blocking"],
                "potential_root_cause": item.get("is_potential_root_cause", False),
                "why_grouped": "Grouped by active dbt DAG node, candidate files, and failure type.",
                "validation_commands": [],
            },
        )
        unit["error_ids"].append(item["error_id"])
        unit["blocking"] = bool(unit["blocking"] or item["blocking"])
        unit["potential_root_cause"] = bool(unit.get("potential_root_cause") or item.get("is_potential_root_cause"))
        unit["files_to_consider"] = sorted(dict.fromkeys((unit.get("files_to_consider") or []) + consider_files))
        unit["file_candidate_details"] = list((unit.get("file_candidate_details") or []) + (item.get("file_candidate_details") or []))
        unit["suppressed_related_error_ids"] = sorted(
            dict.fromkeys((unit.get("suppressed_related_error_ids") or []) + suppressed_related_by_error.get(item["error_id"], []))
        )

    feedback = load_json(state.report_dir / "repair_feedback_for_next_iteration.json")
    bad_unit = feedback.get("bad_repair_unit") or {}
    bad_files = {normalize_rel(str(path)) for path in bad_unit.get("files_to_change") or [] if path}
    repair_units = sorted(grouped.values(), key=lambda unit: (0 if unit["blocking"] else 1, 0 if unit.get("potential_root_cause") else 1, int(unit["dag_rank"]), unit["unit_id"]))
    if bad_files and len(repair_units) > 1:
        for unit in repair_units:
            unit_files = {normalize_rel(str(path)) for path in unit.get("files_to_change") or [] if path}
            if unit_files == bad_files:
                unit["bad_candidate_from_previous_iteration"] = True
                unit["why_grouped"] = str(unit.get("why_grouped") or "") + " Demoted because the same repair unit failed safety/validation in the previous iteration."
        repair_units = sorted(
            repair_units,
            key=lambda unit: (
                1 if unit.get("bad_candidate_from_previous_iteration") else 0,
                0 if unit["blocking"] else 1,
                0 if unit.get("potential_root_cause") else 1,
                int(unit["dag_rank"]),
                unit["unit_id"],
            ),
        )
    for unit in repair_units:
        if unit.get("suppressed_related_error_ids"):
            unit["why_grouped"] = (
                "Selected as active upstream candidate. Downstream errors "
                + ", ".join(unit["suppressed_related_error_ids"])
                + " are suppressed for this iteration."
            )
        if unit["blocking"] or any(path in unit["files_to_change"] for path in ("dbt_project.yml", "packages.yml")):
            unit["validation_commands"] = ["dbt parse", "dbt compile"]
        elif unit["dbt_nodes"]:
            node_name = unit["dbt_nodes"][0].split(".")[-1]
            unit["validation_commands"] = [f"dbt build --select {node_name}+"]
        else:
            unit["validation_commands"] = ["dbt build"]

    diagnosis = {"iteration": iteration, "errors": diagnosis_items}
    repair_plan = {"iteration": iteration, "repair_units": repair_units, "execution_order": [unit["unit_id"] for unit in repair_units]}
    selected = repair_units[0] if repair_units else {}
    save_json(state.report_dir / "diagnosis.json", diagnosis)
    save_json(state.report_dir / f"iteration_{iteration}_diagnosis.json", diagnosis)
    save_json(state.report_dir / "dependency_impact.json", dependency_impact)
    save_json(state.report_dir / f"iteration_{iteration}_dependency_impact.json", dependency_impact)
    save_json(state.report_dir / "suppressed_symptoms.json", suppressed_symptoms)
    save_json(state.report_dir / f"iteration_{iteration}_suppressed_symptoms.json", suppressed_symptoms)
    save_json(state.report_dir / "repair_plan.json", repair_plan)
    save_json(state.report_dir / f"iteration_{iteration}_repair_plan.json", repair_plan)
    save_json(state.report_dir / "selected_repair_unit.json", selected)
    save_json(state.report_dir / f"iteration_{iteration}_selected_repair_unit.json", selected)
    return diagnosis, repair_plan, selected, dependency_impact, suppressed_symptoms


def failure_needles(failures: list[dict[str, Any]]) -> list[str]:
    needles: list[str] = []
    for failure in failures:
        message = failure.get("message") or ""
        needles.extend(re.findall(r"'([^']+)'", message))
        metadata = failure.get("manifest_metadata") or {}
        if metadata.get("name"):
            needles.append(str(metadata["name"]))
        for ref in metadata.get("refs") or []:
            if isinstance(ref, list):
                needles.extend(str(item) for item in ref)
            else:
                needles.append(str(ref))
    return [needle for needle in dict.fromkeys(needles) if needle]


def snippet_around_needles(text: str, needles: list[str], context_lines: int = 8, limit: int = 2500) -> str:
    lines = text.splitlines()
    if not lines:
        return ""
    indexes: list[int] = []
    for index, line in enumerate(lines):
        if any(needle and needle in line for needle in needles):
            indexes.append(index)
    if not indexes:
        return short_text("\n".join(lines[: min(len(lines), context_lines * 2 + 1)]), limit)
    selected: list[str] = []
    seen: set[int] = set()
    for index in indexes[:3]:
        start = max(0, index - context_lines)
        end = min(len(lines), index + context_lines + 1)
        for line_number in range(start, end):
            if line_number not in seen:
                selected.append(lines[line_number])
                seen.add(line_number)
        selected.append("")
    return short_text("\n".join(selected).strip(), limit)


def related_file_snippets(project_root: Path, failures: list[dict[str, Any]], manifest: dict[str, Any], include_ingestion: bool) -> list[dict[str, str]]:
    snippets: list[dict[str, str]] = []
    for item in related_files(project_root, failures[:1], manifest, include_ingestion):
        path = item["path"]
        content = item["content"]
        if path.endswith((".sql", ".yml", ".yaml")):
            relevant = snippet_around_needles(content, failure_needles(failures), context_lines=8)
        else:
            relevant = short_text(content, 1800)
        snippets.append({"path": path, "relevant_snippet": relevant})
        if len(snippets) >= (4 if include_ingestion else 2):
            break
    return snippets


def patch_source_files(project_root: Path, failures: list[dict[str, Any]], manifest: dict[str, Any], include_ingestion: bool) -> list[dict[str, str]]:
    files: list[dict[str, str]] = []
    for item in related_files(project_root, failures[:1], manifest, include_ingestion):
        if item["path"].endswith((".sql", ".yml", ".yaml", ".py", ".ps1")):
            files.append({"path": item["path"], "content": short_text(item["content"], 12000)})
        if len(files) >= (4 if include_ingestion else 3):
            break
    return files


def file_candidates_for_error_ids(diagnosis: dict[str, Any], error_ids: list[str]) -> list[str]:
    wanted = set(error_ids)
    paths: list[str] = []
    for item in diagnosis.get("errors") or []:
        if item.get("error_id") not in wanted:
            continue
        for path in item.get("file_candidates") or []:
            normalized = normalize_rel(str(path))
            if normalized and normalized not in paths:
                paths.append(normalized)
    return paths


def compact_failure(failure: dict[str, Any]) -> dict[str, Any]:
    metadata = failure.get("manifest_metadata") or {}
    return {
        "unique_id": failure.get("unique_id"),
        "status": failure.get("status"),
        "message": short_text(failure.get("message"), 1000),
        "execution_time": failure.get("execution_time"),
        "thread_id": failure.get("thread_id"),
        "relation_name": failure.get("relation_name"),
        "resource_type": metadata.get("resource_type"),
        "name": metadata.get("name"),
        "original_file_path": metadata.get("original_file_path"),
        "compiled_path": metadata.get("compiled_path"),
        "depends_on_nodes": (metadata.get("depends_on") or {}).get("nodes", []),
        "refs": metadata.get("refs", []),
        "sources": metadata.get("sources", []),
        "columns": metadata.get("columns", {}),
        "attached_tests": metadata.get("attached_tests", []),
    }


def compact_bad_row_summary(findings: list[dict[str, Any]], sample_limit: int = 5) -> list[dict[str, Any]]:
    grouped: dict[tuple[str, str], dict[str, Any]] = {}
    for finding in findings:
        key = (str(finding.get("file") or ""), str(finding.get("issue") or ""))
        bucket = grouped.setdefault(
            key,
            {"file": key[0], "issue": key[1], "count": 0, "sample_rows": [], "expected_header": finding.get("expected_header"), "actual_header": finding.get("actual_header")},
        )
        bucket["count"] += 1
        if "row" in finding and len(bucket["sample_rows"]) < sample_limit:
            row = finding.get("row") or {}
            bucket["sample_rows"].append({"line_number": finding.get("line_number"), "row": row})
    return list(grouped.values())


def compact_validation_history(records: list[CommandRecord]) -> list[dict[str, Any]]:
    return [
        {
            "label": record.label,
            "command": compact_command(record.command),
            "exit_code": record.exit_code,
            "output_file": record.output_file,
        }
        for record in records
    ]


def incoming_batch_metadata(project_root: Path, batch_id: str | None) -> dict[str, Any]:
    if not batch_id:
        return {}
    batch_path = project_root / "data" / "incoming_batches" / batch_id
    files: list[dict[str, Any]] = []
    for path in sorted(batch_path.glob("*.csv")):
        header, rows = read_csv_rows(path)
        files.append({"path": str(path.relative_to(project_root)).replace("\\", "/"), "columns": header, "row_count": len(rows)})
    return {"batch_path": str(batch_path), "files": files}


def repair_feedback_context_text(feedback: dict[str, Any]) -> str:
    if not feedback:
        return ""
    parts: list[str] = []
    patch_error = feedback.get("patch_error") or {}
    if patch_error:
        parts.append(str(patch_error.get("message") or ""))
        safety = patch_error.get("safety_result") or {}
        parts.extend(str(reason) for reason in safety.get("reasons") or [])
    validation = feedback.get("validation_result") or {}
    for command in validation.get("commands") or []:
        parts.append(str(command.get("output_file") or ""))
    for output in feedback.get("validation_command_outputs") or []:
        parts.append(str(output.get("content") or ""))
    parts.extend(str(item) for item in feedback.get("candidate_expansion_hints") or [])
    parts.extend(str(item) for item in feedback.get("forbidden_next_attempts") or [])
    return "\n".join(part for part in parts if part)


def build_failure_context(state: PipelineState, iteration: int = 1, prefix: str = "") -> dict[str, Any]:
    run_results = load_json(state.report_dir / f"{prefix}run_results.json")
    manifest = load_json(state.report_dir / f"{prefix}manifest.json")
    failures = collect_failures(run_results, manifest)
    if not failures:
        failures = collect_log_only_failures(state.report_dir / f"{prefix}dbt.log")
    if not failures:
        failures = collect_text_only_failures(failed_command_text(state))
    log_context = compact_log_error_block(state.report_dir / f"{prefix}dbt.log", failures)
    command_context = failed_command_error_block(state, limit=2500)
    relevant_log = short_text((log_context + "\n\n" + command_context).strip(), 3500)
    feedback_path = state.report_dir / "repair_feedback_for_next_iteration.json"
    previous_repair_feedback = load_json(feedback_path) if feedback_path.exists() else {}
    previous_feedback_text = repair_feedback_context_text(previous_repair_feedback)
    for failure in failures:
        failure["extra_message_context"] = relevant_log
        failure["repair_feedback_context"] = previous_feedback_text
    primary_failure = compact_failure(failures[0]) if failures else {}
    extra_failures = [compact_failure(failure) for failure in failures[1:4]]
    bad_rows = []
    bad_rows.extend(detect_bad_rows(state.workspace / "data" / "working_raw", "data/working_raw"))
    bad_rows.extend(detect_bad_rows(state.workspace / "seeds", "seeds"))
    diagnosis, repair_plan, selected_repair_unit, dependency_impact, suppressed_symptoms = build_diagnosis_and_repair_plan(state, failures, manifest, iteration)
    files_allowed_to_change = [normalize_rel(str(path)) for path in selected_repair_unit.get("files_to_change", []) if path]
    files_to_consider = [normalize_rel(str(path)) for path in selected_repair_unit.get("files_to_consider", []) if path]
    suppressed_related_error_ids = [str(error_id) for error_id in selected_repair_unit.get("suppressed_related_error_ids", [])]
    files_read_only = sorted(dict.fromkeys([
        path
        for path in files_to_consider
        if path not in files_allowed_to_change
    ] + [
        path
        for path in file_candidates_for_error_ids(diagnosis, suppressed_related_error_ids)
        if path not in files_allowed_to_change
    ]))
    source_files = patch_source_files(state.workspace, failures, manifest, include_ingestion=state.mode == "batch_ingestion_simulation")
    selected_files = [collect_file_content(state.workspace, path, limit=16000) for path in selected_repair_unit.get("files_to_change", [])]
    read_only_files = [collect_file_content(state.workspace, path, limit=12000) for path in files_read_only]
    source_files = dedupe_file_items([item for item in selected_files if item] + [item for item in read_only_files if item] + source_files)
    if is_parse_or_unknown_failure(failures):
        source_files = dedupe_file_items(config_candidate_files(state.workspace) + source_files)
    context = {
        "run_id": state.run_id,
        "mode": state.mode,
        "scenario_id": state.scenario_id,
        "batch_id": state.batch_id,
        "iteration": iteration,
        "dbt_invocation": (run_results.get("args") or {}).get("invocation_command"),
        "metadata": run_results.get("metadata", {}),
        "primary_failure": primary_failure,
        "extra_failures": extra_failures,
        "failing_nodes": [primary_failure, *extra_failures],
        "relevant_dbt_log_excerpt": relevant_log,
        "target_files": related_file_snippets(state.workspace, failures, manifest, include_ingestion=state.mode == "batch_ingestion_simulation"),
        "related_files": related_file_snippets(state.workspace, failures, manifest, include_ingestion=state.mode == "batch_ingestion_simulation"),
        "patch_source_files": source_files[:6],
        "diagnosis": diagnosis,
        "dependency_impact": dependency_impact,
        "suppressed_symptoms": suppressed_symptoms,
        "repair_plan": repair_plan,
        "selected_repair_unit": selected_repair_unit,
        "files_allowed_to_change": files_allowed_to_change,
        "files_to_consider": files_to_consider,
        "files_read_only": files_read_only,
        "available_dbt_models": available_model_names(state.workspace)[:50],
        "incoming_batch": incoming_batch_metadata(state.workspace, state.batch_id),
        "suspected_invalid_rows": compact_bad_row_summary(bad_rows),
        "validation_command_history": compact_validation_history(state.command_history),
    }
    retrieved_knowledge = hcc_memory.retrieve_repair_knowledge(state.source_root, context)
    if retrieved_knowledge:
        context["retrieved_repair_knowledge"] = retrieved_knowledge
    if previous_repair_feedback:
        context["previous_repair_feedback"] = previous_repair_feedback
        context["repair_unit_escalation"] = {
            "bad_repair_unit": previous_repair_feedback.get("bad_repair_unit"),
            "candidate_expansion_hints": previous_repair_feedback.get("candidate_expansion_hints") or [],
            "forbidden_next_attempts": previous_repair_feedback.get("forbidden_next_attempts") or [],
        }
    save_json(state.report_dir / "failure_context.json", context)
    save_json(state.report_dir / f"iteration_{iteration}_failure_context.json", context)
    return context


def build_project_status_summary(state: PipelineState, context: dict[str, Any]) -> dict[str, Any]:
    summary = {
        "run_id": state.run_id,
        "mode": state.mode,
        "scenario_id": state.scenario_id,
        "batch_id": state.batch_id,
        "dbt_invocation": context.get("dbt_invocation"),
        "primary_failure": context.get("primary_failure"),
        "extra_failures": context.get("extra_failures"),
        "available_dbt_models": context.get("available_dbt_models"),
        "incoming_batch": context.get("incoming_batch"),
        "suspected_invalid_rows": context.get("suspected_invalid_rows"),
        "selected_repair_unit": context.get("selected_repair_unit"),
        "suppressed_symptoms": context.get("suppressed_symptoms"),
        "retrieved_repair_knowledge": context.get("retrieved_repair_knowledge") or [],
        "files_allowed_to_change": context.get("files_allowed_to_change"),
        "files_to_consider": context.get("files_to_consider"),
        "files_read_only": context.get("files_read_only"),
        "retrieved_repair_knowledge": context.get("retrieved_repair_knowledge") or [],
        "initial_command_history": compact_validation_history(state.command_history),
        "project_files_in_context": {
            "target_files": [item.get("path") for item in context.get("target_files") or []],
            "related_files": [item.get("path") for item in context.get("related_files") or []],
            "patch_source_files": [item.get("path") for item in context.get("patch_source_files") or []],
        },
    }
    save_json(state.report_dir / "project_status_summary.json", summary)
    lines = [
        "# Project Status Summary",
        "",
        f"- Run id: `{state.run_id}`",
        f"- Mode: `{state.mode}`",
        f"- Scenario id: `{state.scenario_id or ''}`",
        f"- Batch id: `{state.batch_id or ''}`",
        f"- dbt invocation: `{context.get('dbt_invocation') or ''}`",
        f"- Primary failure: `{(context.get('primary_failure') or {}).get('name') or ''}`",
        f"- Primary status: `{(context.get('primary_failure') or {}).get('status') or ''}`",
        f"- Patch source files: `{', '.join(summary['project_files_in_context']['patch_source_files'])}`",
    ]
    (state.report_dir / "project_status_summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return summary


def ensure_project_status_summary(state: PipelineState, context: dict[str, Any]) -> dict[str, Any]:
    path = state.report_dir / "project_status_summary.json"
    if path.exists():
        return load_json(path)
    return build_project_status_summary(state, context)


def infer_forbidden_next_attempts(response: dict[str, Any], safety: dict[str, Any] | None = None, validation: dict[str, Any] | None = None, error_message: str = "") -> list[str]:
    text_parts = [
        json.dumps(response, ensure_ascii=False),
        json.dumps(safety or {}, ensure_ascii=False),
        json.dumps(validation or {}, ensure_ascii=False),
        error_message,
    ]
    text = "\n".join(text_parts)
    forbidden: list[str] = []
    for pattern, message in ANTI_REPEAT_PATTERNS:
        if re.search(pattern, text, flags=re.IGNORECASE):
            forbidden.append(message)
    if re.search(r"^\s*[-]\s+.*\b(tests:|not_null|unique|relationships|accepted_values)\b", response.get("patch_unified_diff") or "", flags=re.IGNORECASE | re.MULTILINE):
        forbidden.append("Do not remove not_null, unique, accepted_values, relationships, or their parent tests blocks.")
    if "Patch removes or weakens dbt tests" in text:
        forbidden.append("Keep data-quality tests intact; fix the model/config logic that makes the test fail.")
    if "changes only test files" in text or re.search(r"\btests/.*[<>]=?\s*\d", text, flags=re.IGNORECASE | re.DOTALL):
        forbidden.append("Do not change singular test thresholds to force a pass; repair the upstream model/config logic.")
    if "missing_* alias" in text or re.search(r"\bas\s+missing_", text, flags=re.IGNORECASE):
        forbidden.append("Do not add missing_* alias columns upstream to satisfy a bad downstream config; repair the config.")
    return list(dict.fromkeys(forbidden))


def candidate_expansion_hints_from_feedback(state: PipelineState, context: dict[str, Any], feedback_text: str) -> list[str]:
    hints = expand_path_candidates_from_text(state.workspace, feedback_text)
    selected_files = {normalize_rel(str(path)) for path in (context.get("selected_repair_unit") or {}).get("files_to_change") or []}
    considered_files = {normalize_rel(str(path)) for path in context.get("files_to_consider") or []}
    for path in considered_files:
        if path not in selected_files:
            hints.append(path)
    return [path for path in hints if path not in selected_files]


def save_repair_feedback_for_next_iteration(state: PipelineState, context: dict[str, Any], response: dict[str, Any], validation: dict[str, Any], iteration: int) -> None:
    command_outputs: list[dict[str, str]] = []
    for command in validation.get("commands") or []:
        output_file = command.get("output_file")
        if not output_file:
            continue
        output_path = state.report_dir / str(output_file)
        if output_path.exists():
            command_outputs.append({"output_file": str(output_file), "content": short_text(output_path.read_text(encoding="utf-8", errors="replace"), 2500)})

    feedback_text = "\n".join(item.get("content") or "" for item in command_outputs)
    feedback = {
        "iteration": iteration,
        "project_status_summary": ensure_project_status_summary(state, context),
        "target_file_contents": target_file_contents(state, response, context),
        "previous_llm_response": response,
        "previous_patch_unified_diff": response.get("patch_unified_diff") or "",
        "bad_repair_unit": context.get("selected_repair_unit"),
        "candidate_expansion_hints": candidate_expansion_hints_from_feedback(state, context, feedback_text),
        "forbidden_next_attempts": infer_forbidden_next_attempts(response, validation=validation),
        "validation_result": validation,
        "validation_command_outputs": command_outputs,
    }
    save_json(state.report_dir / "repair_feedback_for_next_iteration.json", feedback)
    save_json(state.report_dir / f"iteration_{iteration}_repair_feedback.json", feedback)


def save_patch_error_feedback_for_next_iteration(state: PipelineState, context: dict[str, Any], response: dict[str, Any], error_stage: str, error_message: str, iteration: int, safety: dict[str, Any] | None = None) -> None:
    feedback_text = "\n".join([error_message, json.dumps(safety or {}, ensure_ascii=False)])
    feedback = {
        "iteration": iteration,
        "project_status_summary": ensure_project_status_summary(state, context),
        "target_file_contents": target_file_contents(state, response, context),
        "previous_llm_response": response,
        "previous_patch_unified_diff": response.get("patch_unified_diff") or "",
        "bad_repair_unit": context.get("selected_repair_unit"),
        "candidate_expansion_hints": candidate_expansion_hints_from_feedback(state, context, feedback_text),
        "forbidden_next_attempts": infer_forbidden_next_attempts(response, safety=safety, error_message=error_message),
        "patch_error": {
            "stage": error_stage,
            "message": error_message,
            "safety_result": safety or {},
        },
    }
    save_json(state.report_dir / "repair_feedback_for_next_iteration.json", feedback)
    save_json(state.report_dir / f"iteration_{iteration}_repair_feedback.json", feedback)


def build_llm_prompt(context: dict[str, Any]) -> str:
    return (
        "You are a dbt self-healing patch generator. You must return exactly one JSON object and no markdown.\n"
        "Use the provided failure_context only. Do not ask for full manifest, full run_results, full dbt.log, or the full project.\n"
        "You are repairing only the selected active repair unit in selected_repair_unit.\n"
        "Some downstream errors may be suppressed because they depend on a failing upstream node.\n"
        "Do not repair suppressed downstream errors directly in this iteration.\n"
        "When retrieved_repair_knowledge is present, treat it as reusable repair guidance learned from previous runs, not as ground truth for this case.\n"
        "Prefer strategies from positive knowledge and avoid shortcuts listed in negative knowledge when they apply to the current evidence.\n"
        "Only modify files listed in files_allowed_to_change. Treat files_read_only as context only.\n"
        "Use files_to_consider and file_candidate_details to understand nearby candidates and confidence, but do not edit a file unless it is also in files_allowed_to_change.\n"
        "If the selected upstream repair fixes the root cause, downstream symptoms may disappear after rerun.\n"
        "If a safe code/data patch is not possible from the context, set repair_target to no_safe_patch and leave patch_unified_diff empty.\n"
        "If repair_target is not no_safe_patch, patch_unified_diff must be a real unified diff that can be applied from the dbt project root.\n"
        "Do not remove tests, weaken data quality checks, hard-code fake values, edit secrets, or patch data/incoming_batches directly.\n"
        "Never bypass a failure by changing model-paths to [], setting enabled: false, changing severity to warn, or removing not_null/unique/accepted_values/relationships tests.\n"
        "For model/data/business failures, do not repair by loosening singular tests or changing thresholds; fix the upstream model logic that caused the test to fail.\n"
        "For snapshot failures, prefer repairing the snapshot config; do not add fake alias columns to upstream models just to satisfy a bad snapshot config.\n"
        "Prefer the smallest patch that fixes root cause while preserving dbt contracts.\n\n"
        "When patch_source_files are present, base every hunk on the exact file content there, including comments and blank lines.\n"
        "Do not invent shortened file context from snippets. Unified diff hunk line counts must match the exact source file.\n"
        "For data-quality failures caused by bad raw rows, prefer code or ingestion/quarantine logic that handles future bad rows instead of editing one historical bad row.\n\n"
        "Prefer structured edits when possible. Supported edit operations are replace_exact, delete_exact_line, insert_after_exact, insert_before_exact.\n"
        "Each edit must include file and operation. replace_exact uses find/replace. delete_exact_line uses match. insert operations use anchor/text.\n"
        "A valid patch must include diff headers such as `diff --git a/path b/path`, `--- a/path`, and `+++ b/path`.\n\n"
        "Return this schema exactly:\n"
        "{\n"
        '  "root_cause": "",\n'
        '  "failure_type": "",\n'
        '  "repair_target": "dbt_model | schema_yml | source_yml | macro | ingestion_script | quarantine_logic | validation_logic | config | no_safe_patch",\n'
        '  "files_to_change": [],\n'
        '  "edits": [],\n'
        '  "patch_unified_diff": "",\n'
        '  "assumptions": [],\n'
        '  "risks": [],\n'
        '  "validation_plan": []\n'
        "}\n\n"
        "failure_context.json:\n"
        f"{json.dumps(context, indent=2, ensure_ascii=False)}"
    )


def build_llm_feedback_prompt(context: dict[str, Any]) -> str:
    feedback = context.get("previous_repair_feedback") or {}
    payload = {
        "project_status_summary": feedback.get("project_status_summary"),
        "current_primary_failure": context.get("primary_failure"),
        "current_extra_failures": context.get("extra_failures"),
        "selected_repair_unit": context.get("selected_repair_unit"),
        "dependency_impact": context.get("dependency_impact"),
        "suppressed_symptoms": context.get("suppressed_symptoms"),
        "retrieved_repair_knowledge": context.get("retrieved_repair_knowledge") or [],
        "files_allowed_to_change": context.get("files_allowed_to_change"),
        "files_to_consider": context.get("files_to_consider"),
        "files_read_only": context.get("files_read_only"),
        "target_file_contents": feedback.get("target_file_contents"),
        "previous_llm_response": feedback.get("previous_llm_response"),
        "previous_patch_unified_diff": feedback.get("previous_patch_unified_diff"),
        "patch_error": feedback.get("patch_error"),
        "bad_repair_unit": feedback.get("bad_repair_unit"),
        "candidate_expansion_hints": feedback.get("candidate_expansion_hints"),
        "forbidden_next_attempts": feedback.get("forbidden_next_attempts"),
        "validation_result": feedback.get("validation_result"),
        "validation_command_outputs": feedback.get("validation_command_outputs"),
    }
    return (
        "You are continuing a dbt self-healing repair after the previous generated code failed.\n"
        "Return exactly one JSON object and no markdown. Do not ask for the full project or full artifacts.\n"
        "You are repairing only the selected active repair unit. Do not repair suppressed downstream errors directly.\n"
        "Use retrieved_repair_knowledge as reusable guidance when present, but verify it against the current failure evidence.\n"
        "Only modify files in files_allowed_to_change. Treat files_read_only as context only.\n"
        "Use files_to_consider and file_candidate_details to understand nearby candidates and confidence, but do not edit a file unless it is also in files_allowed_to_change.\n"
        "Use the project summary, exact target file contents, previous LLM JSON, previous diff, and error details below.\n"
        "Treat bad_repair_unit as a candidate to avoid unless the new evidence proves it is still correct.\n"
        "If candidate_expansion_hints identify a more specific root-cause file, prefer that file when it is in files_allowed_to_change.\n"
        "Do not repeat any strategy listed in forbidden_next_attempts.\n"
        "If a previous attempt changed tests or thresholds to make validation pass, treat that as a bypass and repair the upstream model/config instead.\n"
        "If a previous snapshot attempt added missing_* alias columns upstream, treat that as a bypass and repair the snapshot config instead.\n"
        "Generate a corrected unified diff unless the supplied evidence is genuinely insufficient for a safe code repair.\n"
        "Prefer structured edits when possible. Supported edit operations are replace_exact, delete_exact_line, insert_after_exact, insert_before_exact.\n"
        "Base every hunk on target_file_contents exact content. Do not remove tests or edit incoming batch data.\n\n"
        "Required JSON schema:\n"
        "{\n"
        '  "root_cause": "",\n'
        '  "failure_type": "",\n'
        '  "repair_target": "dbt_model | schema_yml | source_yml | macro | ingestion_script | quarantine_logic | validation_logic | config | no_safe_patch",\n'
        '  "files_to_change": [],\n'
        '  "edits": [],\n'
        '  "patch_unified_diff": "",\n'
        '  "assumptions": [],\n'
        '  "risks": [],\n'
        '  "validation_plan": []\n'
        "}\n\n"
        "Repair feedback payload:\n"
        f"{json.dumps(payload, indent=2, ensure_ascii=False)}"
    )


def llm_config() -> dict[str, Any]:
    if LLM_PROVIDER == "deepseek":
        return {
            "provider": LLM_PROVIDER,
            "model": DEEPSEEK_MODEL,
            "base_url": DEEPSEEK_BASE_URL,
            "endpoint": f"{DEEPSEEK_BASE_URL}/chat/completions",
        }
    return {
        "provider": "ollama",
        "model": OLLAMA_MODEL,
        "base_url": OLLAMA_URL,
        "endpoint": OLLAMA_URL,
    }


def call_ollama(prompt: str) -> str:
    payload = {
        "model": OLLAMA_MODEL,
        "prompt": prompt,
        "stream": False,
        "format": "json",
        "options": {"temperature": 0.05},
    }
    request = urllib.request.Request(
        OLLAMA_URL,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=LLM_TIMEOUT_SECONDS) as response:
        body = json.loads(response.read().decode("utf-8"))
    return body.get("response", "")


def call_deepseek(prompt: str) -> str:
    if not DEEPSEEK_API_KEY:
        raise RuntimeError("DEEPSEEK_API_KEY is required when LLM_PROVIDER=deepseek.")

    payload = {
        "model": DEEPSEEK_MODEL,
        "messages": [
            {
                "role": "system",
                "content": "You are a dbt self-healing patch generator. Return only valid JSON.",
            },
            {"role": "user", "content": prompt},
        ],
        "stream": False,
        "temperature": 0.05,
        "response_format": {"type": "json_object"},
    }
    request = urllib.request.Request(
        f"{DEEPSEEK_BASE_URL}/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {DEEPSEEK_API_KEY}",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=LLM_TIMEOUT_SECONDS) as response:
            body = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as error:
        detail = error.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"DeepSeek API request failed with HTTP {error.code}: {short_text(detail, 1000)}") from error

    choices = body.get("choices") or []
    if not choices:
        raise RuntimeError(f"DeepSeek API response did not include choices: {short_text(body, 1000)}")
    message = choices[0].get("message") or {}
    content = message.get("content") or ""
    if not content:
        raise RuntimeError(f"DeepSeek API response did not include message content: {short_text(body, 1000)}")
    return content


def call_llm(prompt: str) -> str:
    if LLM_PROVIDER == "deepseek":
        return call_deepseek(prompt)
    if LLM_PROVIDER == "ollama":
        return call_ollama(prompt)
    raise RuntimeError(f"Unsupported LLM_PROVIDER: {LLM_PROVIDER}. Use 'ollama' or 'deepseek'.")


def parse_model_json(text: str) -> dict[str, Any]:
    text = text.strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        start = text.find("{")
        end = text.rfind("}")
        if start >= 0 and end > start:
            return json.loads(text[start : end + 1])
        raise


def normalize_llm_response(response: dict[str, Any]) -> dict[str, Any]:
    normalized = {
        "root_cause": str(response.get("root_cause") or ""),
        "failure_type": str(response.get("failure_type") or ""),
        "repair_target": str(response.get("repair_target") or "no_safe_patch"),
        "files_to_change": response.get("files_to_change") if isinstance(response.get("files_to_change"), list) else [],
        "edits": response.get("edits") if isinstance(response.get("edits"), list) else [],
        "patch_unified_diff": str(response.get("patch_unified_diff") or ""),
        "assumptions": response.get("assumptions") if isinstance(response.get("assumptions"), list) else [],
        "risks": response.get("risks") if isinstance(response.get("risks"), list) else [],
        "validation_plan": response.get("validation_plan") if isinstance(response.get("validation_plan"), list) else [],
    }
    if normalized["patch_unified_diff"].strip().startswith("```"):
        normalized["patch_unified_diff"] = re.sub(r"^```(?:diff)?\s*|\s*```$", "", normalized["patch_unified_diff"].strip(), flags=re.IGNORECASE | re.DOTALL)
    normalized["patch_unified_diff"] = normalized["patch_unified_diff"].replace("\r\n", "\n").replace("\r", "\n")
    normalized["files_to_change"] = [normalize_rel(str(item)) for item in normalized["files_to_change"]]
    return normalized


def generate_patch(state: PipelineState, context: dict[str, Any], iteration: int) -> dict[str, Any]:
    ensure_project_status_summary(state, context)
    prompt = build_llm_feedback_prompt(context) if context.get("previous_repair_feedback") else build_llm_prompt(context)
    request_metadata = {**llm_config(), "prompt": prompt}
    save_json(state.report_dir / "llm_request.json", request_metadata)
    save_json(state.report_dir / f"iteration_{iteration}_llm_request.json", request_metadata)
    raw = call_llm(prompt)
    response = normalize_llm_response(parse_model_json(raw))
    for attempt in range(2, 5):
        if response.get("edits"):
            break
        patch = response.get("patch_unified_diff") or ""
        write_text_lf(state.report_dir / "generated_patch.diff", patch)
        write_text_lf(state.report_dir / f"iteration_{iteration}_generated_patch.diff", patch)
        safety = check_patch_safety(state, response, iteration, context)
        issues = llm_patch_contract_issues(response, context)
        if not safety.get("allowed"):
            issues.extend(str(reason) for reason in safety.get("reasons") or [])
        if not issues:
            break
        retry_prompt = build_llm_retry_prompt(state, context, response, issues)
        save_json(
            state.report_dir / f"iteration_{iteration}_llm_retry_{attempt}_request.json",
            {**llm_config(), "prompt": retry_prompt, "previous_response": response, "repair_issues": issues},
        )
        raw = call_llm(retry_prompt)
        response = normalize_llm_response(parse_model_json(raw))
    save_json(state.report_dir / "llm_response.json", response)
    save_json(state.report_dir / f"iteration_{iteration}_llm_response.json", response)
    patch = response.get("patch_unified_diff") or ""
    write_text_lf(state.report_dir / "generated_patch.diff", patch)
    write_text_lf(state.report_dir / f"iteration_{iteration}_generated_patch.diff", patch)
    return response


def llm_patch_contract_issues(response: dict[str, Any], context: dict[str, Any]) -> list[str]:
    issues: list[str] = []
    patch = response.get("patch_unified_diff") or ""
    if response.get("repair_target") == "no_safe_patch":
        return issues
    if not patch.strip():
        issues.append("patch_unified_diff is empty.")
    elif not re.search(r"^diff --git |^--- |\n\+\+\+ ", patch, flags=re.MULTILINE):
        issues.append("patch_unified_diff is missing unified diff file headers.")
    if any(token in patch for token in ("your_model.sql", "non_existent_model", "correct_model_name")):
        issues.append("patch_unified_diff contains placeholders.")
    return issues


def target_file_contents(state: PipelineState, response: dict[str, Any], context: dict[str, Any]) -> list[dict[str, str]]:
    files = [normalize_rel(str(item)) for item in context.get("files_allowed_to_change") or []]
    if not files:
        files = [normalize_rel(str(item)) for item in response.get("files_to_change") or []]
        diff_files, _, _ = parse_diff_files(response.get("patch_unified_diff") or "")
        for path in diff_files:
            if path not in files:
                files.append(path)
    if not files:
        files = [str(item.get("path")) for item in context.get("patch_source_files") or [] if item.get("path")]

    payload: list[dict[str, str]] = []
    for path in files[:5]:
        item = collect_file_content(state.workspace, path, limit=16000)
        if item:
            payload.append(item)
    return payload


def build_llm_retry_prompt(state: PipelineState, context: dict[str, Any], previous_response: dict[str, Any], issues: list[str]) -> str:
    project_summary = ensure_project_status_summary(state, context)
    target_files = target_file_contents(state, previous_response, context)
    previous_diff = previous_response.get("patch_unified_diff") or ""
    retry_payload = {
        "project_status_summary": project_summary,
        "repair_issues": issues,
        "selected_repair_unit": context.get("selected_repair_unit"),
        "dependency_impact": context.get("dependency_impact"),
        "suppressed_symptoms": context.get("suppressed_symptoms"),
        "files_allowed_to_change": context.get("files_allowed_to_change"),
        "files_to_consider": context.get("files_to_consider"),
        "files_read_only": context.get("files_read_only"),
        "target_file_contents": target_files,
        "previous_llm_response": previous_response,
        "previous_patch_unified_diff": previous_diff,
        "forbidden_next_attempts": (context.get("previous_repair_feedback") or {}).get("forbidden_next_attempts") or [],
    }
    return (
        "Your previous JSON response did not satisfy the patch contract for this dbt repair.\n"
        "Return exactly one JSON object and no markdown. Do not use placeholders.\n"
        "You are repairing only the selected active repair unit. Do not repair suppressed downstream errors directly.\n"
        "Use retrieved_repair_knowledge as reusable guidance when present, but do not follow it blindly if current evidence conflicts.\n"
        "Only modify files in files_allowed_to_change. Treat files_read_only as context only.\n"
        "Use files_to_consider and file_candidate_details to understand nearby candidates and confidence, but do not edit a file unless it is also in files_allowed_to_change.\n"
        "Generate a concrete unified diff unless the supplied evidence is genuinely insufficient for a safe code repair.\n"
        "Prefer structured edits when possible. Supported edit operations are replace_exact, delete_exact_line, insert_after_exact, insert_before_exact.\n"
        "The diff must apply cleanly from the dbt project root and must include `diff --git`, `---`, and `+++` headers.\n"
        "Base every hunk on target_file_contents exact content, preserving comments, blank lines, commas, and Jinja syntax unless the repair requires changing them.\n"
        "If the issue says the patch is corrupt or does not apply, repair only the unified diff formatting/context while preserving the intended fix.\n"
        "Do not remove tests, set model-paths to [], disable resources, downgrade severity to warn, or edit incoming batch data.\n\n"
        "Do not change singular test thresholds when model files are available as the likely root cause.\n\n"
        "Required JSON schema:\n"
        "{\n"
        '  "root_cause": "",\n'
        '  "failure_type": "",\n'
        '  "repair_target": "dbt_model | schema_yml | source_yml | macro | ingestion_script | quarantine_logic | validation_logic | config | no_safe_patch",\n'
        '  "files_to_change": [],\n'
        '  "edits": [],\n'
        '  "patch_unified_diff": "",\n'
        '  "assumptions": [],\n'
        '  "risks": [],\n'
        '  "validation_plan": []\n'
        "}\n\n"
        "Retry payload:\n"
        f"{json.dumps(retry_payload, indent=2, ensure_ascii=False)}"
    )


def parse_diff_files(patch_text: str) -> tuple[list[str], list[str], list[str]]:
    files: list[str] = []
    added: list[str] = []
    removed: list[str] = []
    for line in patch_text.splitlines():
        if line.startswith("diff --git "):
            parts = line.split()
            if len(parts) >= 4:
                path = normalize_rel(parts[3])
                if path != "/dev/null" and path not in files:
                    files.append(path)
        elif line.startswith("+++ ") or line.startswith("--- "):
            path = normalize_rel(line[4:].strip())
            if path != "/dev/null" and path not in files:
                files.append(path)
        elif line.startswith("+") and not line.startswith("+++"):
            added.append(line[1:])
        elif line.startswith("-") and not line.startswith("---"):
            removed.append(line[1:])
    return files, added, removed


def is_allowed_path(path: str) -> bool:
    path = normalize_rel(path)
    if not path or path.startswith("../") or Path(path).is_absolute():
        return False
    if any(fnmatch.fnmatch(path, pattern) for pattern in BLOCKED_PATH_PATTERNS):
        return False
    return path in EXACT_ALLOWED_FILES or any(path.startswith(prefix) for prefix in ALLOWED_PATH_PREFIXES)


def files_allowed_by_context(context: dict[str, Any] | None) -> set[str]:
    if not context:
        return set()
    return {normalize_rel(str(path)) for path in context.get("files_allowed_to_change") or [] if path}


def patch_touches_only_tests(files: list[str]) -> bool:
    return bool(files) and all(path.startswith("tests/") or "/tests/" in path for path in files)


def removed_test_checks_text(removed_text: str) -> bool:
    for line in removed_text.splitlines():
        lowered = line.lower()
        if any(term in lowered for term in TEST_WEAKENING_TERMS):
            return True
        if re.search(r"(^|\s|-\s*)-\s*unique\b|(^|\s)unique\s*:", lowered):
            return True
    return False


def check_patch_safety(state: PipelineState, response: dict[str, Any], iteration: int, context: dict[str, Any] | None = None) -> dict[str, Any]:
    patch_text = response.get("patch_unified_diff") or ""
    repair_target = response.get("repair_target") or "no_safe_patch"
    reasons: list[str] = []
    risk_level = "low"
    allowed_by_context = files_allowed_by_context(context)

    if repair_target == "no_safe_patch":
        reasons.append("LLM selected no_safe_patch.")
        return {"allowed": False, "reasons": reasons, "files_touched": [], "risk_level": "high"}

    if not patch_text.strip():
        reasons.append("repair_target requires a real patch_unified_diff, but patch is empty.")
    if not re.search(r"^diff --git |^--- |\n\+\+\+ ", patch_text, flags=re.MULTILINE):
        reasons.append("Patch is not in unified diff format.")

    files, added, removed = parse_diff_files(patch_text)
    if not files:
        reasons.append("Patch does not declare touched files.")
    for path in files:
        if not is_allowed_path(path):
            reasons.append(f"Patch touches blocked or non-allowed path: {path}")
        if allowed_by_context and path not in allowed_by_context:
            reasons.append(f"Patch touches file outside selected repair unit files_allowed_to_change: {path}")

    if len(files) > 5:
        reasons.append(f"Patch touches too many files for an automatic repair: {len(files)}")
        risk_level = "high"
    elif len(files) > 2:
        risk_level = "medium"

    added_text = "\n".join(added)
    removed_text = "\n".join(removed)
    full_text = patch_text
    for pattern in SHELL_OR_DESTRUCTIVE_PATTERNS:
        if re.search(pattern, full_text, flags=re.IGNORECASE):
            reasons.append(f"Patch contains shell/destructive operation matching: {pattern}")
    if removed_test_checks_text(removed_text):
        reasons.append("Patch removes or weakens dbt tests/data quality checks.")
    for pattern, message in ANTI_REPEAT_PATTERNS:
        if re.search(pattern, added_text, flags=re.IGNORECASE):
            reasons.append(message)
    if re.search(r"(?m)^\s*[+-]\s*severity\s*:\s*warn\b", patch_text, flags=re.IGNORECASE):
        reasons.append("Patch downgrades test severity to warn.")
    if re.search(r"\bas\s+missing_[A-Za-z0-9_]*", added_text, flags=re.IGNORECASE):
        reasons.append("Patch adds missing_* alias columns, which is likely masking a bad downstream config instead of fixing root cause.")
    if context and patch_touches_only_tests(files) and any(path.startswith("models/") for path in allowed_by_context):
        reasons.append("Patch changes only test files while model files are available in the repair unit; fix upstream model/business logic instead of weakening validation.")
    if re.search(r"^\s*select\b", removed_text, flags=re.IGNORECASE | re.MULTILINE) and not re.search(r"^\s*select\b", added_text, flags=re.IGNORECASE | re.MULTILINE):
        reasons.append("Patch appears to remove a select clause without replacing it.")
    for pattern in FAKE_VALUE_PATTERNS:
        if re.search(pattern, added_text, flags=re.IGNORECASE):
            reasons.append(f"Patch appears to hard-code fake values matching: {pattern}")
    if any(path.startswith("data/incoming_batches/") for path in files):
        reasons.append("Patch modifies incoming raw batch data instead of working_raw/quarantine logic.")

    patch_path = state.report_dir / f"iteration_{iteration}_generated_patch.diff"
    if patch_path.exists() and not reasons:
        check = subprocess.run(
            ["git", "apply", "--check", str(patch_path)],
            cwd=state.workspace,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            check=False,
        )
        if check.returncode != 0:
            reasons.append("git apply --check failed: " + short_text(check.stdout, 1000))
            risk_level = "high"

    result = {
        "allowed": not reasons,
        "reasons": reasons or ["Patch passed deterministic safety checks."],
        "files_touched": files,
        "risk_level": risk_level if not reasons else "high",
    }
    return result


def validate_patch_safety(state: PipelineState, response: dict[str, Any], iteration: int, context: dict[str, Any] | None = None) -> dict[str, Any]:
    result = check_patch_safety(state, response, iteration, context)
    save_json(state.report_dir / "patch_safety_result.json", result)
    save_json(state.report_dir / f"iteration_{iteration}_patch_safety_result.json", result)
    return result


def apply_structured_edits_to_workspace(state: PipelineState, response: dict[str, Any], iteration: int, context: dict[str, Any] | None = None) -> tuple[bool, str, dict[str, Any] | None]:
    edits = response.get("edits") or []
    if not edits:
        return False, "No structured edits supplied.", None

    reasons: list[str] = []
    changed: dict[str, tuple[str, str]] = {}
    allowed_ops = {"replace_exact", "delete_exact_line", "insert_after_exact", "insert_before_exact"}
    allowed_by_context = files_allowed_by_context(context)

    for index, edit in enumerate(edits, start=1):
        if not isinstance(edit, dict):
            reasons.append(f"Edit {index} is not an object.")
            continue
        relative = normalize_rel(str(edit.get("file") or ""))
        operation = str(edit.get("operation") or "")
        if operation not in allowed_ops:
            reasons.append(f"Edit {index} has unsupported operation: {operation}")
            continue
        if not is_allowed_path(relative):
            reasons.append(f"Edit {index} touches blocked or non-allowed path: {relative}")
            continue
        if allowed_by_context and relative not in allowed_by_context:
            reasons.append(f"Edit {index} touches file outside selected repair unit files_allowed_to_change: {relative}")
            continue
        path = state.workspace / relative
        if not path.exists() or not path.is_file():
            reasons.append(f"Edit {index} file does not exist: {relative}")
            continue
        original = changed.get(relative, (path.read_text(encoding="utf-8", errors="replace"), ""))[0]
        current = changed.get(relative, (original, original))[1]

        if operation == "replace_exact":
            find = str(edit.get("find") or "")
            replace = str(edit.get("replace") or "")
            if not find or find not in current:
                reasons.append(f"Edit {index} find text not found in {relative}.")
                continue
            current = current.replace(find, replace, 1)
        elif operation == "delete_exact_line":
            match = str(edit.get("match") or "")
            if not match:
                reasons.append(f"Edit {index} missing match text.")
                continue
            lines = current.splitlines(keepends=True)
            for line_index, line in enumerate(lines):
                if line.rstrip("\r\n") == match:
                    del lines[line_index]
                    current = "".join(lines)
                    break
            else:
                reasons.append(f"Edit {index} line not found in {relative}.")
                continue
        else:
            anchor = str(edit.get("anchor") or "")
            text = str(edit.get("text") or "")
            if not anchor or anchor not in current:
                reasons.append(f"Edit {index} anchor not found in {relative}.")
                continue
            insert = text if text.endswith("\n") else text + "\n"
            if operation == "insert_after_exact":
                current = current.replace(anchor, anchor + "\n" + insert.rstrip("\n"), 1)
            else:
                current = current.replace(anchor, insert + anchor, 1)
        changed[relative] = (original, current)

    result = {
        "edits": edits,
        "allowed": not reasons and bool(changed),
        "reasons": reasons or ["Structured edits applied."],
        "files_touched": sorted(changed),
    }
    save_json(state.report_dir / "structured_edits.json", result)
    save_json(state.report_dir / f"iteration_{iteration}_structured_edits.json", result)
    if reasons or not changed:
        return False, "; ".join(reasons or ["No files changed."]), result

    patch_chunks: list[str] = []
    for relative, (before, after) in changed.items():
        diff = difflib.unified_diff(
            before.splitlines(keepends=True),
            after.splitlines(keepends=True),
            fromfile=f"a/{relative}",
            tofile=f"b/{relative}",
        )
        patch_chunks.extend(diff)
    patch_text = "".join(patch_chunks)
    write_text_lf(state.report_dir / "generated_patch.diff", patch_text)
    write_text_lf(state.report_dir / f"iteration_{iteration}_generated_patch.diff", patch_text)
    safety_response = {**response, "patch_unified_diff": patch_text}
    safety = check_patch_safety(state, safety_response, iteration, context)
    if not safety.get("allowed"):
        result["allowed"] = False
        result["reasons"] = ["Structured edits rejected by safety validator.", *[str(reason) for reason in safety.get("reasons") or []]]
        save_json(state.report_dir / "structured_edits.json", result)
        save_json(state.report_dir / f"iteration_{iteration}_structured_edits.json", result)
        save_json(state.report_dir / "patch_safety_result.json", safety)
        save_json(state.report_dir / f"iteration_{iteration}_patch_safety_result.json", safety)
        return False, "Structured edits rejected by safety validator: " + "; ".join(str(reason) for reason in safety.get("reasons") or []), result
    for relative, (_, after) in changed.items():
        path = state.workspace / relative
        path.write_text(after, encoding="utf-8", newline="\n")
    write_text_lf(state.report_dir / "applied_patch.diff", patch_text)
    write_text_lf(state.report_dir / f"iteration_{iteration}_applied_patch.diff", patch_text)
    save_json(state.report_dir / "patch_safety_result.json", {"allowed": True, "reasons": ["Structured edits passed deterministic checks."], "files_touched": sorted(changed), "risk_level": "low"})
    save_json(state.report_dir / f"iteration_{iteration}_patch_safety_result.json", {"allowed": True, "reasons": ["Structured edits passed deterministic checks."], "files_touched": sorted(changed), "risk_level": "low"})
    return True, "Structured edits applied in isolated workspace.", result


def apply_patch_to_workspace(state: PipelineState, iteration: int, safety: dict[str, Any]) -> tuple[bool, str]:
    if not safety.get("allowed"):
        return False, "Patch safety validator rejected the patch."
    patch_path = state.report_dir / f"iteration_{iteration}_generated_patch.diff"
    applied_patch = state.report_dir / "applied_patch.diff"
    result = subprocess.run(
        ["git", "apply", str(patch_path)],
        cwd=state.workspace,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        check=False,
    )
    if result.returncode != 0:
        (state.report_dir / f"iteration_{iteration}_patch_apply_error.txt").write_text(result.stdout or "", encoding="utf-8")
        return False, result.stdout or "git apply failed"
    shutil.copy2(patch_path, applied_patch)
    shutil.copy2(patch_path, state.report_dir / f"iteration_{iteration}_applied_patch.diff")
    return True, "Patch applied in isolated workspace."


def failing_node_selectors(context: dict[str, Any]) -> list[str]:
    selectors: list[str] = []
    for failure in context.get("failing_nodes") or []:
        metadata = failure.get("manifest_metadata") or {}
        for value in (metadata.get("name"), failure.get("unique_id")):
            if value and value not in selectors:
                selectors.append(str(value))
    return selectors


def sync_working_raw_to_seeds(project_root: Path) -> None:
    working_raw = project_root / "data" / "working_raw"
    seed_dir = project_root / "seeds"
    for file_name in EXPECTED_HEADERS:
        source = working_raw / file_name
        if source.exists():
            shutil.copy2(source, seed_dir / file_name)


def duckdb_database_path(project_root: Path) -> Path:
    profiles = project_root / "profiles.yml"
    if profiles.exists():
        match = re.search(r"(?m)^\s*path\s*:\s*['\"]?([^'\"\r\n]+)['\"]?\s*$", profiles.read_text(encoding="utf-8", errors="replace"))
        if match:
            raw = match.group(1).strip()
            path = Path(raw)
            return path if path.is_absolute() else project_root / path
    return project_root / "jaffle_shop.duckdb"


def quote_duckdb_identifier(value: str) -> str:
    return '"' + value.replace('"', '""') + '"'


def profile_duckdb_relations(state: PipelineState, output_name: str) -> dict[str, Any]:
    database = duckdb_database_path(state.workspace)
    profile: dict[str, Any] = {
        "database": str(database),
        "available": False,
        "relations": {},
        "errors": [],
    }
    if not database.exists():
        profile["errors"].append(f"DuckDB database not found: {database}")
        save_json(state.report_dir / output_name, profile)
        return profile

    try:
        import duckdb  # type: ignore[import-not-found]
    except ImportError:
        profile["errors"].append("duckdb Python package is not available.")
        save_json(state.report_dir / output_name, profile)
        return profile

    try:
        connection = duckdb.connect(str(database), read_only=True)
    except Exception as exc:  # noqa: BLE001 - guard report should not fail the repair run.
        profile["errors"].append(f"Could not open DuckDB database read-only: {exc}")
        save_json(state.report_dir / output_name, profile)
        return profile

    try:
        rows = connection.execute(
            """
            select table_schema, table_name, table_type
            from information_schema.tables
            where table_schema not in ('information_schema', 'pg_catalog')
            order by table_schema, table_name
            """
        ).fetchall()
        relations: dict[str, Any] = {}
        for schema, name, relation_type in rows:
            relation_key = f"{schema}.{name}"
            quoted = f"{quote_duckdb_identifier(str(schema))}.{quote_duckdb_identifier(str(name))}"
            item: dict[str, Any] = {"type": relation_type, "columns": {}, "profile_error": ""}
            try:
                item["row_count"] = int(connection.execute(f"select count(*) from {quoted}").fetchone()[0])
                columns = connection.execute(
                    """
                    select column_name, data_type
                    from information_schema.columns
                    where table_schema = ? and table_name = ?
                    order by ordinal_position
                    """,
                    [schema, name],
                ).fetchall()
                for column_name, data_type in columns:
                    column_quoted = quote_duckdb_identifier(str(column_name))
                    null_count = connection.execute(f"select count(*) from {quoted} where {column_quoted} is null").fetchone()[0]
                    item["columns"][str(column_name)] = {"type": str(data_type), "null_count": int(null_count)}
            except Exception as exc:  # noqa: BLE001 - keep profiling best-effort per relation.
                item["profile_error"] = str(exc)
            relations[relation_key] = item
        profile["available"] = True
        profile["relations"] = relations
    except Exception as exc:  # noqa: BLE001
        profile["errors"].append(f"Could not profile DuckDB relations: {exc}")
    finally:
        connection.close()

    save_json(state.report_dir / output_name, profile)
    return profile


def profile_row_count(profile: dict[str, Any], relation: str) -> int | None:
    item = (profile.get("relations") or {}).get(relation) or {}
    value = item.get("row_count")
    return int(value) if isinstance(value, int) else None


def compare_data_profiles(before: dict[str, Any], after: dict[str, Any]) -> dict[str, Any]:
    before_relations = before.get("relations") or {}
    after_relations = after.get("relations") or {}
    relation_names = sorted(set(before_relations) | set(after_relations))
    relations: list[dict[str, Any]] = []
    warnings: list[str] = []

    for relation in relation_names:
        before_item = before_relations.get(relation)
        after_item = after_relations.get(relation)
        change: dict[str, Any] = {"relation": relation}
        if before_item is None:
            change["status"] = "added"
            change["after_row_count"] = profile_row_count(after, relation)
            relations.append(change)
            continue
        if after_item is None:
            change["status"] = "removed"
            change["before_row_count"] = profile_row_count(before, relation)
            warnings.append(f"Relation disappeared after repair: {relation}")
            relations.append(change)
            continue

        before_count = profile_row_count(before, relation)
        after_count = profile_row_count(after, relation)
        change.update({"status": "changed", "before_row_count": before_count, "after_row_count": after_count})
        if before_count is not None and after_count is not None:
            delta = after_count - before_count
            change["row_count_delta"] = delta
            change["row_count_delta_pct"] = None if before_count == 0 else round(delta / before_count, 6)
            if before_count > 0 and delta < 0 and abs(delta / before_count) >= 0.05:
                warnings.append(f"Row count dropped by at least 5% for {relation}: {before_count} -> {after_count}")

        before_columns = before_item.get("columns") or {}
        after_columns = after_item.get("columns") or {}
        removed_columns = sorted(set(before_columns) - set(after_columns))
        added_columns = sorted(set(after_columns) - set(before_columns))
        type_changes = [
            {"column": column, "before": before_columns[column].get("type"), "after": after_columns[column].get("type")}
            for column in sorted(set(before_columns) & set(after_columns))
            if before_columns[column].get("type") != after_columns[column].get("type")
        ]
        null_count_changes = []
        for column in sorted(set(before_columns) & set(after_columns)):
            before_nulls = before_columns[column].get("null_count")
            after_nulls = after_columns[column].get("null_count")
            if isinstance(before_nulls, int) and isinstance(after_nulls, int) and before_nulls != after_nulls:
                null_count_changes.append({"column": column, "before": before_nulls, "after": after_nulls, "delta": after_nulls - before_nulls})
        change.update(
            {
                "added_columns": added_columns,
                "removed_columns": removed_columns,
                "type_changes": type_changes,
                "null_count_changes": null_count_changes[:20],
            }
        )
        if removed_columns:
            warnings.append(f"Columns removed from {relation}: {', '.join(removed_columns)}")
        if type_changes:
            warnings.append(f"Column types changed in {relation}: " + ", ".join(item["column"] for item in type_changes))
        relations.append(change)

    return {
        "available": bool(before.get("available") and after.get("available")),
        "warnings": warnings,
        "relations": relations,
        "before_errors": before.get("errors") or [],
        "after_errors": after.get("errors") or [],
    }


def classify_repair_risk(response: dict[str, Any], safety: dict[str, Any], data_diff: dict[str, Any]) -> dict[str, Any]:
    patch = response.get("patch_unified_diff") or ""
    files = [normalize_rel(str(path)) for path in safety.get("files_touched") or response.get("files_to_change") or []]
    reasons: list[str] = []
    level = "low"

    high_patterns = {
        r"\bselect\s+distinct\b": "Patch uses SELECT DISTINCT, which can hide grain or duplicate problems.",
        r"\binner\s+join\b": "Patch changes or introduces an INNER JOIN, which can silently drop rows.",
        r"\bwhere\b": "Patch changes filtering logic; data loss is possible.",
        r"\bgroup\s+by\b": "Patch changes aggregation grain.",
        r"\bcoalesce\s*\(": "Patch fills nulls; semantic meaning of missing values may change.",
        r"\blimit\s+\d+\b": "Patch uses LIMIT, which is not a valid repair strategy.",
        r"\bdelete\s+from\b|\btruncate\s+table\b": "Patch contains destructive SQL.",
    }
    medium_patterns = {
        r"\btry_cast\s*\(": "Patch uses try_cast; invalid values may become null and need review.",
        r"\bcast\s*\(": "Patch changes type casting.",
        r"\bdate_trunc\s*\(": "Patch changes time bucketing logic.",
        r"\bunion\b": "Patch changes set composition.",
        r"\bunique_key\b": "Patch changes snapshot/incremental uniqueness semantics.",
    }

    for pattern, reason in high_patterns.items():
        if re.search(pattern, patch, flags=re.IGNORECASE):
            reasons.append(reason)
            level = "high"
    if level != "high":
        for pattern, reason in medium_patterns.items():
            if re.search(pattern, patch, flags=re.IGNORECASE):
                reasons.append(reason)
                level = "medium"

    if any(path.startswith(("models/", "snapshots/")) for path in files) and len(files) > 1 and level == "low":
        level = "medium"
        reasons.append("Patch touches multiple model/snapshot files.")
    if any(path.startswith("seeds/") for path in files):
        level = "high"
        reasons.append("Patch touches seed data.")
    for warning in data_diff.get("warnings") or []:
        level = "high"
        reasons.append(f"Data diff warning: {warning}")
    if not data_diff.get("available"):
        if level == "low":
            level = "medium"
        reasons.append("Data diff is unavailable or incomplete; human review is required before production apply.")
    if safety.get("allowed") is False:
        level = "high"
        reasons.append("Patch safety validator did not allow the patch.")

    return {
        "risk_level": level,
        "risk_reasons": sorted(dict.fromkeys(reasons)) or ["No high-risk patch patterns or data-diff warnings detected."],
        "auto_apply_allowed": level == "low",
        "requires_human_review": level != "low",
    }


def write_repair_guard_report(state: PipelineState, validation: dict[str, Any], response: dict[str, Any], safety: dict[str, Any]) -> dict[str, Any]:
    before = load_json(state.report_dir / "initial_data_profile.json")
    after = profile_duckdb_relations(state, "validation_data_profile.json")
    data_diff = compare_data_profiles(before, after)
    risk = classify_repair_risk(response, safety, data_diff)
    enforce = os.environ.get("REPAIR_GUARD_ENFORCE", "0").strip().lower() in {"1", "true", "yes", "on"}
    report = {
        "run_id": state.run_id,
        "mode": state.mode,
        "scenario_id": state.scenario_id,
        "validation_success": bool(validation.get("validation_success")),
        "guard_enforced": enforce,
        "auto_apply_allowed": bool(risk.get("auto_apply_allowed")),
        "requires_human_review": bool(risk.get("requires_human_review")),
        "risk_level": risk.get("risk_level"),
        "risk_reasons": risk.get("risk_reasons") or [],
        "files_touched": safety.get("files_touched") or response.get("files_to_change") or [],
        "repair_target": response.get("repair_target"),
        "root_cause": response.get("root_cause"),
        "data_diff": data_diff,
    }
    save_json(state.report_dir / "repair_guard_report.json", report)

    lines = [
        "# Repair Guard Report",
        "",
        f"- Run id: `{state.run_id}`",
        f"- Scenario id: `{state.scenario_id or ''}`",
        f"- Validation success: `{str(report['validation_success']).lower()}`",
        f"- Guard enforced: `{str(enforce).lower()}`",
        f"- Risk level: `{report['risk_level']}`",
        f"- Auto apply allowed: `{str(report['auto_apply_allowed']).lower()}`",
        f"- Requires human review: `{str(report['requires_human_review']).lower()}`",
        f"- Repair target: `{report['repair_target'] or ''}`",
        f"- Files touched: `{', '.join(str(path) for path in report['files_touched'])}`",
        "",
        "## Risk Reasons",
        "",
    ]
    lines.extend(f"- {reason}" for reason in report["risk_reasons"])
    lines.extend(["", "## Data Diff Warnings", ""])
    warnings = data_diff.get("warnings") or []
    lines.extend(f"- {warning}" for warning in warnings) if warnings else lines.append("- No data-diff warnings.")
    lines.extend(["", "## Review Decision", ""])
    if report["auto_apply_allowed"]:
        lines.append("Low-risk repair. It can be auto-applied if your environment allows automatic changes.")
    else:
        lines.append("Human review required before applying this repair outside the isolated workspace.")
    (state.report_dir / "repair_guard_report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return report


def validation_target(response: dict[str, Any], safety: dict[str, Any]) -> str:
    target = str(response.get("repair_target") or "")
    files = safety.get("files_touched") or response.get("files_to_change") or []
    if target in {"ingestion_script", "quarantine_logic", "validation_logic"} or any(str(path).startswith(("scripts/ingestion/", "data/working_raw/", "data/quarantine/")) for path in files):
        return "ingestion"
    if target in {"snapshot", "snapshot_config"} or any(str(path).startswith("snapshots/") for path in files):
        return "snapshot"
    if target == "config" or "dbt_project.yml" in files:
        return "config"
    return "dbt"


def run_validation(state: PipelineState, response: dict[str, Any], safety: dict[str, Any], context: dict[str, Any], iteration: int) -> dict[str, Any]:
    target = validation_target(response, safety)
    commands: list[tuple[str, list[str], str]] = []
    success = True
    fallback_used = False

    if target == "ingestion":
        if state.batch_id:
            run_powershell(state, state.workspace / "scripts" / "ingestion" / "reset_working_raw.ps1", [], f"iteration_{iteration}_validation_reset_working_raw.txt")
            run_powershell(state, state.workspace / "scripts" / "ingestion" / "ingest_batch.ps1", ["-BatchId", state.batch_id], f"iteration_{iteration}_validation_ingest_batch.txt")
            sync_working_raw_to_seeds(state.workspace)
        commands = [
            ("validation dbt seed --full-refresh", ["seed", "--full-refresh"], f"iteration_{iteration}_validation_seed_output.txt"),
            ("validation dbt build", ["build"], f"iteration_{iteration}_validation_build_output.txt"),
        ]
    elif target == "config":
        commands = [
            ("validation dbt debug", ["debug"], f"iteration_{iteration}_validation_debug_output.txt"),
            ("validation dbt parse", ["parse"], f"iteration_{iteration}_validation_parse_output.txt"),
            ("validation dbt compile", ["compile"], f"iteration_{iteration}_validation_compile_output.txt"),
        ]
    elif target == "snapshot":
        commands = [
            ("validation dbt parse", ["parse"], f"iteration_{iteration}_validation_parse_output.txt"),
            ("validation dbt compile", ["compile"], f"iteration_{iteration}_validation_compile_output.txt"),
            ("validation dbt snapshot", ["snapshot"], f"iteration_{iteration}_validation_snapshot_output.txt"),
        ]
    else:
        commands = [("validation dbt parse", ["parse"], f"iteration_{iteration}_validation_parse_output.txt")]
        selectors = failing_node_selectors(context)
        selector = selectors[0] if selectors else ""
        if selector:
            commands.extend(
                [
                    ("validation dbt compile --select failing_node", ["compile", "--select", selector], f"iteration_{iteration}_validation_compile_select_output.txt"),
                    ("validation dbt build --select failing_node+", ["build", "--select", f"{selector}+"], f"iteration_{iteration}_validation_build_select_output.txt"),
                ]
            )
        else:
            fallback_used = True
            commands.extend(
                [
                    ("validation dbt compile fallback", ["compile"], f"iteration_{iteration}_validation_compile_output.txt"),
                    ("validation dbt build fallback", ["build"], f"iteration_{iteration}_validation_build_output.txt"),
                ]
            )

    exit_codes: list[int] = []
    for label, args, output in commands:
        code = run_dbt(state, label, args, output)
        exit_codes.append(code)
        if code != 0:
            success = False
            if "--select" in args and not fallback_used:
                fallback_used = True
                fallback_commands = [
                    ("validation dbt compile fallback", ["compile"], f"iteration_{iteration}_validation_compile_fallback_output.txt"),
                    ("validation dbt build fallback", ["build"], f"iteration_{iteration}_validation_build_fallback_output.txt"),
                ]
                for fallback_label, fallback_args, fallback_output in fallback_commands:
                    fallback_code = run_dbt(state, fallback_label, fallback_args, fallback_output)
                    exit_codes.append(fallback_code)
                    if fallback_code != 0:
                        break
                success = all(code == 0 for code in exit_codes[-len(fallback_commands) :])
            break

    copy_artifacts(state, prefix="validation_")
    result = {
        "run_id": state.run_id,
        "iteration": iteration,
        "validation_target": target,
        "validation_success": success,
        "validation_exit_codes": exit_codes,
        "fallback_used": fallback_used,
        "commands": [record.__dict__ for record in state.command_history if f"iteration_{iteration}_validation" in record.output_file],
    }
    guard = write_repair_guard_report(state, result, response, safety)
    if (
        result["validation_success"]
        and guard.get("guard_enforced")
        and not guard.get("auto_apply_allowed")
    ):
        result["validation_success"] = False
        result["guard_blocked_auto_apply"] = True
        result["guard_risk_level"] = guard.get("risk_level")
        result["guard_risk_reasons"] = guard.get("risk_reasons") or []
    else:
        result["guard_blocked_auto_apply"] = False
        result["guard_risk_level"] = guard.get("risk_level")
        result["guard_risk_reasons"] = guard.get("risk_reasons") or []
    save_json(state.report_dir / "validation_result.json", result)
    save_json(state.report_dir / f"iteration_{iteration}_validation_result.json", result)
    return result


def restore_all_scenarios(state: PipelineState) -> None:
    scenarios_dir = state.workspace / "experiments" / "scenarios"
    for scenario_dir in sorted(path for path in scenarios_dir.iterdir() if path.is_dir()):
        restore = scenario_dir / "restore.ps1"
        if restore.exists():
            run_powershell(state, restore, [], f"restore_{scenario_dir.name}.txt")


def run_initial_scenario(state: PipelineState) -> bool:
    if not state.scenario_id:
        raise RuntimeError("scenario_id is required for scenario mode.")
    scenario_dir = state.workspace / "experiments" / "scenarios" / state.scenario_id
    if not scenario_dir.exists():
        raise RuntimeError(f"Unknown scenario_id: {state.scenario_id}")
    apply_code = run_powershell(state, scenario_dir / "apply.ps1", [], "scenario_apply_output.txt")
    if apply_code != 0:
        raise RuntimeError(f"Scenario apply.ps1 failed for {state.scenario_id}; see scenario_apply_output.txt")
    scenario_meta = load_json(scenario_dir / "scenario_meta.json")
    commands = scenario_meta.get("dbt_commands") if isinstance(scenario_meta, dict) else None
    if not isinstance(commands, list) or not all(isinstance(item, list) for item in commands):
        commands = SCENARIO_DBT_COMMANDS.get(state.scenario_id, [["build"]])
    exit_codes = [run_dbt(state, f"initial dbt {' '.join(args)}", args, f"initial_dbt_{index}_{args[0]}_output.txt") for index, args in enumerate(commands, start=1)]
    copy_artifacts(state)
    profile_duckdb_relations(state, "initial_data_profile.json")
    return all(code == 0 for code in exit_codes)


def run_initial_all_scenarios(state: PipelineState) -> bool:
    scenarios_dir = state.workspace / "experiments" / "scenarios"
    scenario_dirs = sorted(path for path in scenarios_dir.iterdir() if path.is_dir() and (path / "apply.ps1").exists())
    if not scenario_dirs:
        raise RuntimeError(f"No scenarios with apply.ps1 found under {scenarios_dir}")

    applied: list[str] = []
    for scenario_dir in scenario_dirs:
        apply_code = run_powershell(state, scenario_dir / "apply.ps1", [], f"scenario_apply_{scenario_dir.name}.txt")
        if apply_code != 0:
            raise RuntimeError(f"Scenario apply.ps1 failed for {scenario_dir.name}; see scenario_apply_{scenario_dir.name}.txt")
        applied.append(scenario_dir.name)
    save_json(state.report_dir / "applied_scenarios.json", {"scenario_count": len(applied), "scenarios": applied})

    commands = [["parse"], ["seed", "--full-refresh"], ["build"], ["source", "freshness"], ["snapshot"]]
    exit_codes = [run_dbt(state, f"initial dbt {' '.join(args)}", args, f"initial_dbt_{index}_{args[0]}_output.txt") for index, args in enumerate(commands, start=1)]
    copy_artifacts(state)
    profile_duckdb_relations(state, "initial_data_profile.json")
    return all(code == 0 for code in exit_codes)


def run_initial_batch(state: PipelineState) -> bool:
    if not state.batch_id:
        raise RuntimeError("batch_id is required for batch ingestion mode.")
    run_powershell(state, state.workspace / "scripts" / "ingestion" / "reset_working_raw.ps1", [], "initial_reset_working_raw.txt")
    run_powershell(state, state.workspace / "scripts" / "ingestion" / "ingest_batch.ps1", ["-BatchId", state.batch_id], "initial_ingest_batch.txt")
    sync_working_raw_to_seeds(state.workspace)
    commands = [
        ("initial dbt debug", ["debug"], "dbt_debug_output.txt"),
        ("initial dbt parse", ["parse"], "dbt_parse_output.txt"),
        ("initial dbt compile", ["compile"], "dbt_compile_output.txt"),
        ("initial dbt seed --full-refresh", ["seed", "--full-refresh"], "dbt_seed_output.txt"),
        ("initial dbt build", ["build"], "dbt_build_output.txt"),
    ]
    exit_codes = [run_dbt(state, label, args, output) for label, args, output in commands]
    copy_artifacts(state)
    profile_duckdb_relations(state, "initial_data_profile.json")
    return all(code == 0 for code in exit_codes)


def run_initial_auto_dbt(state: PipelineState) -> bool:
    dbt_args = state.initial_dbt_args or ["build"]
    safe_name = "_".join(re.sub(r"[^A-Za-z0-9_.-]+", "_", arg).strip("_") for arg in dbt_args if arg).strip("_") or "build"
    exit_code = run_dbt(state, f"initial dbt {' '.join(dbt_args)}", dbt_args, f"initial_dbt_auto_{safe_name}_output.txt")
    copy_artifacts(state)
    profile_duckdb_relations(state, "initial_data_profile.json")
    return exit_code == 0


def write_static_report_files(state: PipelineState) -> None:
    (state.report_dir / "mode.txt").write_text(state.mode + "\n", encoding="utf-8")
    if state.scenario_id:
        (state.report_dir / "scenario_id.txt").write_text(state.scenario_id + "\n", encoding="utf-8")
    if state.batch_id:
        (state.report_dir / "batch_id.txt").write_text(state.batch_id + "\n", encoding="utf-8")
    if state.initial_dbt_args:
        (state.report_dir / "initial_dbt_args.txt").write_text(" ".join(state.initial_dbt_args) + "\n", encoding="utf-8")
    deprecated = (
        "# Removed or Deprecated Components\n\n"
        "The LLM-generated patch runner does not import or call the old controlled repair path:\n\n"
        "- `experiments/agent/dbt_fix_agent.py`\n"
        "- `experiments/scripts/heal_scenario.ps1`\n"
        "- `experiments/scripts/run_diagnose_and_heal_scenario.ps1`\n"
        "- ingestion quarantine auto-repair as a bypass path in `scripts/ingestion/run_ingestion_simulation.ps1`\n\n"
        "These files may remain for historical comparison, but the supported execution path is `experiments/agent/llm_patch_pipeline.py` via the new wrapper scripts.\n"
    )
    (state.report_dir / "removed_or_deprecated_components.md").write_text(deprecated, encoding="utf-8")


def write_final_summary(state: PipelineState, initial_success: bool, final_success: bool, iterations: int, reason: str) -> None:
    lines = [
        "# LLM Patch Experiment Summary",
        "",
        f"- Run id: `{state.run_id}`",
        f"- Mode: `{state.mode}`",
        f"- Scenario id: `{state.scenario_id or ''}`",
        f"- Batch id: `{state.batch_id or ''}`",
        f"- Workspace: `{state.workspace}`",
        f"- Initial success: `{str(initial_success).lower()}`",
        f"- Final validation success: `{str(final_success).lower()}`",
        f"- Iterations executed: `{iterations}`",
        f"- Final reason: {reason}",
        "",
        "Key files:",
        "",
        "- `failure_context.json`",
        "- `diagnosis.json`",
        "- `dependency_impact.json`",
        "- `suppressed_symptoms.json`",
        "- `repair_plan.json`",
        "- `selected_repair_unit.json`",
        "- `llm_response.json`",
        "- `generated_patch.diff`",
        "- `patch_safety_result.json`",
        "- `applied_patch.diff`",
        "- `validation_result.json`",
    ]
    (state.report_dir / "final_summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


RUN_SUMMARY_FIELDS = [
    "created_at",
    "run_id",
    "mode",
    "scenario_id",
    "batch_id",
    "success",
    "initial_success",
    "iterations",
    "final_reason",
    "validation_success",
    "validation_target",
    "validation_exit_codes",
    "fallback_used",
    "failing_node",
    "failing_status",
    "failing_message",
    "failure_count",
    "repair_target",
    "root_cause",
    "files_to_change",
    "files_touched",
    "risk_level",
    "auto_apply_allowed",
    "requires_human_review",
    "workspace_deleted",
    "report_dir",
]


def compact_summary_value(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return str(value).lower()
    if isinstance(value, (list, tuple, set)):
        return ";".join(str(item) for item in value)
    if isinstance(value, dict):
        return json.dumps(value, ensure_ascii=False, sort_keys=True)
    return str(value)


def first_failure(failure_context: dict[str, Any]) -> dict[str, Any]:
    failures = failure_context.get("failing_nodes") or failure_context.get("failures") or []
    if isinstance(failures, list) and failures:
        first = failures[0]
        return first if isinstance(first, dict) else {}
    return {}


def write_run_rollup(state: PipelineState, initial_success: bool, final_success: bool, iterations: int, reason: str, workspace_deleted: bool) -> None:
    experiments_root = state.report_dir.parent.parent
    results_dir = experiments_root / "results"
    failure_context = load_json(state.report_dir / "failure_context.json")
    validation = load_json(state.report_dir / "validation_result.json")
    llm_response = load_json(state.report_dir / "llm_response.json")
    safety = load_json(state.report_dir / "patch_safety_result.json")
    guard = load_json(state.report_dir / "repair_guard_report.json")
    failure = first_failure(failure_context)

    files_touched = safety.get("files_touched") or guard.get("files_touched") or llm_response.get("files_to_change") or []
    row = {
        "created_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "run_id": state.run_id,
        "mode": state.mode,
        "scenario_id": state.scenario_id or "",
        "batch_id": state.batch_id or "",
        "success": final_success,
        "initial_success": initial_success,
        "iterations": iterations,
        "final_reason": reason,
        "validation_success": validation.get("validation_success"),
        "validation_target": validation.get("validation_target"),
        "validation_exit_codes": validation.get("validation_exit_codes") or [],
        "fallback_used": validation.get("fallback_used"),
        "failing_node": failure.get("unique_id") or failure.get("failure_node") or "",
        "failing_status": failure.get("status") or "",
        "failing_message": short_text(failure.get("message") or "", limit=500),
        "failure_count": len(failure_context.get("failing_nodes") or failure_context.get("failures") or []),
        "repair_target": llm_response.get("repair_target") or guard.get("repair_target") or "",
        "root_cause": short_text(llm_response.get("root_cause") or guard.get("root_cause") or "", limit=500),
        "files_to_change": llm_response.get("files_to_change") or [],
        "files_touched": files_touched,
        "risk_level": guard.get("risk_level") or safety.get("risk_level") or "",
        "auto_apply_allowed": guard.get("auto_apply_allowed"),
        "requires_human_review": guard.get("requires_human_review"),
        "workspace_deleted": workspace_deleted,
        "report_dir": str(state.report_dir),
    }

    results_dir.mkdir(parents=True, exist_ok=True)
    jsonl_path = results_dir / "run_summary.jsonl"
    with jsonl_path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")

    csv_path = results_dir / "run_summary.csv"
    exists = csv_path.exists()
    with csv_path.open("a", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=RUN_SUMMARY_FIELDS)
        if not exists:
            writer.writeheader()
        writer.writerow({field: compact_summary_value(row.get(field)) for field in RUN_SUMMARY_FIELDS})

    save_json(state.report_dir / "run_summary.json", row)


def cleanup_workspace(state: PipelineState, keep_workspace: bool) -> bool:
    if keep_workspace or not state.workspace.exists():
        return False
    workspace_root = state.report_dir.parent.parent / "workspaces"
    resolved_workspace = state.workspace.resolve()
    resolved_root = workspace_root.resolve()
    if resolved_root not in resolved_workspace.parents:
        raise RuntimeError(f"Refusing to delete workspace outside expected root: {resolved_workspace}")
    shutil.rmtree(resolved_workspace)
    return True


def finalize_run(state: PipelineState, source_root: Path, initial_success: bool, final_success: bool, iterations: int, reason: str, keep_workspace: bool) -> bool:
    write_final_summary(state, initial_success=initial_success, final_success=final_success, iterations=iterations, reason=reason)
    hcc_memory.update_memory_from_run(source_root, state.report_dir)
    workspace_deleted = cleanup_workspace(state, keep_workspace=keep_workspace)
    write_run_rollup(state, initial_success=initial_success, final_success=final_success, iterations=iterations, reason=reason, workspace_deleted=workspace_deleted)
    return workspace_deleted


def run_pipeline(
    source_root: Path,
    experiments_root: Path,
    mode: str,
    scenario_id: str | None,
    batch_id: str | None,
    max_iterations: int,
    keep_workspace: bool = False,
    initial_dbt_args: list[str] | None = None,
) -> dict[str, Any]:
    prefix = scenario_id or batch_id or mode
    run_id = create_run_id(prefix)
    report_dir = experiments_root / "runs" / run_id
    workspace = experiments_root / "workspaces" / run_id
    state = PipelineState(source_root, workspace, report_dir, run_id, mode, scenario_id, batch_id, max_iterations, initial_dbt_args or [])
    report_dir.mkdir(parents=True, exist_ok=True)
    write_static_report_files(state)
    copy_project_to_workspace(source_root, workspace)
    external_scenarios = experiments_root / "scenarios"
    if external_scenarios.exists():
        scenario_target = workspace / "experiments" / "scenarios"
        scenario_target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(external_scenarios, scenario_target, dirs_exist_ok=True)

    if mode == "scenario_fault_injection":
        initial_success = run_initial_scenario(state)
    elif mode == "scenario_fault_injection_all":
        initial_success = run_initial_all_scenarios(state)
    elif mode == "auto_dbt_repair":
        initial_success = run_initial_auto_dbt(state)
    else:
        initial_success = run_initial_batch(state)
    if initial_success:
        no_failure_context = {
            "run_id": run_id,
            "mode": mode,
            "scenario_id": scenario_id,
            "batch_id": batch_id,
            "failing_nodes": [],
            "validation_command_history": compact_validation_history(state.command_history),
            "note": "Initial run passed; no LLM patch needed.",
        }
        save_json(report_dir / "failure_context.json", no_failure_context)
        save_json(report_dir / "llm_request.json", {"note": "Initial run passed; no LLM request sent."})
        save_json(report_dir / "llm_response.json", {"repair_target": "no_safe_patch", "root_cause": "No failure detected.", "patch_unified_diff": ""})
        write_text_lf(report_dir / "generated_patch.diff", "")
        save_json(report_dir / "patch_safety_result.json", {"allowed": False, "reasons": ["Initial run passed; no patch generated."], "files_touched": [], "risk_level": "low"})
        write_text_lf(report_dir / "applied_patch.diff", "")
        save_json(report_dir / "validation_result.json", {"run_id": run_id, "validation_success": True, "commands": [], "note": "Initial run passed; no patch requested."})
        workspace_deleted = finalize_run(
            state,
            source_root,
            initial_success=True,
            final_success=True,
            iterations=0,
            reason="Initial run passed; no LLM patch needed.",
            keep_workspace=keep_workspace,
        )
        return {"run_id": run_id, "report_dir": str(report_dir), "workspace": str(workspace), "workspace_deleted": workspace_deleted, "success": True}

    final_success = False
    final_reason = "Validation did not pass."
    iteration = 0
    for iteration in range(1, max_iterations + 1):
        context = build_failure_context(state, iteration=iteration)
        try:
            response = generate_patch(state, context, iteration=iteration)
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, RuntimeError) as exc:
            final_reason = f"LLM patch generation failed: {exc}"
            save_json(report_dir / "llm_response.json", {"repair_target": "no_safe_patch", "error": final_reason})
            break
        structured_applied, structured_message, structured_result = apply_structured_edits_to_workspace(state, response, iteration, context)
        if structured_applied:
            safety = {
                "allowed": True,
                "reasons": ["Structured edits applied."],
                "files_touched": structured_result.get("files_touched", []) if structured_result else response.get("files_to_change", []),
                "risk_level": "low",
            }
            validation = run_validation(state, response, safety, context, iteration=iteration)
            if validation.get("validation_success"):
                final_success = True
                final_reason = "Structured edits applied and validation passed."
                break
            save_repair_feedback_for_next_iteration(state, context, response, validation, iteration)
            final_reason = "Validation failed after structured edits; rebuilt artifacts and will retry if iterations remain."
            build_failure_context(state, iteration=iteration, prefix="validation_")
            continue
        safety = validate_patch_safety(state, response, iteration=iteration, context=context)
        applied, apply_message = apply_patch_to_workspace(state, iteration=iteration, safety=safety)
        if not applied:
            final_reason = apply_message
            error_stage = "patch_apply" if safety.get("allowed") else "patch_safety"
            save_patch_error_feedback_for_next_iteration(state, context, response, error_stage, apply_message, iteration, safety)
            if iteration < max_iterations:
                continue
            break
        validation = run_validation(state, response, safety, context, iteration=iteration)
        if validation.get("validation_success"):
            final_success = True
            final_reason = "Patch applied and validation passed."
            break
        save_repair_feedback_for_next_iteration(state, context, response, validation, iteration)
        final_reason = "Validation failed; rebuilt artifacts and will retry if iterations remain."
        build_failure_context(state, iteration=iteration, prefix="validation_")

    workspace_deleted = finalize_run(
        state,
        source_root,
        initial_success=False,
        final_success=final_success,
        iterations=iteration,
        reason=final_reason,
        keep_workspace=keep_workspace,
    )
    return {"run_id": run_id, "report_dir": str(report_dir), "workspace": str(workspace), "workspace_deleted": workspace_deleted, "success": final_success, "reason": final_reason}


def main() -> int:
    parser = argparse.ArgumentParser(description="Run isolated dbt self-healing experiment with LLM-generated patching.")
    parser.add_argument(
        "--project-root",
        type=Path,
        default=None,
        help="Path to the dbt project root. Defaults to the current directory when it contains dbt_project.yml.",
    )
    parser.add_argument(
        "--experiments-root",
        type=Path,
        default=Path(__file__).resolve().parents[1],
        help="Path where experiment runs, workspaces, memory, and scenarios are stored.",
    )
    parser.add_argument(
        "--keep-workspace",
        action="store_true",
        help="Keep the isolated workspace after the run for debugging. By default it is deleted after rollup artifacts are saved.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    scenario = subparsers.add_parser("scenario", help="Scenario Fault Injection Mode")
    scenario.add_argument("--scenario-id", required=True)
    scenario.add_argument("--max-iterations", type=int, default=3)

    scenario_all = subparsers.add_parser("scenario-all", help="Apply every scenario fault in one isolated run")
    scenario_all.add_argument("--max-iterations", type=int, default=3)

    batch = subparsers.add_parser("batch", help="Batch Ingestion Simulation Mode")
    batch.add_argument("--batch-id", required=True)
    batch.add_argument("--max-iterations", type=int, default=3)

    auto_dbt = subparsers.add_parser("auto-dbt", help="Run a dbt command and invoke LLM repair when it fails")
    auto_dbt.add_argument("--max-iterations", type=int, default=3)
    auto_dbt.add_argument("dbt_args", nargs=argparse.REMAINDER)

    args = parser.parse_args()
    source_root = (args.project_root or Path.cwd()).resolve()
    experiments_root = args.experiments_root.resolve()
    if not (source_root / "dbt_project.yml").exists():
        raise SystemExit(f"Project root does not contain dbt_project.yml: {source_root}")
    os.environ["JAFFLE_EXPERIMENTS_ROOT"] = str(experiments_root)
    try:
        if args.command == "scenario":
            result = run_pipeline(source_root, experiments_root, "scenario_fault_injection", args.scenario_id, None, args.max_iterations, args.keep_workspace)
        elif args.command == "scenario-all":
            result = run_pipeline(source_root, experiments_root, "scenario_fault_injection_all", "ALL_SCENARIOS", None, args.max_iterations, args.keep_workspace)
        elif args.command == "auto-dbt":
            dbt_args = args.dbt_args or ["build"]
            if dbt_args and dbt_args[0] == "--":
                dbt_args = dbt_args[1:]
            result = run_pipeline(source_root, experiments_root, "auto_dbt_repair", "DBT_AUTO", None, args.max_iterations, args.keep_workspace, dbt_args)
        else:
            result = run_pipeline(source_root, experiments_root, "batch_ingestion_simulation", None, args.batch_id, args.max_iterations, args.keep_workspace)
    except Exception as exc:  # noqa: BLE001 - CLI prints a clear terminal error.
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0 if result.get("success") else 1


if __name__ == "__main__":
    raise SystemExit(main())
