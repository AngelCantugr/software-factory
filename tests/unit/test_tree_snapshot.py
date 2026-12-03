"""The tree snapshot behind the working-tree-unchanged check (spec FR-011, SC-005).

Contract pinned here (tests/support/tree.py):

* ``snapshot(root)`` returns a mapping of relative posix path -> (size, mtime_ns) for every file
  under ``root``, skipping any ``__pycache__``, ``.venv`` and ``.pytest_cache`` directory.
* ``diff(before, after)`` returns ``{"added": [...], "changed": [...], "removed": [...]}``, each a
  sorted list of relative posix paths. A file is changed when its size or modification time differs.
"""

import os

from tests.support.tree import diff, snapshot


def _write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def test_snapshot_detects_changes_and_ignores_caches(tmp_path):
    _write(tmp_path / "keep.txt", "same")
    _write(tmp_path / "pkg" / "edit.py", "one")
    _write(tmp_path / "pkg" / "gone.py", "bye")
    _write(tmp_path / "pkg" / "__pycache__" / "edit.cpython.pyc", "c1")
    _write(tmp_path / ".venv" / "lib" / "site.py", "v1")
    _write(tmp_path / ".pytest_cache" / "v" / "lastfailed", "{}")
    os.utime(tmp_path / "pkg" / "edit.py", ns=(1_000_000_000, 1_000_000_000))
    _write(tmp_path / "mtime_only.txt", "abcd")
    _write(tmp_path / "size_only.txt", "ab")
    for name in ("mtime_only.txt", "size_only.txt"):
        os.utime(tmp_path / name, ns=(1_000_000_000, 1_000_000_000))

    before = snapshot(tmp_path)

    _write(tmp_path / "pkg" / "new.py", "added")
    _write(tmp_path / "pkg" / "edit.py", "one two")
    os.utime(tmp_path / "pkg" / "edit.py", ns=(2_000_000_000, 2_000_000_000))
    (tmp_path / "pkg" / "gone.py").unlink()
    os.utime(
        tmp_path / "mtime_only.txt", ns=(2_000_000_000, 2_000_000_000)
    )  # same size, new mtime
    _write(
        tmp_path / "size_only.txt", "abc"
    )  # new size, mtime pinned back to the old value
    os.utime(tmp_path / "size_only.txt", ns=(1_000_000_000, 1_000_000_000))
    # Cache churn that must be invisible: added, changed and removed.
    _write(tmp_path / "pkg" / "__pycache__" / "new.cpython.pyc", "c2")
    _write(tmp_path / "pkg" / "__pycache__" / "edit.cpython.pyc", "c1-changed-longer")
    _write(tmp_path / ".venv" / "lib" / "other.py", "v2")
    (tmp_path / ".venv" / "lib" / "site.py").unlink()
    _write(tmp_path / ".pytest_cache" / "v" / "lastfailed", '{"x": true}')
    _write(tmp_path / ".pytest_cache" / "README.md", "new")

    after = snapshot(tmp_path)
    result = diff(before, after)

    assert result == {
        "added": ["pkg/new.py"],
        "changed": ["mtime_only.txt", "pkg/edit.py", "size_only.txt"],
        "removed": ["pkg/gone.py"],
    }, (
        "FR-011/SC-005: the tree diff must report exactly the added, changed and removed "
        f"files and ignore __pycache__, .venv and .pytest_cache; got {result!r}"
    )
    assert diff(after, snapshot(tmp_path)) == {
        "added": [],
        "changed": [],
        "removed": [],
    }, "SC-005: two snapshots of an untouched tree must show 0 differences"


def test_snapshot_ignores_git_runner_workspace_and_lint_cache(tmp_path):
    _write(tmp_path / "keep.txt", "same")
    for name in (".git", ".spec-kit-dev", ".ruff_cache"):
        _write(tmp_path / name / "inner" / "file", "x")

    assert sorted(snapshot(tmp_path)) == ["keep.txt"], (
        "FR-011: .git, the .spec-kit-dev runner workspace and .ruff_cache are not repository content "
        "and must stay out of the tree snapshot"
    )
