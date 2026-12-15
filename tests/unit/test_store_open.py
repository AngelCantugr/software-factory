"""Opening and initialising the SQLite store (FR-001, FR-002, FR-003, FR-010, FR-011, FR-019, SC-008)."""

import os
import re
import sqlite3
import stat
import struct
import subprocess
import sys

import pytest

from software_factory.errors import FactoryError, ReasonCode
from software_factory.sqlite_store import APPLICATION_ID, SqliteStore
from tests.support.raw_db import raw

DB = "factory.db"


def mode(path):
    return stat.S_IMODE(os.lstat(path).st_mode)


def refused(code, *args, **kwargs):
    with pytest.raises(FactoryError) as caught:
        SqliteStore(*args, **kwargs)
    assert caught.value.code == code
    return caught.value


def listing(root):
    return sorted(p.name for p in root.iterdir())


def snapshot(root):
    return {p.name: p.read_bytes() for p in root.iterdir() if p.is_file()}


def make_db(root, application_id=0, user_version=0, tables=False, wal=False):
    root.mkdir(mode=0o700, exist_ok=True)
    conn = sqlite3.connect(root / DB, isolation_level=None)
    if tables:
        conn.execute("CREATE TABLE t (x)")
    conn.execute(f"PRAGMA application_id = {application_id}")
    conn.execute(f"PRAGMA user_version = {user_version}")
    if wal:
        conn.execute("PRAGMA journal_mode = WAL")
    conn.close()
    os.chmod(root / DB, 0o600)


def test_new_store_is_owner_only_wal_full_sync(store_root):
    with SqliteStore(store_root) as store:
        conn = store._conn()
        assert mode(store_root / DB) == 0o600
        assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
        assert conn.execute("PRAGMA synchronous").fetchone()[0] == 2  # FULL
        assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
        assert conn.execute("PRAGMA trusted_schema").fetchone()[0] == 0
        assert conn.execute("PRAGMA application_id").fetchone()[0] == APPLICATION_ID
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 3
        if sys.platform == "darwin":
            assert conn.execute("PRAGMA fullfsync").fetchone()[0] == 1
            assert conn.execute("PRAGMA checkpoint_fullfsync").fetchone()[0] == 1


@pytest.mark.parametrize("name", ["factory.db", "factory.db-journal", "factory.db-wal", "factory.db-shm"])
def test_symlinked_paths_refused(store_root, tmp_path, name):
    store_root.mkdir(mode=0o700)
    target = tmp_path / "elsewhere"
    target.write_bytes(b"")
    os.symlink(target, store_root / name)
    before = listing(store_root)
    refused(ReasonCode.UNSAFE_STORE_PATH, store_root)
    assert listing(store_root) == before, "nothing is created"
    assert target.read_bytes() == b""


def test_symlinked_root_refused(tmp_path):
    real = tmp_path / "real"
    real.mkdir(mode=0o700)
    link = tmp_path / "link"
    os.symlink(real, link)
    refused(ReasonCode.UNSAFE_STORE_PATH, link)
    assert listing(real) == []


@pytest.mark.parametrize("name", ["factory.db", "factory.db-wal", "factory.db-shm", "factory.db-journal"])
def test_broad_permissions_refused(store_root, name):
    with SqliteStore(store_root):
        pass
    path = store_root / name
    if not path.exists():
        path.write_bytes(b"")
    os.chmod(path, 0o640)
    before = snapshot(store_root)
    refused(ReasonCode.UNSAFE_STORE_PATH, store_root)
    assert snapshot(store_root) == before, "the file is unchanged"
    assert mode(path) == 0o640


def test_newer_schema_refused_without_side_files(store_root):
    make_db(store_root, application_id=APPLICATION_ID, user_version=4, tables=True)
    before = snapshot(store_root)
    refused(ReasonCode.STORE_SCHEMA_UNSUPPORTED, store_root)
    assert snapshot(store_root) == before
    assert listing(store_root) == ["factory.db"], "no -wal or -shm is created"


def test_corrupt_or_foreign_file_refused(store_root):
    store_root.mkdir(mode=0o700)
    (store_root / DB).write_bytes(b"this is not a database at all" * 10)
    os.chmod(store_root / DB, 0o600)
    before = snapshot(store_root)
    refused(ReasonCode.STORE_CORRUPT, store_root)
    assert snapshot(store_root) == before

    foreign = store_root.parent / "foreign"
    make_db(foreign, application_id=12345, tables=True)
    before = snapshot(foreign)
    refused(ReasonCode.STORE_CORRUPT, foreign)
    assert snapshot(foreign) == before

    zero_ids = store_root.parent / "zero-ids"
    make_db(zero_ids, tables=True)
    before = snapshot(zero_ids)
    refused(ReasonCode.STORE_CORRUPT, zero_ids)
    assert snapshot(zero_ids) == before

    no_tables = store_root.parent / "no-tables"
    make_db(no_tables, application_id=APPLICATION_ID, user_version=1)
    before = snapshot(no_tables)
    refused(ReasonCode.STORE_CORRUPT, no_tables)
    assert snapshot(no_tables) == before


def test_zero_length_and_hot_journal_files_are_initialised(store_root):
    store_root.mkdir(mode=0o700)
    (store_root / DB).write_bytes(b"")
    os.chmod(store_root / DB, 0o600)
    with SqliteStore(store_root) as store:
        assert store.list_order_ids() == []

    # A database whose first transaction was killed after spilling pages: the hot journal rolls
    # it back to empty, and the store initialises it.
    crashed = store_root.parent / "hot"
    crashed.mkdir(mode=0o700)
    child = (
        "import os, sqlite3, sys\n"
        "conn = sqlite3.connect(sys.argv[1], isolation_level=None)\n"
        "conn.execute('PRAGMA cache_size = 1')\n"
        "conn.execute('BEGIN')\n"
        "conn.execute('CREATE TABLE scratch (x)')\n"
        "for _ in range(400):\n"
        "    conn.execute('INSERT INTO scratch VALUES (?)', ('x' * 2000,))\n"
        "os._exit(0)\n"
    )
    subprocess.run([sys.executable, "-I", "-c", child, str(crashed / DB)], check=True)
    assert (crashed / "factory.db-journal").stat().st_size > 0, "precondition: a hot journal"
    os.chmod(crashed / DB, 0o600)
    os.chmod(crashed / "factory.db-journal", 0o600)
    with SqliteStore(crashed) as store:
        assert store.list_order_ids() == []


def test_identity_change_after_connect_refused(store_root):
    store = SqliteStore(store_root)
    store.close()
    path = store_root / DB
    moved = store_root / "moved"
    os.rename(path, moved)
    path.write_bytes(moved.read_bytes())  # same bytes, different inode
    os.chmod(path, 0o600)
    with pytest.raises(FactoryError) as caught:
        store.list_order_ids()  # a new connection re-checks the identity
    assert caught.value.code == ReasonCode.UNSAFE_STORE_PATH


def test_symlinked_root_ancestor_refused(tmp_path):
    """A symlink in any component of the store path is UNSAFE_STORE_PATH (FR-014, R3)."""
    target_a = tmp_path / "target_a"
    target_a.mkdir()
    (tmp_path / "link_a").symlink_to(target_a, target_is_directory=True)
    with pytest.raises(FactoryError) as caught:
        SqliteStore(tmp_path / "link_a" / "nested")  # nested missing beneath the symlink
    assert caught.value.code == ReasonCode.UNSAFE_STORE_PATH
    assert os.listdir(target_a) == [], "nothing may be created in the symlink target"

    target_b = tmp_path / "target_b"
    (target_b / "nested").mkdir(parents=True)
    (tmp_path / "link_b").symlink_to(target_b, target_is_directory=True)
    with pytest.raises(FactoryError) as caught:
        SqliteStore(tmp_path / "link_b" / "nested")  # nested already existing
    assert caught.value.code == ReasonCode.UNSAFE_STORE_PATH
    assert os.listdir(target_b / "nested") == [], "nothing may be created in the symlink target"


def test_directory_swap_after_open_refused(store_root, tmp_path):
    # R3 step 4: a root renamed away and replaced by another store is not followed by SQLite.
    store = SqliteStore(store_root)
    store.close()
    other_root = tmp_path / "other"
    with SqliteStore(other_root):
        pass
    os.rename(store_root, tmp_path / "orig")
    os.rename(other_root, store_root)
    with pytest.raises(FactoryError) as caught:
        store.list_order_ids()
    assert caught.value.code == ReasonCode.UNSAFE_STORE_PATH


def test_symlink_swapped_root_after_open_refused(store_root, tmp_path):
    store = SqliteStore(store_root)
    store.close()
    other_root = tmp_path / "other"
    with SqliteStore(other_root):
        pass
    os.rename(store_root, tmp_path / "orig")
    os.symlink(other_root, store_root)
    with pytest.raises(FactoryError) as caught:
        store.list_order_ids()
    assert caught.value.code == ReasonCode.UNSAFE_STORE_PATH


def test_open_writes_no_event_and_close_checkpoints(store_root):
    with SqliteStore(store_root) as store:
        store.create_order(
            {"order_id": "ord_00000000000000a1", "status": "draft", "created_at": "2026-01-01T00:00:00+00:00"},
            {"type": "created", "actor": "model", "from_status": None, "to_status": "draft",
             "at": "2026-01-01T00:00:00+00:00"},
        )
    assert not (store_root / "factory.db-wal").exists() or (store_root / "factory.db-wal").stat().st_size == 0
    with SqliteStore(store_root) as reopened:
        events = reopened.read_events("ord_00000000000000a1")
        assert [e["seq"] for e in events] == [1], "opening wrote no event"
    with SqliteStore(store_root) as reopened:
        assert len(reopened.read_events("ord_00000000000000a1")) == 1


def test_sqlite_version_floor(store_root, monkeypatch):
    monkeypatch.setattr(sqlite3, "sqlite_version_info", (3, 37, 2))
    refused(ReasonCode.STORE_SCHEMA_UNSUPPORTED, store_root)
    assert not (store_root / DB).exists()


def test_schema_v3_matches_data_model(store_root):
    with SqliteStore(store_root):
        pass
    with raw(store_root) as conn:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        triggers = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='trigger'")}
        version = conn.execute("PRAGMA user_version").fetchone()[0]
        assert version == 3, f"a fresh store must be schema version 3 (FR-019), got {version}"
        assert conn.execute("PRAGMA application_id").fetchone()[0] == APPLICATION_ID
        assert tables == {
            "orders", "requests", "approvals", "attempts", "responses", "events",
            "verifications", "verification_checks", "verify_claims", "artefacts",
        }, "schema version 3 adds exactly the artefacts table to version 2's tables (FR-019)"

        columns, nullable = {}, {}
        for table in ("verifications", "verification_checks", "verify_claims"):
            info = conn.execute(f"PRAGMA table_info({table})").fetchall()
            columns[table] = {row[1] for row in info}
            nullable[table] = {row[1] for row in info if not row[3] and not row[5]}
        assert columns == {
            "verifications": {"order_id", "request_hash", "head_sha", "outcome", "started_at", "finished_at"},
            "verification_checks": {
                "order_id", "seq", "kind", "ref", "outcome", "reason",
                "exit_code", "duration_ms", "found", "needed",
            },
            "verify_claims": {
                "order_id", "token", "holder_pid", "holder_started_at", "claimed_at",
                "command_pgid", "command_started_at",
            },
        }, "the new tables must have the columns of data-model.md"
        may_be_null = {
            "verifications": {"head_sha"},
            "verification_checks": {"ref", "reason", "exit_code", "duration_ms", "found", "needed"},
            "verify_claims": {"holder_started_at", "command_pgid", "command_started_at"},
        }
        for table, names in may_be_null.items():
            assert names <= nullable[table], f"{table} must allow NULL in {sorted(names - nullable[table])}"

        keys = {"verifications": ("order_id",), "verification_checks": ("order_id", "seq"), "verify_claims": ("order_id",)}
        for table, key in keys.items():
            unique = {
                tuple(c[2] for c in conn.execute(f"PRAGMA index_info({index[1]})"))
                for index in conn.execute(f"PRAGMA index_list({table})")
                if index[2]
            }
            assert key in unique, f"{table} must be unique on {key}"

        # Index names are not part of the data model; the indexed table and columns are.
        indexed = {
            (table, tuple(c[2] for c in conn.execute(f"PRAGMA index_info({name})")))
            for name, table in conn.execute(
                "SELECT name, tbl_name FROM sqlite_master WHERE type='index' AND name NOT LIKE 'sqlite_%'"
            ).fetchall()
        }
        assert indexed == {
            ("orders", ("repo", "status")),
            ("orders", ("created_ts",)),
            ("events", ("type", "order_id")),
            ("verifications", ("outcome",)),
            ("verification_checks", ("kind", "reason")),
            ("artefacts", ("kind",)),
        }, "the indexes must be those of 002 and 006 plus artefacts(kind), the rebuilt verification_checks index kept"

        assert {
            "events_no_update", "events_no_delete", "requests_sealed_no_update",
            "approvals_one_per_order", "attempts_one_per_order", "orders_no_delete",
            "orders_verdict_needs_verification", "checks_only_while_running",
            "verifications_no_update", "verifications_no_delete", "verifications_no_replace",
            "verification_checks_no_update", "verification_checks_no_delete",
            "verification_checks_no_replace",
        } <= triggers, "the schema must have the triggers data-model.md names"
        guarded = {
            (table, re.search(r"\b(UPDATE|DELETE|INSERT)\b", sql.split(name, 1)[1]).group(1))
            for name, table, sql in conn.execute(
                "SELECT name, tbl_name, sql FROM sqlite_master WHERE type='trigger'"
            )
        }
        for table in ("verifications", "verification_checks", "artefacts"):
            for operation in ("UPDATE", "DELETE", "INSERT"):
                assert (table, operation) in guarded, f"{table} needs a trigger guarding {operation}"
        assert not {entry for entry in guarded if entry[0] == "verify_claims"}, "verify_claims stays mutable"

        # The artefacts table of data-model.md (FR-019).
        info = conn.execute("PRAGMA table_info(artefacts)").fetchall()
        assert {row[1]: row[2].upper() for row in info} == {
            "order_id": "TEXT", "seq": "INTEGER", "kind": "TEXT", "rel_path": "TEXT",
            "sha256": "TEXT", "bytes": "INTEGER", "saved_at": "TEXT",
        }, "artefacts must have exactly the columns and types of data-model.md"
        primary = [row[1] for row in sorted(info, key=lambda row: row[5]) if row[5]]
        assert primary == ["order_id", "seq"], f"artefacts primary key must be (order_id, seq), got {primary}"
        unique = {
            tuple(c[2] for c in conn.execute(f"PRAGMA index_info({index[1]})"))
            for index in conn.execute("PRAGMA index_list(artefacts)")
            if index[2]
        }
        assert ("order_id", "kind", "rel_path") in unique, "artefacts must be unique on (order_id, kind, rel_path)"
        foreign = [(row[2], row[3], row[4]) for row in conn.execute("PRAGMA foreign_key_list(artefacts)")]
        assert foreign == [("orders", "order_id", "order_id")], f"artefacts.order_id must reference orders, got {foreign}"
        (sql,) = conn.execute("SELECT sql FROM sqlite_master WHERE name='artefacts'").fetchone()
        assert re.search(r"CHECK\s*\(\s*kind\s+IN\s*\(\s*'transcript'\s*\)\s*\)", sql), (
            "artefacts.kind must be limited to 'transcript' by a CHECK"
        )
    with SqliteStore(store_root):
        pass
    with raw(store_root) as conn:
        assert conn.execute("SELECT count(*) FROM sqlite_master WHERE name='orders'").fetchone()[0] == 1


def test_root_0700_and_side_files_owner_only(tmp_path):
    root = tmp_path / "new" / "store"
    old = os.umask(0)
    try:
        with SqliteStore(root) as store:
            store.list_order_ids()
            assert mode(root) == 0o700
            for name in os.listdir(root):
                assert mode(root / name) & 0o077 == 0, f"{name} must be owner-only"
            assert mode(root / DB) == 0o600
    finally:
        os.umask(old)


def test_header_current_without_connecting(store_root):
    """Spike T-header, kept as a regression: the pre-open header read sees what init wrote."""
    with SqliteStore(store_root) as store:
        store.list_order_ids()
        with open(store_root / DB, "rb") as fh:
            header = fh.read(100)
        assert struct.unpack(">I", header[60:64])[0] == 3
        assert struct.unpack(">I", header[68:72])[0] == APPLICATION_ID


def test_foreign_wal_file_is_refused_untouched(store_root):
    """SC-008: a foreign database with no ids but a schema is refused before SQLite opens it."""
    make_db(store_root, tables=True, wal=True)
    keeper = sqlite3.connect(store_root / DB, isolation_level=None)
    keeper.execute("INSERT INTO t VALUES (1)")  # leaves frames in the -wal
    keeper.execute("PRAGMA wal_autocheckpoint = 0")
    before = snapshot(store_root)
    keeper_wal = (store_root / "factory.db-wal").stat().st_size
    refused(ReasonCode.STORE_CORRUPT, store_root)
    assert snapshot(store_root) == before
    assert (store_root / "factory.db-wal").stat().st_size == keeper_wal
    keeper.close()
