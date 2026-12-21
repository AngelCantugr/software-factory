"""FR-018: detect every way a model session could reach the core.

``find_entry_points(project_dir)`` reports configured entry points (console scripts, GUI
scripts, plugin groups), ``__main__.py`` modules, and modules that import a server or MCP
framework. Detection of imports is AST-based, so module names held in strings, docstrings or
comments are never flagged.
"""

from __future__ import annotations

import ast
import tomllib
from collections.abc import Iterator
from pathlib import Path

SERVER_MODULES = frozenset(
    {
        "mcp",
        "fastmcp",
        "fastapi",
        "uvicorn",
        "starlette",
        "flask",
        "aiohttp",
        "django",
        "tornado",
        "gunicorn",
        "hypercorn",
        "http.server",
        "socketserver",
        "xmlrpc.server",
    }
)

SKIPPED_DIRS = frozenset({".venv", ".git", "tests"})

_CONFIG_TABLES = ("scripts", "gui-scripts")

ALLOWED_SCRIPT = ("sf", "software_factory.cli:main")


def _config_findings(project_dir: Path) -> Iterator[str]:
    pyproject = project_dir / "pyproject.toml"
    if not pyproject.is_file():
        return
    project = tomllib.loads(pyproject.read_text(encoding="utf-8")).get("project", {})
    for table in _CONFIG_TABLES:
        for name, target in project.get(table, {}).items():
            if table == "scripts" and (name, target) == ALLOWED_SCRIPT:
                continue
            yield f"{pyproject}: [project.{table}] entry {name!r}"
    for group in project.get("entry-points", {}):
        yield f"{pyproject}: [project.entry-points] group {group!r}"


def _is_server_module(name: str) -> bool:
    parts = name.split(".")
    return any(".".join(parts[:i]) in SERVER_MODULES for i in range(1, len(parts) + 1))


def _imported_server_module(path: Path) -> str | None:
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    except (SyntaxError, UnicodeDecodeError, ValueError):
        return None
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            names = [node.module, *(f"{node.module}.{alias.name}" for alias in node.names)]
        else:
            continue
        for name in names:
            if _is_server_module(name):
                return name
    return None


def _python_files(project_dir: Path) -> Iterator[Path]:
    for path in sorted(project_dir.rglob("*.py")):
        relative_dirs = path.relative_to(project_dir).parts[:-1]
        if SKIPPED_DIRS.isdisjoint(relative_dirs):
            yield path


def _source_findings(project_dir: Path) -> Iterator[str]:
    for path in _python_files(project_dir):
        if path.name == "__main__.py":
            yield f"{path}: __main__.py module (python -m entry point)"
        module = _imported_server_module(path)
        if module is not None:
            yield f"{path}: imports server/MCP module {module!r}"


def find_entry_points(project_dir: Path) -> list[str]:
    """Return one description per entry point found under ``project_dir``; empty when clean."""
    project_dir = Path(project_dir)
    return [*_config_findings(project_dir), *_source_findings(project_dir)]
