"""Inspect the store from outside the order core (spec FR-006) and on its own connection (FR-006a)."""

import os
import sqlite3
import stat

from software_factory.sqlite_store import DEFAULT_WAIT_SECONDS
from tests.support.audit import assert_clean
from tests.support.journey import Journey

FIELDS = {
    "intent": "Add a health endpoint",
    "brief": "Implement GET /health returning 200.",
    "repo": "repo-a",
    "base_sha": "b" * 40,
    "runner_id": "stub",
    "launch_description": {"model": "model-x", "args": ["--fast"]},
    "deliverable_predicate": {
        "branch": "factory/x",
        "min_commits_past_base": 1,
        "verify": [{"cmd": "pytest", "expect": "0"}],
        "tasks": ["T1"],
        "pr": "optional",
        "report_path": "report.md",
    },
    "memories": [],
    "conventions": "",
}
ALLOWED_FILES = {"factory.db", "factory.db-wal", "factory.db-shm"}


def _mode(path):
    return stat.S_IMODE(os.lstat(path).st_mode)


def test_modes_journal_and_file_set(tmp_path):
    j = Journey(tmp_path)
    order_id, request_hash = j.seal(FIELDS)
    assert j.dispatch(order_id, request_hash) == "running", "FR-006: the journey needs a store with real writes"

    assert _mode(j.root) == 0o700, f"FR-006: store directory mode is {_mode(j.root):o}, expected 700"
    assert _mode(j.root / "factory.db") == 0o600, "FR-006: the database file must be mode 600"
    for side in ("factory.db-wal", "factory.db-shm"):
        assert (j.root / side).exists(), f"FR-006: {side} must exist while the store is open"
        assert _mode(j.root / side) == 0o600, f"FR-006: {side} mode is {_mode(j.root / side):o}, expected 600"

    outside = sqlite3.connect(f"file:{j.root / 'factory.db'}?mode=ro", uri=True)
    try:
        (mode,) = outside.execute("PRAGMA journal_mode").fetchone()
    finally:
        outside.close()
    assert mode == "wal", f"FR-006: the journal mode read from an outside connection is {mode!r}, expected 'wal'"

    present = set(os.listdir(j.root))
    assert present <= ALLOWED_FILES, f"FR-006: unexpected files in the store directory: {sorted(present - ALLOWED_FILES)}"
    assert j.log.parent != j.root and j.root not in j.log.parents, (
        "FR-006: the runner log must live in a sibling directory, never inside the store directory"
    )
    j.close()
    assert_clean(j.root, j.log)


def test_store_connection_settings(tmp_path):
    j = Journey(tmp_path)
    order_id, request_hash = j.seal(FIELDS)
    assert j.dispatch(order_id, request_hash) == "running", "FR-006a: the journey needs a store with real writes"
    conn = j.store_connection()
    (synchronous,) = conn.execute("PRAGMA synchronous").fetchone()
    (foreign_keys,) = conn.execute("PRAGMA foreign_keys").fetchone()
    (busy_ms,) = conn.execute("PRAGMA busy_timeout").fetchone()
    assert synchronous == 2, f"FR-006a: synchronous is {synchronous}, expected 2 (FULL)"
    assert foreign_keys == 1, f"FR-006a: foreign keys are {foreign_keys}, expected 1 (on)"
    assert busy_ms == int(DEFAULT_WAIT_SECONDS * 1000), (
        f"FR-006a: busy timeout is {busy_ms} ms, expected {int(DEFAULT_WAIT_SECONDS * 1000)}"
    )
    j.close()
    assert_clean(j.root, j.log)
