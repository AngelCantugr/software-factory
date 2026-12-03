"""Working-tree-unchanged check (spec FR-011, SC-005).

A child pytest run of the journeys (not the sensitivity run, not this test: conftest deselects both
when SF_NESTED is set) must leave the repository tree as it found it. Caches (``__pycache__``,
``.venv``, ``.pytest_cache``) are ignored by name in ``tests.support.tree``; the child also runs with
``-p no:cacheprovider`` and a ``--basetemp`` under the outer ``tmp_path``.
"""

import os
import subprocess
import sys
from pathlib import Path

from tests.support.tree import diff, snapshot

ROOT = Path(__file__).resolve().parents[2]
CHILD_TIMEOUT_SECONDS = 90


def test_journeys_leave_tree_unchanged(tmp_path):
    before = snapshot(ROOT)

    env = {**os.environ, "SF_NESTED": "1"}
    env.pop("SF_DEFECT", None)
    command = [
        sys.executable, "-m", "pytest", "tests/journeys", "-q", "-p", "no:cacheprovider",
        "--basetemp", str(tmp_path / "child"),
    ]
    done = subprocess.run(
        command, cwd=ROOT, env=env, capture_output=True, text=True, timeout=CHILD_TIMEOUT_SECONDS
    )
    output = done.stdout + done.stderr

    after = snapshot(ROOT)
    assert done.returncode == 0, (
        f"FR-011: the child journeys run must pass (exit code {done.returncode}); "
        f"output tail:\n{output[-1500:]}"
    )
    changes = diff(before, after)
    assert changes == {"added": [], "changed": [], "removed": []}, (
        "FR-011/SC-005: a child run of the journeys must leave the repository tree unchanged "
        f"(0 changed or new files); got {changes!r}"
    )
