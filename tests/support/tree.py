"""Filesystem snapshot for the tree-unchanged check (spec FR-011, SC-005).

Stub scaffold only: T132 implements it. Contract pinned by tests/unit/test_tree_snapshot.py.
"""


def snapshot(root):
    """Return a mapping of relative posix path -> (size, mtime_ns) for every file under ``root``,
    ignoring ``__pycache__``, ``.venv`` and ``.pytest_cache``."""
    return {}


def diff(before, after):
    """Return ``{"added": [...], "changed": [...], "removed": [...]}`` (sorted relative paths)
    comparing two snapshots."""
    return {"added": [], "changed": [], "removed": []}
