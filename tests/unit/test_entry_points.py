"""FR-018: find_entry_points(project_dir) detects every way a model session could reach the core.

Contract for the implementer: ``find_entry_points(project_dir)`` returns a sequence of findings,
empty when the tree is clean. Each finding's ``str()`` names what was found (the script name,
entry-point group, or the offending file path / imported module). Tests read findings only
through ``str()`` so the finding type stays the implementer's choice.
"""

import importlib
from pathlib import Path


def _find(project_dir: Path) -> str:
    mod = importlib.import_module("software_factory.entry_points")
    fn = getattr(mod, "find_entry_points", None)
    assert fn is not None, "FR-018: software_factory.entry_points.find_entry_points must exist"
    findings = list(fn(project_dir))
    return "\n".join(str(f) for f in findings)


def _count(project_dir: Path) -> int:
    mod = importlib.import_module("software_factory.entry_points")
    return len(list(mod.find_entry_points(project_dir)))


def test_detects_config_entry_points(tmp_path):
    (tmp_path / "pyproject.toml").write_text(
        '[project]\nname = "demo"\nversion = "0"\n\n'
        '[project.scripts]\nfactory-cli = "demo.cli:main"\n\n'
        '[project.gui-scripts]\nfactory-gui = "demo.gui:main"\n\n'
        '[project.entry-points."factory.plugins"]\nplug = "demo.plug:load"\n'
    )
    text = _find(tmp_path)
    # FR-018: no command-line tool or console script
    assert "factory-cli" in text, f"[project.scripts] entry not reported; got: {text!r}"
    assert "factory-gui" in text, f"[project.gui-scripts] entry not reported; got: {text!r}"
    assert "factory.plugins" in text, f"[project.entry-points] group not reported; got: {text!r}"


def test_clean_pyproject_reports_nothing(tmp_path):
    (tmp_path / "pyproject.toml").write_text(
        '[project]\nname = "demo"\nversion = "0"\ndependencies = []\n'
    )
    assert _count(tmp_path) == 0, "FR-018: a pyproject with no entry-point tables is clean"


def test_detects_main_module(tmp_path):
    pkg = tmp_path / "src" / "demo"
    pkg.mkdir(parents=True)
    (pkg / "__init__.py").write_text("")
    (pkg / "__main__.py").write_text("print('hi')\n")
    text = _find(tmp_path)
    # FR-018: no command-line tool; `python -m demo` is one
    assert "__main__.py" in text, f"__main__.py not reported; got: {text!r}"


def test_detects_server_imports_not_own_strings(tmp_path):
    pkg = tmp_path / "src" / "demo"
    pkg.mkdir(parents=True)
    (pkg / "srv_mcp.py").write_text("import mcp\n")
    (pkg / "srv_from.py").write_text("from fastapi import FastAPI\n")
    (pkg / "srv_sub.py").write_text("import uvicorn.config\n")
    # Module names held only as strings, in a docstring and in comments are not imports.
    (pkg / "names.py").write_text(
        '"""Mentions mcp and fastapi and uvicorn."""\n'
        'KNOWN = ["mcp", "fastapi", "uvicorn", "flask"]\n'
        "# import mcp\n"
        "import json\n"
    )
    text = _find(tmp_path)
    # FR-018: no MCP tool, no network listener
    assert "srv_mcp.py" in text, f"'import mcp' not reported; got: {text!r}"
    assert "srv_from.py" in text, f"'from fastapi import ...' not reported; got: {text!r}"
    assert "srv_sub.py" in text, f"'import uvicorn.config' not reported; got: {text!r}"
    assert "names.py" not in text, f"module names held as strings were flagged: {text!r}"


def test_unparseable_python_file_is_skipped(tmp_path):
    pkg = tmp_path / "src" / "demo"
    pkg.mkdir(parents=True)
    # FR-018: a file that cannot be parsed must not abort the scan or hide other findings.
    (pkg / "broken_syntax.py").write_text("def oops(:\n    import mcp\n")
    (pkg / "bad_bytes.py").write_bytes(b"import mcp\n\xff\xfe\x80 not utf-8\n")
    (pkg / "srv_ok.py").write_text("import fastapi\n")
    text = _find(tmp_path)
    assert "srv_ok.py" in text, f"positive control not reported; got: {text!r}"
    assert "broken_syntax.py" not in text, f"syntax-error file was flagged: {text!r}"
    assert "bad_bytes.py" not in text, f"undecodable file was flagged: {text!r}"


def test_detects_server_submodule_from_import(tmp_path):
    pkg = tmp_path / "src" / "demo"
    pkg.mkdir(parents=True)
    (pkg / "srv_http.py").write_text("from http import server\n")
    (pkg / "srv_xmlrpc.py").write_text("from xmlrpc import server\n")
    (pkg / "srv_aliased.py").write_text("from http import HTTPStatus, server as srv\n")
    # Same packages, but importing names that are not server modules: not entry points.
    (pkg / "ok_http.py").write_text("from http import HTTPStatus\n")
    (pkg / "ok_xmlrpc.py").write_text("from xmlrpc import client\n")
    text = _find(tmp_path)
    # FR-018: no network listener; http.server / xmlrpc.server are one however they are imported
    assert "srv_http.py" in text, f"'from http import server' not reported; got: {text!r}"
    assert "srv_xmlrpc.py" in text, f"'from xmlrpc import server' not reported; got: {text!r}"
    assert "srv_aliased.py" in text, f"'from http import ..., server as srv' not reported: {text!r}"
    assert "ok_http.py" not in text, f"'from http import HTTPStatus' was flagged: {text!r}"
    assert "ok_xmlrpc.py" not in text, f"'from xmlrpc import client' was flagged: {text!r}"


def test_relative_from_import_is_ignored(tmp_path):
    pkg = tmp_path / "src" / "demo"
    pkg.mkdir(parents=True)
    # FR-018: a relative import names a sibling module of the project, never the third-party
    # server package, even when the sibling happens to share a server module's name.
    (pkg / "rel_sibling.py").write_text("from .mcp import x\n")
    (pkg / "rel_dot_only.py").write_text("from . import server\n")
    (pkg / "rel_parent.py").write_text("from ..http import server\n")
    # Positive control: the same name, absolute, is still reported.
    (pkg / "abs_server.py").write_text("from mcp import x\n")
    text = _find(tmp_path)
    assert "abs_server.py" in text, f"positive control not reported; got: {text!r}"
    assert "rel_sibling.py" not in text, f"'from .mcp import x' was flagged: {text!r}"
    assert "rel_dot_only.py" not in text, f"'from . import server' was flagged: {text!r}"
    assert "rel_parent.py" not in text, f"'from ..http import server' was flagged: {text!r}"


SF_SCRIPT = '[project.scripts]\nsf = "software_factory.cli:main"\n'
_HEADER = '[project]\nname = "demo"\nversion = "0"\n\n'


def _write_pyproject(project_dir: Path, body: str) -> None:
    (project_dir / "pyproject.toml").write_text(_HEADER + body)


def test_allows_only_the_sf_script(tmp_path):
    """FR-001 (amends 001 FR-018): exactly `sf = software_factory.cli:main` is allowed; all else reported."""
    # The one allowed entry point alone is clean.
    allowed = tmp_path / "allowed"
    allowed.mkdir()
    _write_pyproject(allowed, SF_SCRIPT)
    assert _find(allowed) == "", f"FR-001: the sf script alone must be clean; got: {_find(allowed)!r}"

    # An extra console script next to sf is reported by name.
    extra = tmp_path / "extra"
    extra.mkdir()
    _write_pyproject(extra, SF_SCRIPT + 'factory-cli = "demo.cli:main"\n')
    text = _find(extra)
    assert "factory-cli" in text, f"FR-001: a second console script not reported; got: {text!r}"

    # The name `sf` pointing anywhere else is not the allowed entry point.
    wrong_target = tmp_path / "wrong_target"
    wrong_target.mkdir()
    _write_pyproject(wrong_target, '[project.scripts]\nsf = "evil.module:main"\n')
    assert _count(wrong_target) >= 1, "FR-001: sf with a target other than software_factory.cli:main must be reported"

    # `sf` under gui-scripts or an entry-point group is not the allowed console script.
    gui = tmp_path / "gui"
    gui.mkdir()
    _write_pyproject(gui, '[project.gui-scripts]\nsf = "software_factory.cli:main"\n')
    assert _count(gui) >= 1, "FR-001: sf as a [project.gui-scripts] entry must be reported"

    group = tmp_path / "group"
    group.mkdir()
    _write_pyproject(group, SF_SCRIPT + '[project.entry-points."factory.plugins"]\nplug = "demo.plug:load"\n')
    text = _find(group)
    assert "factory.plugins" in text, f"FR-001: an entry-point group not reported beside sf; got: {text!r}"

    # A __main__.py and a server/MCP import are still reported when the sf script is present.
    src = tmp_path / "src_case"
    pkg = src / "src" / "demo"
    pkg.mkdir(parents=True)
    _write_pyproject(src, SF_SCRIPT)
    (pkg / "__main__.py").write_text("print('hi')\n")
    (pkg / "srv_mcp.py").write_text("import mcp\n")
    text = _find(src)
    assert "__main__.py" in text, f"FR-001: __main__.py not reported beside sf; got: {text!r}"
    assert "srv_mcp.py" in text, f"FR-001: MCP import not reported beside sf; got: {text!r}"
