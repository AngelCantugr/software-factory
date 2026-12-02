"""FR-018: the repository ships no entry point a model session can reach."""

import importlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _find(project_dir: Path) -> list:
    mod = importlib.import_module("software_factory.entry_points")
    fn = getattr(mod, "find_entry_points", None)
    assert fn is not None, "FR-018: software_factory.entry_points.find_entry_points must exist"
    return [str(f) for f in fn(project_dir)]


def test_repo_has_no_entry_points():
    findings = _find(ROOT)
    assert findings == [], f"FR-018: repository must ship no entry point; found: {findings}"


def test_scan_ignores_venv_git_and_test_fixtures(tmp_path):
    for rel in (".venv/lib/site/pkg", ".git/hooks", "tests/fixtures/bad"):
        d = tmp_path / rel
        d.mkdir(parents=True)
        (d / "__main__.py").write_text("print('x')\n")
        (d / "srv.py").write_text("import mcp\n")
    assert _find(tmp_path) == [], "FR-018: .venv, .git and tests/ must be skipped by the scan"
    # Control: the same content outside those directories is reported.
    bad = tmp_path / "src" / "demo"
    bad.mkdir(parents=True)
    (bad / "__main__.py").write_text("print('x')\n")
    assert any("__main__.py" in f for f in _find(tmp_path)), (
        "FR-018: a __main__.py under src/ must still be reported"
    )
