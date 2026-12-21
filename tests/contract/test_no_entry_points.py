"""FR-001 (amends 001 FR-018): the repository ships exactly one entry point, the `sf` console script."""

import ast
import importlib
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _find(project_dir: Path) -> list:
    mod = importlib.import_module("software_factory.entry_points")
    fn = getattr(mod, "find_entry_points", None)
    assert fn is not None, "FR-018: software_factory.entry_points.find_entry_points must exist"
    return [str(f) for f in fn(project_dir)]


def test_repo_has_exactly_the_sf_entry_point():
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    assert project.get("scripts") == {"sf": "software_factory.cli:main"}, (
        f"FR-001: [project.scripts] must be exactly the sf script; got: {project.get('scripts')!r}"
    )
    assert "gui-scripts" not in project, "FR-001: no [project.gui-scripts] allowed"
    assert "entry-points" not in project, "FR-001: no [project.entry-points] allowed"
    assert not list((ROOT / "src").rglob("__main__.py")), "FR-001: no __main__.py module allowed"

    findings = _find(ROOT)
    assert findings == [], f"FR-001: the scanner must report nothing beyond sf; found: {findings}"

    cli = ROOT / "src" / "software_factory" / "cli.py"
    assert cli.is_file(), "FR-001: src/software_factory/cli.py (target of sf) must exist"
    tree = ast.parse(cli.read_text(encoding="utf-8"), filename=str(cli))
    imported = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported += [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            imported.append(node.module)
    foreign = sorted(
        {n.split(".")[0] for n in imported}
        - set(sys.stdlib_module_names)
        - {"software_factory", "__future__"}
    )
    assert foreign == [], f"FR-001: cli.py may import only software_factory and the stdlib; found {foreign}"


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
