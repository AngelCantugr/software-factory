"""Rules every journey test file obeys (spec FR-012, FR-013).

No skip or xfail; every assert carries a message naming a requirement id; no network imports;
subprocess only in the sensitivity and tree tests. An absent or empty tests/journeys passes.
"""

import ast
import re
from pathlib import Path

JOURNEYS = Path(__file__).resolve().parents[1] / "journeys"
SKIPS = {"skip", "skipif", "xfail", "importorskip"}
NETWORK = {"socket", "urllib", "http"}
SUBPROCESS_ALLOWED = {"test_defect_sensitivity.py", "test_tree_unchanged.py"}
REQUIREMENT_ID = re.compile(r"\b(?:FR|SC)-\d+")


def _imports(tree):
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            yield from (a.name.split(".")[0] for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            yield node.module.split(".")[0]


def _violations(path: Path) -> list[str]:
    source = path.read_text()
    tree = ast.parse(source)
    found = []
    for node in ast.walk(tree):
        name = node.attr if isinstance(node, ast.Attribute) else getattr(node, "id", None)
        if name in SKIPS:
            found.append(f"{path.name}:{node.lineno} uses {name}")
        if isinstance(node, ast.Assert):
            msg = ast.get_source_segment(source, node.msg) if node.msg is not None else ""
            if not REQUIREMENT_ID.search(msg or ""):
                found.append(f"{path.name}:{node.lineno} assert has no message naming a requirement id")
    for module in _imports(tree):
        if module in NETWORK:
            found.append(f"{path.name} imports {module}")
        if module == "subprocess" and path.name not in SUBPROCESS_ALLOWED:
            found.append(f"{path.name} imports subprocess")
    return found


def test_journeys_follow_the_rules():
    files = sorted(JOURNEYS.rglob("*.py")) if JOURNEYS.is_dir() else []
    violations = [v for path in files for v in _violations(path)]
    assert violations == [], f"FR-012/FR-013: journey rule violations: {violations}"
