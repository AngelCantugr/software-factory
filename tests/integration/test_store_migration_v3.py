"""Schema version 3 admits the `settings` check kind and keeps version 2 frozen (FR-012, FR-019)."""

import re
import sqlite3

import pytest

from software_factory.sqlite_store import _SCHEMA_V2, SqliteStore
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
