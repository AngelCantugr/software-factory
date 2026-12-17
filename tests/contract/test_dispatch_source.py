"""No shipped call path may default the approval source (FR-004), found by an AST scan of src/."""

import ast
from pathlib import Path

SRC = Path(__file__).resolve().parents[2] / "src"
FORBIDDEN = "operator_signal"


def _is_str(node, value):
    return isinstance(node, ast.Constant) and node.value == value


def scan(tree):
    """Report each dispatch call with a source-less approval dict, and each place the string
    "operator_signal" is supplied as an approval source (keyword, dict value or .get default)."""
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            name = getattr(node.func, "attr", getattr(node.func, "id", None))
            if name == "dispatch":
                candidates = list(node.args[2:3]) + [k.value for k in node.keywords if k.arg == "approval"]
                for arg in candidates:
                    keys = {k.value for k in arg.keys if isinstance(k, ast.Constant)} if isinstance(arg, ast.Dict) else None
                    if keys is not None and "source" not in keys:
                        found.append((node.lineno, "dispatch approval dict lacks an explicit source"))
            for kw in node.keywords:
                if kw.arg in ("approval_source", "source") and _is_str(kw.value, FORBIDDEN):
                    found.append((node.lineno, f"{kw.arg}={FORBIDDEN!r} supplied as a source"))
            if name == "get" and len(node.args) == 2 and _is_str(node.args[0], "source") and _is_str(node.args[1], FORBIDDEN):
                found.append((node.lineno, f"approval.get('source', {FORBIDDEN!r}) default"))
        elif isinstance(node, ast.Dict):
            for key, value in zip(node.keys, node.values):
                if _is_str(key, "source") and _is_str(value, FORBIDDEN):
                    found.append((node.lineno, f"'source': {FORBIDDEN!r} in a dict"))
    return found


def test_scanner_reports_seeded_violations():
    seeded = ast.parse(
        "core.dispatch('operator', oid, {'request_hash': h})\n"
        "x = {'source': 'operator_signal', 'request_hash': h}\n"
        "event(approval_source='operator_signal')\n"
        "s = approval.get('source', 'operator_signal')\n"
    )
    assert len(scan(seeded)) == 4, "the scanner must catch all four seeded violation shapes"
    clean = ast.parse(
        "core.dispatch('operator', oid, {'request_hash': h, 'source': src})\n"
        "ALLOWED = frozenset({'operator_prompt', 'operator_terminal', 'operator_signal'})\n"
    )
    assert scan(clean) == [], "an explicit source and a closed-set literal are not violations"


def test_src_passes_explicit_source_and_never_operator_signal():
    violations = []
    for path in sorted(SRC.rglob("*.py")):
        for lineno, what in scan(ast.parse(path.read_text(encoding="utf-8"), filename=str(path))):
            violations.append(f"{path.relative_to(SRC)}:{lineno}: {what}")
    assert violations == [], (
        "FR-004: src/ must pass an explicit approval source and never default to operator_signal; "
        f"found {violations}"
    )
