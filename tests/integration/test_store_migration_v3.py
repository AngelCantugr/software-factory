"""Schema version 3 admits the `settings` check kind and keeps version 2 frozen (FR-012, FR-019)."""

import multiprocessing
import os
import re
import sqlite3
import stat
import time

import pytest

from software_factory.errors import FactoryError
from software_factory.sqlite_store import _SCHEMA_V2, SqliteStore
from tests.integration._crash_helpers import CRASH_EXIT_CODE
from tests.integration.test_store_migration import (
    STATUSES,
    V1_TABLES,
    build_v1_store,
    open_after_barrier,
    open_and_die_at,
    run_children,
)
from tests.support.raw_db import raw
from tests.support.records import HASH, NOW, ORDER_A, dispatch, event, seal

V2_KINDS = {"branch", "commits", "verify", "task", "report", "pr"}


def kinds_named(statement):
    """The kind names in a `kind TEXT NOT NULL CHECK (kind IN (...))` clause."""
    clause = re.search(r"kind\s+TEXT\s+NOT\s+NULL\s+CHECK\s*\(\s*kind\s+IN\s*\(([^)]*)\)", statement)
    assert clause, "the statement must carry a kind CHECK"
    return set(re.findall(r"'([^']*)'", clause.group(1)))


def running_order_with_verification(store, store_root):
    seal(store)
    launching = dispatch(store)
    store.commit(
        ORDER_A,
        {**launching, "status": "running", "launch_attempt": None, "response": {"handle": "h", "launched_at": NOW}},
        event("launched", "launching", "running"),
        launching["version"],
    )
    with raw(store_root) as conn:
        conn.execute(
            "INSERT INTO verifications (order_id, request_hash, head_sha, outcome, started_at, finished_at)"
            " VALUES (?, ?, NULL, 'partial', ?, ?)",
            (ORDER_A, HASH, NOW, NOW),
        )


def test_settings_kind_admitted_and_v2_frozen(store_root):
    # The v2 statement list is frozen: it still names exactly the six version 2 kinds.
    (v2_checks,) = [s for s in _SCHEMA_V2 if s.lstrip().startswith("CREATE TABLE verification_checks")]
    assert kinds_named(v2_checks) == V2_KINDS, "the frozen v2 statements must name exactly the six v2 kinds"

    with SqliteStore(store_root) as store:
        running_order_with_verification(store, store_root)

    with raw(store_root) as conn:
        # The rebuild is safe only because nothing references verification_checks.
        tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")]
        referencing = [
            table for table in tables
            if any(fk[2] == "verification_checks" for fk in conn.execute(f"PRAGMA foreign_key_list({table})"))
        ]
        assert referencing == [], f"no table may hold a foreign key to verification_checks, found {referencing}"

        def add(seq, **fields):
            row = {
                "order_id": ORDER_A, "seq": seq, "kind": "settings", "ref": None, "outcome": "pass",
                "reason": None, "exit_code": None, "duration_ms": None, "found": None, "needed": None,
                **fields,
            }
            try:
                conn.execute(
                    f"INSERT INTO verification_checks ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})",
                    tuple(row.values()),
                )
            except sqlite3.IntegrityError as exc:
                pytest.fail(f"a fresh v3 store must admit {fields or 'a passing'} settings check (FR-012, FR-019): {exc}")

        add(1)
        add(2, outcome="fail", reason="SETTINGS_CHANGED")
        stored = conn.execute(
            "SELECT seq, kind, ref, outcome, reason, exit_code, duration_ms, found, needed"
            " FROM verification_checks WHERE kind = 'settings' ORDER BY seq"
        ).fetchall()
        assert stored == [
            (1, "settings", None, "pass", None, None, None, None, None),
            (2, "settings", None, "fail", "SETTINGS_CHANGED", None, None, None, None),
        ], "settings rows must round-trip with ref, exit_code, duration_ms, found and needed NULL"

        # The rebuilt table kept its kind CHECK and its outcome/reason rule.
        with pytest.raises(sqlite3.IntegrityError, match="CHECK constraint failed"):
            conn.execute(
                "INSERT INTO verification_checks (order_id, seq, kind, outcome) VALUES (?, 3, 'bogus', 'pass')",
                (ORDER_A,),
            )
        with pytest.raises(sqlite3.IntegrityError, match="CHECK constraint failed"):
            conn.execute(
                "INSERT INTO verification_checks (order_id, seq, kind, outcome, reason)"
                " VALUES (?, 3, 'settings', 'fail', NULL)",
                (ORDER_A,),
            )


V2_TABLES = (*V1_TABLES, "verifications", "verification_checks", "verify_claims")
V3_TABLES = (*V2_TABLES, "artefacts")
AT = "2026-01-01T00:00:00+00:00"


def build_v2_store(root, orders):
    """A store as 006 left it: the frozen V1 and V2 statements, user_version 2, rows in every table."""
    build_v1_store(root, orders)  # frozen V1 statements, orders in every status, at user_version 1
    with raw(root) as conn:
        conn.execute("BEGIN")
        for statement in _SCHEMA_V2:
            conn.execute(statement)
        rows = conn.execute("SELECT order_id, status FROM orders ORDER BY order_id").fetchall()
        for n, (order_id, status) in enumerate(rows):
            if status not in ("running", "delivered", "partial"):
                continue
            outcome = "delivered" if status == "delivered" else "partial"
            conn.execute(
                "INSERT INTO verifications VALUES (?, 'hash', ?, ?, ?, ?)",
                (order_id, None if n % 2 else "a" * 40, outcome, AT, AT),
            )
            if status != "running":
                continue
            conn.executemany(
                "INSERT INTO verification_checks VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                [
                    (order_id, 1, "branch", "main", "pass", None, None, None, None, None),
                    (order_id, 2, "verify", "pytest", "fail", "TESTS_FAILED", 1, 1500 + n, None, None),
                    (order_id, 3, "commits", None, "not_evaluated", "NO_BRANCH", None, None, 0, 2),
                ],
            )
            conn.execute(
                "INSERT INTO verify_claims VALUES (?, 'tok', ?, ?, ?, NULL, ?)",
                (order_id, 1000 + n, 123456789 if n % 2 else "Mon Jan  1 00:00:00 2026", AT, "sometime"),
            )
        conn.execute("PRAGMA user_version = 2")
        conn.execute("COMMIT")


BUILDERS = {1: build_v1_store, 2: build_v2_store}


def stored_rows(root, tables):
    """Every row of ``tables`` with its rowid; ``quote`` keeps each value's storage type and bytes."""
    with raw(root) as conn:
        rows = {}
        for table in tables:
            columns = [info[1] for info in conn.execute(f"PRAGMA table_info({table})")]
            quoted = ", ".join(f"quote({column})" for column in columns)
            rows[table] = conn.execute(f"SELECT rowid, {quoted} FROM {table} ORDER BY rowid").fetchall()
        return rows


def triggers_of(root):
    with raw(root) as conn:
        return {name: (table, sql) for name, table, sql in conn.execute(
            "SELECT name, tbl_name, sql FROM sqlite_master WHERE type = 'trigger'"
        )}


def whole_store(root, tables):
    """Both header ids, the whole schema and every row: what "unchanged" means."""
    with raw(root) as conn:
        header = (
            conn.execute("PRAGMA application_id").fetchone()[0],
            conn.execute("PRAGMA user_version").fetchone()[0],
        )
        schema = conn.execute("SELECT type, name, tbl_name, sql FROM sqlite_master ORDER BY name").fetchall()
    return header, schema, stored_rows(root, tables)


def assert_complete_v3(root, old_triggers, old_rows):
    """What version 3 added, per data-model.md, on a store now at version 4: every old row and trigger kept, `artefacts` new and empty."""
    with raw(root) as conn:
        version = conn.execute("PRAGMA user_version").fetchone()[0]
        assert version == 4, f"the store must be at schema version 4, got {version}"
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        assert tables == set(V3_TABLES), f"version 3 is the version 2 tables plus artefacts, got {sorted(tables)}"
        assert conn.execute("SELECT count(*) FROM artefacts").fetchone()[0] == 0, "artefacts must start empty"
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == [], "foreign_key_check must be empty"
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok", "integrity_check must be ok"
    triggers = triggers_of(root)
    missing = set(old_triggers) - set(triggers)
    assert not missing, f"migration must keep every existing trigger, lost {sorted(missing)}"
    for name, (table, sql) in old_triggers.items():
        assert triggers[name] == (table, sql), f"trigger {name} must be unchanged by migration"
    assert {"artefacts_no_update", "artefacts_no_delete", "artefacts_no_replace"} <= set(triggers), (
        "version 3 must guard artefacts against update, delete and replace"
    )
    after = stored_rows(root, old_rows)
    for table, rows in old_rows.items():
        assert after[table] == rows, f"migration must leave every {table} row byte-equal"


def test_v2_migrates_unchanged_in_time(store_root):
    build_v2_store(store_root, 1000)
    with raw(store_root) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 2, "precondition: a version 2 store"
        statuses = {row[0] for row in conn.execute("SELECT DISTINCT status FROM orders")}
        assert statuses == set(STATUSES), "precondition: orders in every status"
        assert conn.execute("SELECT count(*) FROM orders").fetchone()[0] == 1000
    before = stored_rows(store_root, V2_TABLES)
    assert all(before.values()), "precondition: every version 2 table holds rows"
    old_triggers = triggers_of(store_root)
    assert old_triggers, "precondition: the version 2 store has triggers"

    started = time.monotonic()
    try:
        store = SqliteStore(store_root)
    except FactoryError as exc:
        pytest.fail(f"opening a version 2 store must migrate it to version 4 (FR-016), refused with {exc.code}")
    elapsed = time.monotonic() - started
    store.close()

    assert elapsed < 5, f"migrating 1,000 orders must take under 5 s, took {elapsed:.2f} s"
    assert_complete_v3(store_root, old_triggers, before)


def test_v3_migration_faults_races_and_idempotence(tmp_path):
    ctx = multiprocessing.get_context("spawn")
    for version, build in BUILDERS.items():
        tables = V2_TABLES if version == 2 else V1_TABLES

        # A kill before the migration commits changes nothing.
        root = tmp_path / f"v{version}-killed-before"
        build(root, 20)
        unchanged = whole_store(root, tables)
        [code] = run_children(open_and_die_at, (root, "migrate:before"))
        assert code == CRASH_EXIT_CODE, f"opening a version {version} store must reach migrate:before, exit {code}"
        assert whole_store(root, tables) == unchanged, (
            f"a kill at migrate:before must leave the version {version} store unchanged"
        )

        # A kill once it has committed leaves the whole of version 4.
        root = tmp_path / f"v{version}-killed-after"
        build(root, 20)
        old_triggers, rows = triggers_of(root), stored_rows(root, tables)
        [code] = run_children(open_and_die_at, (root, "migrate:after"))
        assert code == CRASH_EXIT_CODE, f"opening a version {version} store must reach migrate:after, exit {code}"
        assert_complete_v3(root, old_triggers, rows)

        # Two openers of one old file: both succeed, one migrates.
        for attempt in range(3):
            root = tmp_path / f"v{version}-race-{attempt}"
            build(root, 20)
            old_triggers, rows = triggers_of(root), stored_rows(root, tables)
            migrations = tmp_path / f"v{version}-migrations-{attempt}"
            barrier = ctx.Barrier(2)
            codes = run_children(open_after_barrier, *[(root, barrier, migrations)] * 2)
            assert codes == [0, 0], f"both openers of a version {version} store must succeed, exit codes {codes}"
            started = migrations.read_text().splitlines() if migrations.exists() else []
            assert len(started) == 1, f"two concurrent openers must migrate once, migrated {len(started)} times"
            assert_complete_v3(root, old_triggers, rows)

        # Reopening the migrated store runs no migration and changes nothing.
        settled = whole_store(root, V3_TABLES)
        points = []
        SqliteStore(root, fault=points.append).close()
        assert not [p for p in points if p.startswith("migrate:")], (
            f"reopening a version 4 store must run no migration, reached {points}"
        )
        assert whole_store(root, V3_TABLES) == settled, "reopening a version 4 store must change nothing"


def test_backup_before_in_place_upgrade(tmp_path):
    for version, build in BUILDERS.items():
        root = tmp_path / f"v{version}"
        build(root, 20)
        with raw(root) as conn:
            before = list(conn.iterdump())
        backup = root / f"factory.db.v{version}.bak"
        assert not list(root.glob("*.bak")), "precondition: no backup yet"

        SqliteStore(root).close()

        assert sorted(p.name for p in root.glob("*.bak")) == [backup.name], (
            f"upgrading a version {version} store must write exactly {backup.name} (FR-019)"
        )
        mode = stat.S_IMODE(os.stat(backup).st_mode)
        assert mode == 0o600, f"the backup must be mode 0600, got {mode:o}"
        with sqlite3.connect(backup) as saved:
            assert saved.execute("PRAGMA user_version").fetchone()[0] == version, (
                f"the backup must hold the pre-upgrade version {version} store"
            )
            assert list(saved.iterdump()) == before, "the backup must equal the pre-upgrade store in content"
        saved.close()
        contents = backup.read_bytes()

        # A reopen of the now-v4 store writes no further backup and leaves this one alone.
        SqliteStore(root).close()
        assert sorted(p.name for p in root.glob("*.bak")) == [backup.name], "a v4 reopen must write no backup"
        assert backup.read_bytes() == contents, "a v4 reopen must not touch the existing backup"

    fresh = tmp_path / "fresh"
    SqliteStore(fresh).close()
    assert list(fresh.glob("*.bak")) == [], "a fresh store must write no backup"
    SqliteStore(fresh).close()
    assert list(fresh.glob("*.bak")) == [], "reopening a fresh v4 store must write no backup"
