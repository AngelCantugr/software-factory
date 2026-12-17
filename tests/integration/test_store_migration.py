"""Opening a version 1 store migrates it to version 2, wholly or not at all (006 FR-011, SC-006)."""

import multiprocessing
import os
import sqlite3
import time

import pytest

from software_factory.errors import FactoryError, ReasonCode
from software_factory.sqlite_store import _SCHEMA_V1, APPLICATION_ID, SqliteStore
from tests.integration._crash_helpers import CRASH_EXIT_CODE, _die_at
from tests.support.raw_db import raw

STATUSES = (
    "draft", "sealed", "launching", "running", "delivered",
    "partial", "failed", "cancelled", "landed", "closed",
)
V1_TABLES = ("orders", "requests", "approvals", "attempts", "responses", "events")
NEW_TABLES = ("verifications", "verification_checks", "verify_claims", "artefacts")
AT = "2026-01-01T00:00:00+00:00"


def build_v1_store(root, orders, *, application_id=APPLICATION_ID, user_version=1):
    """A store as version 1 left it: its frozen schema, WAL mode, orders spread over every status."""
    root.mkdir(mode=0o700, parents=True)
    conn = sqlite3.connect(root / "factory.db", isolation_level=None)
    os.chmod(root / "factory.db", 0o600)
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("BEGIN")
    for statement in _SCHEMA_V1:
        conn.execute(statement)
    for n in range(orders):
        add_order(conn, f"ord_{n:016x}", STATUSES[n % len(STATUSES)], n)
    conn.execute(f"PRAGMA application_id = {application_id}")
    conn.execute(f"PRAGMA user_version = {user_version}")
    conn.execute("COMMIT")
    conn.close()


def add_order(conn, order_id, status, n):
    conn.execute(
        "INSERT INTO orders VALUES (?, 'owner/repo', 'draft', 1, ?, ?, ?, ?, NULL)",
        (order_id, AT, 1_767_225_600_000_000 + n, AT, '{"repo": "owner/repo"}'),
    )
    conn.execute(
        "INSERT INTO events VALUES (?, 1, 1, 'created', 'model', NULL, NULL, 'draft', ?, NULL, NULL, NULL)",
        (order_id, AT),
    )
    if status == "draft":
        return
    # The request goes in while the order is still a draft: version 1 refuses it afterwards.
    conn.execute("INSERT INTO requests VALUES (?, ?)", (order_id, f'{{"n": {n}, "text": "é ✓"}}'))
    conn.execute("UPDATE orders SET status = ?, version = 2 WHERE order_id = ?", (status, order_id))
    conn.execute(
        "INSERT INTO events VALUES (?, 2, 2, 'moved', 'operator', NULL, 'draft', ?, ?, 'hash', 'cli', NULL)",
        (order_id, status, AT),
    )
    if status == "sealed":
        return
    conn.execute("INSERT INTO approvals VALUES (?, 'cli', 'hash', ?)", (order_id, AT))
    conn.execute("INSERT INTO attempts VALUES (?, ?, ?)", (order_id, AT, '{"pid": 1}'))
    conn.execute("INSERT INTO responses VALUES (?, ?, ?)", (order_id, f'"handle-{n}"', AT))


def old_rows(root):
    """Every version 1 row with its rowid; ``quote`` keeps each value's storage type and bytes."""
    with raw(root) as conn:
        rows = {}
        for table in V1_TABLES:
            columns = [info[1] for info in conn.execute(f"PRAGMA table_info({table})")]
            quoted = ", ".join(f"quote({column})" for column in columns)
            rows[table] = conn.execute(f"SELECT rowid, {quoted} FROM {table} ORDER BY rowid").fetchall()
        return rows


def whole_store(root):
    """Both header ids, the whole schema and every old row: what "unchanged" means."""
    with raw(root) as conn:
        header = (
            conn.execute("PRAGMA application_id").fetchone()[0],
            conn.execute("PRAGMA user_version").fetchone()[0],
        )
        schema = conn.execute("SELECT type, name, tbl_name, sql FROM sqlite_master ORDER BY name").fetchall()
    return header, schema, old_rows(root)


def assert_complete_v2(root):
    """A migrated store: the version 2 schema of data-model.md plus 007's `artefacts`, new tables empty."""
    with raw(root) as conn:
        version = conn.execute("PRAGMA user_version").fetchone()[0]
        assert version == 3, f"the store must be at schema version 3, got {version}"
        objects = conn.execute("SELECT type, name, tbl_name, sql FROM sqlite_master").fetchall()
        tables = {name for kind, name, _, _ in objects if kind == "table"}
        assert tables == set(V1_TABLES) | set(NEW_TABLES), "migration adds exactly the version 2 and version 3 tables"
        indexed = {
            (table, tuple(c[2] for c in conn.execute(f"PRAGMA index_info({name})")))
            for kind, name, table, sql in objects
            if kind == "index" and sql is not None
        }
        assert {
            ("verifications", ("outcome",)),
            ("verification_checks", ("kind", "reason")),
        } <= indexed, "version 2 must have its two new indexes"
        triggers = {name for kind, name, _, _ in objects if kind == "trigger"}
        assert {"orders_verdict_needs_verification", "checks_only_while_running"} <= triggers, (
            "version 2 must have the verdict and running-only triggers"
        )
        for table in ("verifications", "verification_checks"):
            guards = [sql for kind, _, on, sql in objects if kind == "trigger" and on == table]
            for operation in ("UPDATE", "DELETE", "INSERT"):
                assert any(f"BEFORE {operation} ON {table}" in sql for sql in guards), (
                    f"{table} needs a trigger guarding {operation}"
                )
        for table in NEW_TABLES:
            count = conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
            assert count == 0, f"{table} must be empty after migration, holds {count} rows"


def test_v1_migrates_unchanged_in_time(store_root):
    build_v1_store(store_root, 1000)
    before = old_rows(store_root)
    with raw(store_root) as conn:
        statuses = {row[0] for row in conn.execute("SELECT DISTINCT status FROM orders")}
        assert statuses == set(STATUSES), "precondition: orders in every status"
        assert conn.execute("SELECT count(*) FROM orders").fetchone()[0] == 1000
    assert all(before.values()), "precondition: every version 1 table holds rows"

    started = time.monotonic()
    try:
        store = SqliteStore(store_root)
    except FactoryError as exc:
        pytest.fail(f"opening a version 1 store must migrate it to version 2, refused with {exc.code}")
    elapsed = time.monotonic() - started
    store.close()

    assert elapsed < 5, f"migrating 1,000 orders must take under 5 s, took {elapsed:.2f} s"
    assert_complete_v2(store_root)
    after = old_rows(store_root)
    for table in V1_TABLES:
        assert after[table] == before[table], f"migration must leave every {table} row byte-equal"


def open_and_die_at(root, point):
    SqliteStore(root, fault=_die_at(point)).close()


def open_after_barrier(root, barrier, migrations):
    """Open together with the other child, logging each time this one starts a migration."""

    def fault(name):
        if name == "migrate:before":
            with open(migrations, "a") as log:
                log.write(f"{os.getpid()}\n")
            time.sleep(0.5)  # hold the migration open so the other opener runs into it

    barrier.wait(30)
    SqliteStore(root, fault=fault).close()


def run_children(target, *argument_tuples):
    ctx = multiprocessing.get_context("spawn")
    procs = [ctx.Process(target=target, args=args) for args in argument_tuples]
    try:
        for proc in procs:
            proc.start()
        for proc in procs:
            proc.join(60)
            assert not proc.is_alive(), "child did not finish within 60s"
    finally:
        for proc in procs:
            if proc.is_alive():
                proc.kill()
                proc.join()
    return [proc.exitcode for proc in procs]


def test_migration_faults_and_races(tmp_path):
    # A kill before the migration commits changes nothing.
    root = tmp_path / "killed-before"
    build_v1_store(root, 20)
    unchanged = whole_store(root)
    [code] = run_children(open_and_die_at, (root, "migrate:before"))
    assert code == CRASH_EXIT_CODE, f"opening a version 1 store must reach migrate:before, child exited {code}"
    assert whole_store(root) == unchanged, "a kill at migrate:before must leave the version 1 store unchanged"

    # A kill once it has committed leaves the whole of version 2.
    root = tmp_path / "killed-after"
    build_v1_store(root, 20)
    rows = old_rows(root)
    [code] = run_children(open_and_die_at, (root, "migrate:after"))
    assert code == CRASH_EXIT_CODE, f"opening a version 1 store must reach migrate:after, child exited {code}"
    assert_complete_v2(root)
    assert old_rows(root) == rows, "migration must change no existing row"

    # A migration that cannot complete: the name of one version 2 trigger is already taken.
    root = tmp_path / "cannot-complete"
    build_v1_store(root, 20)
    with raw(root) as conn:
        conn.execute(
            "CREATE TRIGGER orders_verdict_needs_verification BEFORE UPDATE ON events BEGIN SELECT 1; END"
        )
    unchanged = whole_store(root)
    with pytest.raises(FactoryError):
        SqliteStore(root)
    assert whole_store(root) == unchanged, "a failed migration must leave the version 1 store unchanged"

    # Two openers of one version 1 file: both succeed, one migrates.
    ctx = multiprocessing.get_context("spawn")
    for attempt in range(3):
        root = tmp_path / f"race-{attempt}"
        build_v1_store(root, 20)
        rows = old_rows(root)
        migrations = tmp_path / f"migrations-{attempt}"
        barrier = ctx.Barrier(2)
        codes = run_children(open_after_barrier, *[(root, barrier, migrations)] * 2)
        assert codes == [0, 0], f"both openers of a version 1 store must succeed, exit codes {codes}"
        started = migrations.read_text().splitlines() if migrations.exists() else []
        assert len(started) == 1, f"two concurrent openers must migrate once, migrated {len(started)} times"
        assert_complete_v2(root)
        assert old_rows(root) == rows, "migration must change no existing row"

    # What is not a version 1 store is still refused, and left as it was.
    for name, header in (
        ("version-0-with-tables", {"user_version": 0}),
        ("no-application-id", {"application_id": 0}),
    ):
        root = tmp_path / name
        build_v1_store(root, 20, **header)
        unchanged = whole_store(root)
        with pytest.raises(FactoryError) as caught:
            SqliteStore(root)
        assert caught.value.code == ReasonCode.STORE_CORRUPT, f"{name} must stay STORE_CORRUPT"
        assert whole_store(root) == unchanged, f"{name} must be left unchanged"
