"""Order status is written only from lifecycle.transition results (FR-002), found by an AST scan.

A status write is an order-record dict literal (it spreads ``**order`` or has ``updated_at``) with a "status" key, or an assignment to ``x["status"]``. Its value
is acceptable when it is a ``transition(...)`` call, or a name every one of whose bindings in the
enclosing function is a ``transition(...)`` call. Anything else (a literal, a parameter, a name fed
by something other than ``transition``) is reported.
"""

import ast
from pathlib import Path

SRC = Path(__file__).resolve().parents[2] / "src"

# Pre-existing writes that do not come from a transition result, pinned so a new one is flagged and
# a fixed one forces this list to shrink. Each is (file, enclosing function, rendered value).
KNOWN_EXISTING = {
    ("software_factory/core.py", "create_order", "'draft'"),  # creation: there is no prior status
    ("software_factory/core.py", "_seal_order", "'sealed'"),  # transition() is checked, result unused
    ("software_factory/core.py", "_commit_launching", "'launching'"),  # no transition() call
    ("software_factory/core.py", "_commit_resolution", "target"),  # transition() only in the event
    ("software_factory/core.py", "_store_handle", "new_status"),  # event to_status or unchanged
    ("software_factory/sqlite_store.py", "_load_order", "row[2]"),  # reading a stored row back
}


def _is_transition_call(node):
    return isinstance(node, ast.Call) and getattr(node.func, "attr", getattr(node.func, "id", None)) == "transition"


def _bindings(func, name):
    values = []
    for node in ast.walk(func):
        if isinstance(node, ast.Assign):
            if any(isinstance(t, ast.Name) and t.id == name for t in node.targets):
                values.append(node.value)
        elif isinstance(node, (ast.AugAssign, ast.AnnAssign)):
            if isinstance(node.target, ast.Name) and node.target.id == name:
                values.append(node.value)
    return values


def _from_transition(value, func):
    if _is_transition_call(value):
        return True
    if isinstance(value, ast.Name) and func is not None:
        bound = _bindings(func, value.id)
        return bool(bound) and all(_is_transition_call(v) for v in bound)
    return False


def _status_values(node):
    if isinstance(node, ast.Dict):
        keys = {k.value for k in node.keys if isinstance(k, ast.Constant)}
        # An order record spreads the old one or carries updated_at; a read result (a status
        # echoed to a caller) does neither, and is not a write.
        if None in node.keys or "updated_at" in keys:
            return [v for k, v in zip(node.keys, node.values) if isinstance(k, ast.Constant) and k.value == "status"]
        return []
    if isinstance(node, ast.Assign):
        subscripts = [
            t for t in node.targets
            if isinstance(t, ast.Subscript) and isinstance(t.slice, ast.Constant) and t.slice.value == "status"
        ]
        return [node.value] if subscripts else []
    return []


def scan(tree):
    """Return (function name, rendered value, lineno) for each status write not from transition."""
    found = []

    def visit(node, func):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            func = node
        for value in _status_values(node):
            if not _from_transition(value, func):
                found.append((func.name if func else "<module>", ast.unparse(value), node.lineno))
        for child in ast.iter_child_nodes(node):
            visit(child, func)

    visit(tree, None)
    return found


def test_scanner_reports_seeded_violations():
    seeded = ast.parse(
        "def a(order):\n"
        "    order['status'] = 'running'\n"          # literal subscript write
        "def b(order, target):\n"
        "    return {**order, 'status': target}\n"   # parameter, never through transition
        "def c(order):\n"
        "    s = transition(order['status'], 'failed')\n"
        "    s = 'delivered'\n"                       # one binding is not a transition result
        "    return {**order, 'status': s}\n"
    )
    assert [(f, v) for f, v, _ in scan(seeded)] == [("a", "'running'"), ("b", "target"), ("c", "s")]
    clean = ast.parse(
        "def d(order):\n"
        "    s = transition(order['status'], 'cancelled')\n"
        "    return {**order, 'status': s}\n"
        "def e(order):\n"
        "    return {'updated_at': 1, 'status': transition(order['status'], 'sealed')}\n"
    )
    assert scan(clean) == [], "a transition result, direct or through a name, is not a violation"


def test_status_assigned_only_from_transition():
    found = set()
    for path in sorted(SRC.rglob("*.py")):
        rel = path.relative_to(SRC).as_posix()
        for func, value, _ in scan(ast.parse(path.read_text(encoding="utf-8"), filename=str(path))):
            found.add((rel, func, value))
    assert found - KNOWN_EXISTING == set(), (
        f"FR-002: status must be assigned only from lifecycle.transition results, found {sorted(found - KNOWN_EXISTING)}"
    )
    assert KNOWN_EXISTING - found == set(), (
        f"these pinned exceptions no longer exist; remove them from KNOWN_EXISTING: {sorted(KNOWN_EXISTING - found)}"
    )
