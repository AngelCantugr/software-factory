"""Filesystem snapshot for the tree-unchanged check (spec FR-011, SC-005).

Contract pinned by tests/unit/test_tree_snapshot.py.
"""

import os
from pathlib import Path

IGNORED_DIRS = frozenset(
    {"__pycache__", ".venv", ".pytest_cache", ".git", ".spec-kit-dev", ".ruff_cache"}
)


def snapshot(root):
    """Return a mapping of relative posix path -> (size, mtime_ns) for every file under ``root``,
    ignoring caches and tool state (``__pycache__``, ``.venv``, ``.pytest_cache``, ``.ruff_cache``) and
    the ``.git`` and ``.spec-kit-dev`` directories."""
    root = Path(root)
    files = {}
    for directory, dirnames, filenames in os.walk(root):
        dirnames[:] = [name for name in dirnames if name not in IGNORED_DIRS]
        for name in filenames:
            path = Path(directory, name)
            stat = path.lstat()
            files[path.relative_to(root).as_posix()] = (stat.st_size, stat.st_mtime_ns)
    return files


def diff(before, after):
    """Return ``{"added": [...], "changed": [...], "removed": [...]}`` (sorted relative paths)
    comparing two snapshots."""
    return {
        "added": sorted(after.keys() - before.keys()),
        "changed": sorted(path for path in before.keys() & after.keys() if before[path] != after[path]),
        "removed": sorted(before.keys() - after.keys()),
    }
