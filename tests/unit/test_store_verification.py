"""What the schema itself refuses about verification results (FR-010, FR-015, SC-009).

The rows are written with a raw connection: the refusals must hold whoever the writer is.
"""

import sqlite3

import pytest

from software_factory.sqlite_store import SqliteStore
from tests.support.raw_db import raw
from tests.support.records import HASH, NOW, ORDER_A, ORDER_B, dispatch, event, seal

RESULT_TABLES = ("verifications", "verification_checks")


@pytest.fixture
def store(store_root):
    with SqliteStore(store_root) as opened:
        yield opened


def run_order(store, order_id=ORDER_A):
    """Take a new order to ``running`` through the store's public operations."""
    seal(store, order_id)
    dispatch(store, order_id)
    order = store.read_order(order_id)
    store.commit(
        order_id,
        {**order, "status": "running", "launch_attempt": None, "response": {"handle": "h", "launched_at": NOW}},
        event("launched", "launching", "running"),
        order["version"],
    )


def require_result_tables(conn):
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    missing = [t for t in RESULT_TABLES if t not in tables]
    assert not missing, f"the store has no {missing} to hold and protect verification results"


def insert_verification(conn, order_id, outcome="delivered"):
    conn.execute(
        "INSERT INTO verifications (order_id, request_hash, head_sha, outcome, started_at, finished_at)"
        " VALUES (?, ?, ?, ?, ?, ?)",
        (order_id, HASH, "a" * 40, outcome, NOW, NOW),
    )


def insert_check(conn, order_id, seq, verb="INSERT"):
    conn.execute(
        f"{verb} INTO verification_checks (order_id, seq, kind, ref, outcome, reason,"
        " exit_code, duration_ms, found, needed)"
        " VALUES (?, ?, 'branch', NULL, 'pass', NULL, NULL, NULL, NULL, NULL)",
        (order_id, seq),
    )


def assert_refused(write, what, token=""):
    """``write()`` must be refused by the schema, naming ``token`` when one is given."""
    try:
        write()
    except sqlite3.IntegrityError as exc:
        assert token in str(exc), f"{what} was refused by {exc}, not with {token}"
        return
    pytest.fail(f"the store accepted {what}")


def result_rows(conn):
    return {t: conn.execute(f"SELECT * FROM {t} ORDER BY 1, 2").fetchall() for t in RESULT_TABLES}


@pytest.mark.parametrize("operation", ["update", "delete", "replace"])
def test_results_are_immutable(store, store_root, operation):
    run_order(store)
    seal(store, ORDER_B)
    with raw(store_root) as conn:
        require_result_tables(conn)
        conn.execute("PRAGMA foreign_keys = ON")  # as on the store's own connections
        assert_refused(lambda: insert_check(conn, ORDER_A, 1), "a check row with no verification row")
        insert_verification(conn, ORDER_A)
        insert_check(conn, ORDER_A, 1)
        before = result_rows(conn)

        writes = {
            "update": {
                "verifications": lambda: conn.execute("UPDATE verifications SET outcome = 'partial'"),
                "verification_checks": lambda: conn.execute("UPDATE verification_checks SET kind = 'pr'"),
            },
            "delete": {
                "verifications": lambda: conn.execute("DELETE FROM verifications"),
                "verification_checks": lambda: conn.execute("DELETE FROM verification_checks"),
            },
            "replace": {
                "verifications": lambda: conn.execute(
                    "INSERT OR REPLACE INTO verifications SELECT * FROM verifications"
                ),
                "verification_checks": lambda: insert_check(conn, ORDER_A, 1, verb="INSERT OR REPLACE"),
            },
        }
        for table, write in writes[operation].items():
            assert_refused(write, f"a {operation} of a stored {table} row", "STORE_IMMUTABLE")
        assert result_rows(conn) == before, "a refused write must leave the results unchanged"

        # ORDER_B is only sealed; its verification exists, so nothing but its status can refuse.
        insert_verification(conn, ORDER_B)
        assert_refused(
            lambda: insert_check(conn, ORDER_B, 1), "a check row for an order that is not running"
        )


@pytest.mark.parametrize("status, other", [("delivered", "partial"), ("partial", "delivered")])
def test_verdict_status_needs_a_matching_verification(store, store_root, status, other):
    run_order(store)
    seal(store, ORDER_B)
    with raw(store_root) as conn:

        def set_status(value):
            conn.execute(
                "UPDATE orders SET status = ?, version = version + 1 WHERE order_id = ?", (value, ORDER_A)
            )

        assert_refused(
            lambda: set_status(status),
            f"an update to {status} with no verification row",
            "STORE_IMMUTABLE",
        )
        require_result_tables(conn)
        insert_verification(conn, ORDER_B, status)
        assert_refused(
            lambda: set_status(status),
            f"an update to {status} backed only by another order's verification",
            "STORE_IMMUTABLE",
        )
        insert_verification(conn, ORDER_A, status)
        assert_refused(
            lambda: set_status(other),
            f"an update to {other} when the verification outcome is {status}",
            "STORE_IMMUTABLE",
        )
        set_status(status)
        stored = conn.execute("SELECT status FROM orders WHERE order_id = ?", (ORDER_A,)).fetchone()[0]
        assert stored == status, f"an update to {status} with a matching verification must be accepted"
