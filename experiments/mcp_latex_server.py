#!/usr/bin/env python3
"""MCP server for basic LaTeX file operations inside this workspace."""

from __future__ import annotations

import asyncio
import os
import re
import shutil
from pathlib import Path
from typing import Literal

from mcp.server.fastmcp import Context, FastMCP
from pydantic import BaseModel, Field


BASE_PATH = Path(os.environ.get("LATEX_SERVER_BASE_PATH", ".")).resolve()
TEMPLATES_DIR = Path(__file__).parent / "latex_templates"

mcp = FastMCP(
    "latex-server",
    instructions=(
        "LaTeX document server. Use tools to create, edit, read, validate, "
        "compile, and list LaTeX files. All file paths are relative to the "
        "configured base directory."
    ),
)


class FileResult(BaseModel):
    path: str
    success: bool
    message: str
    content: str | None = None


class ValidationResult(BaseModel):
    path: str
    valid: bool
    issues: list[str] = Field(default_factory=list)


class StructureInfo(BaseModel):
    path: str
    document_class: str | None = None
    title: str | None = None
    author: str | None = None
    packages: list[str] = Field(default_factory=list)
    sections: list[str] = Field(default_factory=list)


class CompileResult(BaseModel):
    path: str
    success: bool
    pdf_path: str | None = None
    log_output: str = ""
    errors: list[str] = Field(default_factory=list)


class FileInfo(BaseModel):
    path: str
    size_bytes: int


class FileListResult(BaseModel):
    directory: str
    files: list[FileInfo] = Field(default_factory=list)


FileListResult.model_rebuild()


def get_safe_path(file_path: str) -> Path:
    path = Path(file_path)
    if not path.is_absolute():
        path = BASE_PATH / path
    resolved = path.resolve()
    try:
        resolved.relative_to(BASE_PATH)
    except ValueError as exc:
        raise ValueError(
            f"Access denied: '{file_path}' resolves outside the allowed directory ({BASE_PATH})"
        ) from exc
    return resolved


def create_latex_template(
    document_type: str,
    title: str,
    author: str,
    date: str,
    content: str,
    packages: list[str],
    geometry: str,
) -> str:
    parts: list[str] = [f"\\documentclass{{{document_type}}}"]
    if geometry:
        parts.append(f"\\usepackage[{geometry}]{{geometry}}")
    parts.extend(
        [
            "\\usepackage[utf8]{inputenc}",
            "\\usepackage[T1]{fontenc}",
            "\\usepackage[english]{babel}",
        ]
    )
    for package in packages:
        parts.append(f"\\usepackage{{{package}}}")
    if title:
        parts.append(f"\\title{{{title}}}")
    if author:
        parts.append(f"\\author{{{author}}}")
    if date:
        parts.append(f"\\date{{{date}}}")
    parts.extend(["", "\\begin{document}"])
    if title:
        parts.append("\\maketitle")
    parts.extend(["", content if content else "% Your content here", "", "\\end{document}"])
    return "\n".join(parts)


@mcp.tool()
async def create_latex_file(
    file_path: str = Field(description="Path for the new .tex file (relative to base dir)"),
    document_type: Literal["article", "report", "book", "letter", "beamer", "minimal"] = "article",
    title: str = "",
    author: str = "",
    date: str = "\\today",
    content: str = "",
    packages: list[str] = Field(default_factory=list),
    geometry: str = Field(default=""),
) -> FileResult:
    path = get_safe_path(file_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    latex_content = create_latex_template(document_type, title, author, date, content, packages, geometry)
    path.write_text(latex_content, encoding="utf-8")
    return FileResult(path=str(path), success=True, message="File created", content=latex_content)


@mcp.tool()
async def create_from_template(
    file_path: str = Field(description="Path for the new .tex file"),
    template: Literal["article", "beamer", "report"] = "article",
) -> FileResult:
    path = get_safe_path(file_path)
    template_file = TEMPLATES_DIR / f"{template}_template.tex"
    if not template_file.exists():
        raise ValueError(f"Template '{template}' not found at {template_file}")
    template_content = template_file.read_text(encoding="utf-8")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(template_content, encoding="utf-8")
    return FileResult(path=str(path), success=True, message=f"Created from '{template}' template", content=template_content)


@mcp.tool()
async def edit_latex_file(
    file_path: str = Field(description="Path to the .tex file to edit"),
    operation: Literal["replace", "insert_before", "insert_after", "append", "prepend"] = Field(
        description="Type of edit operation"
    ),
    new_text: str = Field(description="Text to insert or replace with"),
    search_text: str | None = Field(default=None),
    line_number: int | None = Field(default=None),
) -> FileResult:
    path = get_safe_path(file_path)
    if not path.exists():
        raise FileNotFoundError(f"File not found: {path}")
    content = path.read_text(encoding="utf-8")
    if operation == "replace":
        if not search_text:
            raise ValueError("search_text is required for replace operation")
        if search_text not in content:
            raise ValueError("search_text not found in file")
        content = content.replace(search_text, new_text)
    elif operation in ("insert_before", "insert_after"):
        if search_text:
            if search_text not in content:
                raise ValueError("search_text not found in file")
            replacement = f"{new_text}\n{search_text}" if operation == "insert_before" else f"{search_text}\n{new_text}"
            content = content.replace(search_text, replacement)
        elif line_number is not None:
            lines = content.splitlines()
            if not (1 <= line_number <= len(lines)):
                raise ValueError(f"line_number {line_number} out of range (1-{len(lines)})")
            index = line_number - 1 if operation == "insert_before" else line_number
            lines.insert(index, new_text)
            content = "\n".join(lines)
        else:
            raise ValueError("search_text or line_number is required for insert operations")
    elif operation == "append":
        content = content.rstrip("\n") + "\n" + new_text + "\n"
    elif operation == "prepend":
        content = new_text + "\n" + content
    path.write_text(content, encoding="utf-8")
    return FileResult(path=str(path), success=True, message=f"Operation '{operation}' applied")


@mcp.tool()
async def read_latex_file(
    file_path: str = Field(description="Path to the .tex file to read"),
) -> FileResult:
    path = get_safe_path(file_path)
    if not path.exists():
        raise FileNotFoundError(f"File not found: {path}")
    content = path.read_text(encoding="utf-8")
    return FileResult(path=str(path), success=True, message="File read", content=content)


@mcp.tool()
async def list_latex_files(
    directory_path: str = Field(default="."),
    recursive: bool = Field(default=False),
) -> FileListResult:
    dir_path = get_safe_path(directory_path)
    if not dir_path.is_dir():
        raise NotADirectoryError(f"Not a directory: {dir_path}")
    pattern = "**/*.tex" if recursive else "*.tex"
    files = [
        FileInfo(path=str(f.relative_to(BASE_PATH)), size_bytes=f.stat().st_size)
        for f in sorted(dir_path.glob(pattern))
        if f.is_file()
    ]
    return FileListResult(directory=str(dir_path), files=files)


@mcp.tool()
async def validate_latex(
    file_path: str = Field(description="Path to the .tex file to validate"),
) -> ValidationResult:
    path = get_safe_path(file_path)
    if not path.exists():
        raise FileNotFoundError(f"File not found: {path}")
    content = path.read_text(encoding="utf-8")
    issues: list[str] = []
    stripped = re.sub(r"(?<!\\)%.*", "", content)
    if "\\documentclass" not in stripped:
        issues.append("Missing \\documentclass declaration")
    if "\\begin{document}" not in stripped:
        issues.append("Missing \\begin{document}")
    if "\\end{document}" not in stripped:
        issues.append("Missing \\end{document}")
    clean = re.sub(r"\\[{}]", "", stripped)
    clean = re.sub(r"\\begin\{verbatim\}.*?\\end\{verbatim\}", "", clean, flags=re.DOTALL)
    if clean.count("{") != clean.count("}"):
        issues.append("Unbalanced braces")
    events: list[tuple[int, str, str]] = []
    for match in re.finditer(r"\\begin\{([^}]+)\}", stripped):
        events.append((match.start(), "begin", match.group(1)))
    for match in re.finditer(r"\\end\{([^}]+)\}", stripped):
        events.append((match.start(), "end", match.group(1)))
    events.sort()
    stack: list[str] = []
    for _, kind, name in events:
        if kind == "begin":
            stack.append(name)
        elif not stack:
            issues.append(f"\\end{{{name}}} without matching \\begin")
        elif stack[-1] != name:
            issues.append(f"Expected \\end{{{stack[-1]}}}, found \\end{{{name}}}")
            stack.pop()
        else:
            stack.pop()
    for leftover in stack:
        issues.append(f"Unclosed environment: {leftover}")
    refs = set(re.findall(r"\\ref\{([^}]+)\}", stripped))
    labels = set(re.findall(r"\\label\{([^}]+)\}", stripped))
    for reference in sorted(refs - labels):
        issues.append(f"Undefined reference: {reference}")
    return ValidationResult(path=str(path), valid=not issues, issues=issues)


@mcp.tool()
async def get_latex_structure(
    file_path: str = Field(description="Path to the .tex file to analyze"),
) -> StructureInfo:
    path = get_safe_path(file_path)
    if not path.exists():
        raise FileNotFoundError(f"File not found: {path}")
    content = path.read_text(encoding="utf-8")
    doc_class = None
    match = re.search(r"\\documentclass(?:\[[^\]]*\])?\{([^}]+)\}", content)
    if match:
        doc_class = match.group(1)
    title = None
    match = re.search(r"\\title\{([^}]+)\}", content)
    if match:
        title = match.group(1)
    author = None
    match = re.search(r"\\author\{([^}]+)\}", content)
    if match:
        author = match.group(1)
    packages = list(dict.fromkeys(re.findall(r"\\usepackage(?:\[[^\]]*\])?\{([^}]+)\}", content)))
    sections: list[str] = []
    for label, pattern in [
        ("Part", r"\\part\{([^}]+)\}"),
        ("Chapter", r"\\chapter\{([^}]+)\}"),
        ("Section", r"\\section\{([^}]+)\}"),
        ("Subsection", r"\\subsection\{([^}]+)\}"),
        ("Subsubsection", r"\\subsubsection\{([^}]+)\}"),
    ]:
        for section in re.finditer(pattern, content):
            sections.append(f"{label}: {section.group(1)}")
    return StructureInfo(path=str(path), document_class=doc_class, title=title, author=author, packages=packages, sections=sections)


@mcp.tool()
async def compile_latex(
    file_path: str = Field(description="Path to the .tex file to compile"),
    engine: Literal["pdflatex", "xelatex", "lualatex"] = "pdflatex",
    ctx: Context | None = None,
) -> CompileResult:
    path = get_safe_path(file_path)
    if not path.exists():
        raise FileNotFoundError(f"File not found: {path}")
    engine_path = shutil.which(engine)
    if not engine_path:
        raise RuntimeError(f"'{engine}' not found on PATH. Install a LaTeX distribution first.")
    if ctx:
        await ctx.info(f"Compiling {path.name} with {engine}...")
        await ctx.report_progress(0, 2)
    errors: list[str] = []
    log_output = ""
    for pass_num in range(1, 3):
        proc = await asyncio.create_subprocess_exec(
            engine_path,
            "-interaction=nonstopmode",
            "-halt-on-error",
            str(path.name),
            cwd=str(path.parent),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, stderr = await proc.communicate()
        log_output = stdout.decode("utf-8", errors="replace") + stderr.decode("utf-8", errors="replace")
        if ctx:
            await ctx.report_progress(pass_num, 2)
        if proc.returncode != 0:
            for line in log_output.splitlines():
                if line.startswith("!"):
                    errors.append(line)
            return CompileResult(path=str(path), success=False, pdf_path=None, log_output=log_output[-2000:], errors=errors)
    pdf_path = path.with_suffix(".pdf")
    return CompileResult(path=str(path), success=True, pdf_path=str(pdf_path) if pdf_path.exists() else None, log_output=log_output[-1000:])


@mcp.resource("latex://templates")
async def list_templates() -> str:
    templates = [f.stem.replace("_template", "") for f in TEMPLATES_DIR.glob("*_template.tex")]
    return "Available templates: " + ", ".join(sorted(templates))


@mcp.resource("latex://template/{name}")
async def get_template(name: str) -> str:
    template_file = TEMPLATES_DIR / f"{name}_template.tex"
    if not template_file.exists():
        raise ValueError(f"Template '{name}' not found")
    return template_file.read_text(encoding="utf-8")


if __name__ == "__main__":
    mcp.run()