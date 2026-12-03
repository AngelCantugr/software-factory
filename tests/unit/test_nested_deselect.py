"""With SF_NESTED set, the sensitivity and tree tests are deselected (spec FR-010, FR-011; R7, R12).

A nested run is the child pytest the sensitivity run and the tree check start. If it ran the
sensitivity and tree tests it would recurse. The check collects a small tmp tree that holds a copy
of the real tests/conftest.py and three trivial files named after the real meta tests
(tests/journeys/test_defect_sensitivity.py and tests/journeys/test_tree_unchanged.py, per tasks.md)
plus an ordinary journey. It never runs the real suite.

Assumption: the deselection is keyed on those two file names, the only names the plan gives them.
"""

import os
import shutil
import subprocess
import sys
from pathlib import Path

REAL_CONFTEST = Path(__file__).resolve().parents[1] / "conftest.py"
META = ("test_defect_sensitivity.py", "test_tree_unchanged.py")
ORDINARY = "test_book.py"


def _collect(tree, nested):
    env = {k: v for k, v in os.environ.items() if k not in ("SF_NESTED", "SF_DEFECT")}
    if nested:
        env["SF_NESTED"] = "1"
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "tests/journeys", "--collect-only", "-q", "-p", "no:cacheprovider"],
        cwd=tree,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, f"collection failed:\n{result.stdout}\n{result.stderr}"
    return {ln.strip() for ln in result.stdout.splitlines() if "::" in ln}


def test_nested_run_deselects_meta_tests(tmp_path):
    tree = tmp_path / "proj"
    (tree / "tests" / "journeys").mkdir(parents=True)
    shutil.copy(REAL_CONFTEST, tree / "tests" / "conftest.py")
    for name in (*META, ORDINARY):
        (tree / "tests" / "journeys" / name).write_text(f"def test_{name[5:-3]}():\n    assert True\n")
    ids = {name: f"tests/journeys/{name}::test_{name[5:-3]}" for name in (*META, ORDINARY)}

    # Control: a normal run collects all three, so the meta tests really exist to be deselected.
    normal = _collect(tree, nested=False)
    assert normal == set(ids.values()), f"control: a normal run must collect all three files, got {normal}"

    # FR-010 / FR-011: under SF_NESTED=1 only the ordinary journey remains.
    nested = _collect(tree, nested=True)
    assert nested == {ids[ORDINARY]}, (
        f"FR-010/FR-011: with SF_NESTED=1 the sensitivity and tree tests must be deselected and the "
        f"ordinary journey kept; collected {sorted(nested)}"
    )
