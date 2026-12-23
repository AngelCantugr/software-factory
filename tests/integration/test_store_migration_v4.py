"""Schema version 4 admits the `scope` check kind and changes no existing row (FR-016)."""

import os
import sqlite3
import stat

import pytest

from software_factory.sqlite_store import _SCHEMA_V3, SqliteStore
from tests.integration._crash_helpers import CRASH_EXIT_CODE
from tests.integration.test_store_migration import build_v1_store, open_and_die_at, run_children
from tests.integration.test_store_migration_v3 import (
    AT,
    V1_TABLES,
    V2_TABLES,
    V3_TABLES,
    build_v2_store,
    kinds_named,
    running_order_with_verification,
    stored_rows,
    triggers_of,
    whole_store,
)
from tests.support.raw_db import raw
from tests.support.records import ORDER_A

V3_KINDS = {"branch", "commits", "verify", "task", "report", "pr", "settings"}


def build_v3_store(root, orders):
    """A store as 007 left it: the frozen statements up to V3, user_version 3, rows in every table."""
    build_v2_store(root, orders)
    with raw(root) as conn:
        conn.execute("BEGIN")
        for statement in _SCHEMA_V3:
            conn.execute(statement)
        running = conn.execute("SELECT order_id FROM orders WHERE status = 'running' ORDER BY order_id").fetchall()
        for (order_id,) in running:
            conn.execute(
                "INSERT INTO verification_checks VALUES (?, 4, 'settings', NULL, 'pass', NULL, NULL, NULL, NULL, NULL)",
                (order_id,),
            )
            conn.execute(
                "INSERT INTO artefacts VALUES (?, 1, 'transcript', 'transcripts/a.jsonl', ?, 10, ?)",
                (order_id, "b" * 64, AT),
            )
        conn.execute("PRAGMA user_version = 3")
        conn.execute("COMMIT")


# version -> (builder, the tables a store of that version holds)
OLD_STORES = {
    1: (build_v1_store, V1_TABLES),
    2: (build_v2_store, V2_TABLES),
    3: (build_v3_store, V3_TABLES),
}


def user_version(root):
    with raw(root) as conn:
        return conn.execute("PRAGMA user_version").fetchone()[0]


def assert_migrated_to_v4(root, old_triggers, old_rows):
    version = user_version(root)
    assert version == 4, f"opening an older store must migrate it to schema version 4 (FR-016), got {version}"
    with raw(root) as conn:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        assert tables == set(V3_TABLES), f"version 4 adds no table, got {sorted(tables)}"
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == [], "foreign_key_check must be empty"
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok", "integrity_check must be ok"
    triggers = triggers_of(root)
    for name, definition in old_triggers.items():
        assert triggers.get(name) == definition, f"migration must keep trigger {name} unchanged"
    after = stored_rows(root, old_rows)
    for table, rows in old_rows.items():
        assert after[table] == rows, f"migration must neither change, add nor drop a {table} row (FR-016)"


@pytest.mark.parametrize("version", [1, 2, 3])
def test_old_store_migrates_to_v4_unchanged_with_backup(store_root, version):
    build, tables = OLD_STORES[version]
    build(store_root, 20)
    assert user_version(store_root) == version, f"precondition: a version {version} store"
    old_rows = stored_rows(store_root, tables)
    assert all(old_rows.values()), "precondition: every table of the old store holds rows"
    old_triggers = triggers_of(store_root)
    with raw(store_root) as conn:
        old_dump = list(conn.iterdump())

    SqliteStore(store_root).close()

    assert_migrated_to_v4(store_root, old_triggers, old_rows)
    backup = store_root / f"factory.db.v{version}.bak"
    names = sorted(p.name for p in store_root.glob("*.bak"))
    assert names == [backup.name], f"the upgrade must write exactly {backup.name}, found {names}"
    mode = stat.S_IMODE(os.stat(backup).st_mode)
    assert mode == 0o600, f"the backup must be mode 0600, got {mode:o}"
    saved = sqlite3.connect(backup)
    try:
        assert saved.execute("PRAGMA user_version").fetchone()[0] == version, "the backup must hold the old version"
        assert list(saved.iterdump()) == old_dump, "the backup must equal the pre-upgrade store in content"
    finally:
        saved.close()


def test_v4_migration_is_one_transaction(tmp_path):
    # Killed before the commit: still the whole of version 3.
    root = tmp_path / "killed-before"
    build_v3_store(root, 20)
    unchanged = whole_store(root, V3_TABLES)
    [code] = run_children(open_and_die_at, (root, "migrate:before"))
    assert code == CRASH_EXIT_CODE, f"opening a version 3 store must run a migration (FR-016), child exit {code}"
    assert whole_store(root, V3_TABLES) == unchanged, "a kill before the commit must leave the v3 store unchanged"

    # Killed after the commit: the whole of version 4.
    root = tmp_path / "killed-after"
    build_v3_store(root, 20)
    old_triggers, old_rows = triggers_of(root), stored_rows(root, V3_TABLES)
    [code] = run_children(open_and_die_at, (root, "migrate:after"))
    assert code == CRASH_EXIT_CODE, f"opening a version 3 store must run a migration (FR-016), child exit {code}"
    assert_migrated_to_v4(root, old_triggers, old_rows)


@pytest.mark.parametrize("origin", ["fresh", 1, 2, 3])
def test_scope_check_rows_admitted(store_root, origin):
    # Version 3's statement list is frozen: widening the kinds must not rewrite it.
    (v3_checks,) = [s for s in _SCHEMA_V3 if s.lstrip().startswith("CREATE TABLE verification_checks")]
    assert kinds_named(v3_checks) == V3_KINDS, "the frozen v3 statements must name exactly the seven v3 kinds"

    if origin != "fresh":
        # An empty old store: the order under test is added after the migration.
        build, _ = OLD_STORES[origin]
        build(store_root, 0)
    with SqliteStore(store_root) as store:
        running_order_with_verification(store, store_root)
    version = user_version(store_root)
    assert version == 4, f"a {origin} store must be at schema version 4 (FR-016), got {version}"

    rows = [
        (1, "scope", None, "pass", None, None),
        (2, "scope", ".github/workflows/ci.yml", "fail", "protected_path_changed", 1),
        (3, "scope", None, "not_evaluated", "branch_failed", None),
    ]
    with raw(store_root) as conn:
        for row in rows:
            try:
                conn.execute(
                    "INSERT INTO verification_checks (order_id, seq, kind, ref, outcome, reason, found)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (ORDER_A, *row),
                )
            except sqlite3.IntegrityError as exc:
                pytest.fail(f"a {origin} store must admit a scope check row (FR-016), refused {row}: {exc}")
        stored = conn.execute(
            "SELECT seq, kind, ref, outcome, reason, found FROM verification_checks ORDER BY seq"
        ).fetchall()
        assert stored == rows, f"scope rows must round-trip unchanged, got {stored}"

        # The kind set stays closed.
        with pytest.raises(sqlite3.IntegrityError, match="CHECK constraint failed"):
            conn.execute(
                "INSERT INTO verification_checks (order_id, seq, kind, outcome) VALUES (?, 4, 'bogus', 'pass')",
                (ORDER_A,),
            )
