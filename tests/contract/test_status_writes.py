"""Order status is written only from lifecycle.transition results (FR-002), found by an AST scan.

A status write is an order-record dict literal (it spreads ``**order`` or has ``updated_at``) with a "status" key, or an assignment to ``x["status"]``. Its value
is acceptable when it is a ``transition(...)`` call, or a name every one of whose bindings in the
enclosing function is a ``transition(...)`` call. Anything else (a literal, a parameter, a name fed
by something other than ``transition``) is reported.
"""

import ast
from pathlib import Path

SRC = Path(__file__).resolve().parents[2] / "src"

# The only status write exempt from the transition rule: the store reading a stored row back.
# Each is (file, enclosing function, rendered value). Everything else, including create_order's
# first status, must come from lifecycle.
KNOWN_EXISTING = {
    ("software_factory/sqlite_store.py", "_load_order", "row[2]"),
}


def _is_initial_status_ref(value):
    """lifecycle's named initial status: ``INITIAL_STATUS`` or ``lifecycle.INITIAL_STATUS``."""
    if isinstance(value, ast.Name):
        return value.id == "INITIAL_STATUS"
    return (
        isinstance(value, ast.Attribute) and value.attr == "INITIAL_STATUS"
        and isinstance(value.value, ast.Name) and value.value.id == "lifecycle"
    )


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
    # Creation has no prior status to transition from: it takes lifecycle's initial status.
    if _is_initial_status_ref(value) and func is not None and func.name == "create_order":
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
    initial = ast.parse(
        "def create_order(fields):\n"
        "    return {'status': INITIAL_STATUS, 'updated_at': 1}\n"
        "def other(order):\n"
        "    return {**order, 'status': INITIAL_STATUS}\n"
        "def literal(fields):\n"
        "    return {'status': 'draft', 'updated_at': 1}\n"
    )
    assert [(f, v) for f, v, _ in scan(initial)] == [("other", "INITIAL_STATUS"), ("literal", "'draft'")]


def test_lifecycle_names_its_initial_status():
    # create_order must take its first status from lifecycle, so lifecycle must name it. The initial
    # status is the one status in the FR-011 table that no row can transition into.
    from software_factory import lifecycle

    targets = set().union(*lifecycle.TRANSITIONS.values())
    roots = set(lifecycle.TRANSITIONS) - targets
    assert hasattr(lifecycle, "INITIAL_STATUS"), (
        "FR-002: lifecycle must expose a named INITIAL_STATUS for create_order's first status"
    )
    assert {lifecycle.INITIAL_STATUS} == roots, "INITIAL_STATUS must be the table's only unreachable status"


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
