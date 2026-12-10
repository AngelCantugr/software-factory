"""What the schema itself refuses about verification results (FR-010, FR-015, SC-009).

The rows are written with a raw connection: the refusals must hold whoever the writer is.
"""

import sqlite3
from datetime import UTC, datetime

import pytest

from software_factory.errors import FactoryError, ReasonCode
from software_factory.sqlite_store import SqliteStore
from tests.support.raw_db import raw
from tests.support.records import (
    HASH,
    NOW,
    ORDER_A,
    ORDER_B,
    dispatch,
    event,
    record,
    seal,
)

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


# -- the verify claim (FR-009) -------------------------------------------------------------

CLAIM_AT = datetime(2026, 1, 1, 13, 5, tzinfo=UTC)  # unlike every time the orders carry


def holder(token, pid=4321, started_at=777):
    return {"token": token, "pid": pid, "started_at": started_at}


def require_operations(store, *names):
    missing = [name for name in names if not hasattr(store, name)]
    assert not missing, f"the store cannot hold a verify claim: it has no {missing}"


def move_order(store, order_id, type_, to_status):
    order = store.read_order(order_id)
    store.commit(
        order_id,
        {**order, "status": to_status},
        event(type_, order["status"], to_status, actor="core"),
        order["version"],
    )


def finished_order(store, order_id):
    """A ``running`` order whose run is recorded as finished: the one a verify may claim."""
    run_order(store, order_id)
    move_order(store, order_id, "run_finished", "running")


def refusal_code(claim, what):
    try:
        claim()
    except FactoryError as refusal:
        return refusal.code
    pytest.fail(f"the store gave a verify claim to {what}")


def test_claim_requires_running_finished_unverified(store, store_root):
    require_operations(store, "claim_verification", "read_claim")
    (
        draft,
        sealed,
        launching,
        unfinished,
        failed,
        cancelled,
        verified,
        ready,
        unknown,
    ) = (f"ord_{n:016x}" for n in range(1, 10))
    store.create_order(record(draft), event())
    seal(store, sealed)
    seal(store, launching)
    dispatch(store, launching)
    run_order(store, unfinished)
    for order_id, status in ((failed, "failed"), (cancelled, "cancelled")):
        finished_order(store, order_id)
        move_order(store, order_id, status, status)
    finished_order(store, verified)
    with raw(store_root) as conn:
        insert_verification(conn, verified)
    finished_order(store, ready)

    refused = {
        draft: "a draft order",
        sealed: "a sealed order",
        launching: "a launching order",
        unfinished: "a running order with no run_finished",
        failed: "a failed order, though its run finished",
        cancelled: "a cancelled order, though its run finished",
        verified: "a running order that already has a verification",
    }
    for order_id, what in refused.items():
        code = refusal_code(
            lambda: store.claim_verification(
                order_id, holder("t-refused"), CLAIM_AT, dead=False
            ),
            what,
        )
        assert code == ReasonCode.INVALID_TRANSITION, f"{what} was refused with {code}"
        assert store.read_claim(order_id) is None, (
            f"the refusal of {what} left a claim behind"
        )

    code = refusal_code(
        lambda: store.claim_verification(
            unknown, holder("t-unknown"), CLAIM_AT, dead=False
        ),
        "an order that does not exist",
    )
    assert code == ReasonCode.ORDER_NOT_FOUND, (
        f"an unknown order id was refused with {code}"
    )

    assert store.read_claim(ready) is None, "an order nobody claimed must have no claim"
    store.claim_verification(ready, holder("t-ready"), CLAIM_AT, dead=False)
    claim = store.read_claim(ready)
    assert claim is not None, "claiming a finished running order must store a claim"
    stored = (claim["token"], claim["holder_pid"], claim["holder_started_at"])
    assert stored == ("t-ready", 4321, 777), (
        "the claim must record the token and holder given"
    )
    claimed_at = datetime.fromisoformat(claim["claimed_at"])
    assert claimed_at == CLAIM_AT, (
        "the claim must record the time the caller passed as now"
    )
    group = (claim["command_pgid"], claim["command_started_at"])
    assert group == (None, None), (
        "a new claim has no command group before a command runs"
    )


def test_claim_in_progress_and_takeover(store):
    require_operations(store, "claim_verification", "read_claim")
    finished_order(store, ORDER_A)
    store.claim_verification(ORDER_A, holder("token-first"), CLAIM_AT, dead=False)
    read = store.read_claim(ORDER_A)  # the row both later claimants judge

    def claim(token, pid, dead, dead_token):
        store.claim_verification(
            ORDER_A,
            holder(token, pid=pid, started_at=pid + 1),
            CLAIM_AT.replace(minute=pid % 60),
            dead=dead,
            dead_token=dead_token,
        )

    for dead_token in (None, read["token"]):
        code = refusal_code(
            lambda: claim("token-early", 1111, False, dead_token),
            "a second claimant that did not find the holder dead",
        )
        assert code == ReasonCode.VERIFY_IN_PROGRESS, (
            f"a claim over a live one was refused with {code}"
        )
        assert store.read_claim(ORDER_A) == read, (
            "a refused claimant must leave the claim as it was"
        )

    claim("token-second", 2222, True, read["token"])
    taken = store.read_claim(ORDER_A)
    stored = (taken["token"], taken["holder_pid"], taken["holder_started_at"])
    assert stored == ("token-second", 2222, 2223), (
        "a dead claim whose token still matches must be replaced by the new holder"
    )
    assert datetime.fromisoformat(taken["claimed_at"]) == CLAIM_AT.replace(minute=2), (
        "a takeover must record its own claim time"
    )

    code = refusal_code(
        lambda: claim("token-late", 3333, True, read["token"]),
        "a claimant whose dead row was already replaced",
    )
    assert code == ReasonCode.VERIFY_IN_PROGRESS, (
        f"a takeover of a changed row was refused with {code}"
    )
    assert store.read_claim(ORDER_A) == taken, (
        "dead=True for a row that changed since the read must not replace the claim"
    )


def test_claim_group_and_release_by_token(store):
    require_operations(
        store,
        "claim_verification",
        "read_claim",
        "record_command_group",
        "release_claim",
    )
    finished_order(store, ORDER_A)
    finished_order(store, ORDER_B)
    store.claim_verification(ORDER_A, holder("token-a"), CLAIM_AT, dead=False)
    store.claim_verification(ORDER_B, holder("token-b", pid=8765), CLAIM_AT, dead=False)
    first, other = store.read_claim(ORDER_A), store.read_claim(ORDER_B)

    store.record_command_group(ORDER_A, "token-b", 5555, 888)
    assert store.read_claim(ORDER_A) == first, (
        "another token must not set the command group"
    )
    assert store.read_claim(ORDER_B) == other, (
        "a token must not reach another order's claim"
    )

    store.record_command_group(ORDER_A, "token-a", 5555, 888)
    claim = store.read_claim(ORDER_A)
    group = (claim["command_pgid"], claim["command_started_at"])
    assert group == (5555, 888), "the claim's own token must set its command group"
    for column in ("token", "holder_pid", "holder_started_at", "claimed_at"):
        assert claim[column] == first[column], (
            f"recording a command group changed {column}"
        )
    assert store.read_claim(ORDER_B) == other, (
        "a command group belongs to one claim only"
    )

    store.release_claim(ORDER_A, "token-b")
    assert store.read_claim(ORDER_A) == claim, (
        "another token must not release the claim"
    )
    assert store.read_claim(ORDER_B) == other, (
        "a release must not reach another order's claim"
    )

    store.release_claim(ORDER_A, "token-a")
    assert store.read_claim(ORDER_A) is None, "the claim's own token must release it"
    assert store.read_claim(ORDER_B) == other, (
        "a release must delete one order's claim only"
    )
