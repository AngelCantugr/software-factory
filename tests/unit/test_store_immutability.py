"""What the schema itself refuses (FR-004, FR-005, FR-006, SC-003)."""

import sqlite3

import pytest

from software_factory.errors import FactoryError, ReasonCode
from software_factory.sqlite_store import SqliteStore
from tests.support.raw_db import raw, try_replace
from tests.support.records import HASH, NOW, ORDER_A, dispatch, event, record, seal


@pytest.fixture
def store(store_root):
    with SqliteStore(store_root) as opened:
        yield opened


def refused_by_store(code, call):
    with pytest.raises(FactoryError) as caught:
        call()
    assert caught.value.code == code


def test_second_approval_or_attempt_refused(store, store_root):
    seal(store)
    dispatch(store)
    order = store.read_order(ORDER_A)

    other_approval = {"source": "operator_signal", "request_hash": "sha256:" + "cd" * 32, "at": NOW}
    refused_by_store(
        ReasonCode.ALREADY_DISPATCHED,
        lambda: store.commit(ORDER_A, {**order, "approval": other_approval}, event("dispatched", "sealed", "launching"), order["version"]),
    )
    other_marker = {**order["launch_attempt"], "process_token": "second"}
    refused_by_store(
        ReasonCode.ALREADY_DISPATCHED,
        lambda: store.commit(ORDER_A, {**order, "launch_attempt": other_marker}, event("dispatched", "sealed", "launching"), order["version"]),
    )
    assert store.read_order(ORDER_A) == order
    with raw(store_root) as conn:
        # The same refusal comes from the schema when a raw writer tries a second row.
        with pytest.raises(sqlite3.IntegrityError, match="ALREADY_DISPATCHED"):
            conn.execute("INSERT INTO approvals VALUES (?, 's', ?, ?)", (ORDER_A, HASH, NOW))
        with pytest.raises(sqlite3.IntegrityError, match="ALREADY_DISPATCHED"):
            conn.execute("INSERT INTO attempts VALUES (?, ?, NULL)", (ORDER_A, NOW))


def test_response_replaced_only_by_late_handle(store, store_root):
    seal(store)
    dispatch(store)
    order = store.read_order(ORDER_A)
    running = store.commit(
        ORDER_A,
        {**order, "status": "running", "launch_attempt": None, "response": {"handle": "first", "launched_at": NOW}},
        event("launched", "launching", "running"), order["version"],
    )
    replacement = {"handle": "second", "launched_at": NOW}
    refused_by_store(
        ReasonCode.STORE_IMMUTABLE,
        lambda: store.commit(ORDER_A, {**running, "response": replacement}, event("launched", "running", "running"), running["version"]),
    )
    assert store.read_order(ORDER_A)["response"]["handle"] == "first"

    late = store.commit(
        ORDER_A, {**running, "response": replacement}, event("late_handle", "running", "running", actor="core"), running["version"]
    )
    assert late["response"]["handle"] == "second"
    with raw(store_root) as conn:
        extra = conn.execute("SELECT extra FROM events WHERE type='late_handle'").fetchone()[0]
    assert '"earlier_handle": "first"' in extra


def test_event_update_and_delete_refused(store, store_root):
    seal(store)
    before = store.read_events(ORDER_A)
    with raw(store_root) as conn:
        with pytest.raises(sqlite3.IntegrityError, match="STORE_IMMUTABLE"):
            conn.execute("UPDATE events SET type='x' WHERE order_id=?", (ORDER_A,))
        with pytest.raises(sqlite3.IntegrityError, match="STORE_IMMUTABLE"):
            conn.execute("DELETE FROM events WHERE order_id=?", (ORDER_A,))
        with pytest.raises(sqlite3.IntegrityError, match="STORE_IMMUTABLE"):
            conn.execute("DELETE FROM orders WHERE order_id=?", (ORDER_A,))
    assert store.read_events(ORDER_A) == before


def test_replace_route_closed(store, store_root):
    seal(store)
    dispatch(store)
    before = (store.read_events(ORDER_A), store.read_request(ORDER_A), store.read_order(ORDER_A))
    with raw(store_root) as conn:
        for table, values in (
            ("events", {"order_id": ORDER_A, "seq": 1, "version": 1, "type": "x", "actor": "a", "at": NOW}),
            ("requests", {"order_id": ORDER_A, "body": "{}"}),
            ("approvals", {"order_id": ORDER_A, "source": "s", "request_hash": "h", "at": NOW}),
            ("attempts", {"order_id": ORDER_A, "consumed_at": NOW}),
            ("orders", {"order_id": ORDER_A, "status": "draft", "version": 1, "created_at": NOW, "created_ts": 0, "updated_at": NOW}),
        ):
            with pytest.raises(sqlite3.IntegrityError, match="STORE_IMMUTABLE|ALREADY_DISPATCHED"):
                try_replace(conn, table, **values)
    assert (store.read_events(ORDER_A), store.read_request(ORDER_A), store.read_order(ORDER_A)) == before


def test_sealed_request_is_write_once(store, store_root):
    store.create_order(record(), event())
    draft = store.read_order(ORDER_A)
    # A draft's request may be overwritten, by a seal that is then redone.
    with raw(store_root) as conn:
        conn.execute("INSERT INTO requests VALUES (?, '{\"stale\": true}')", (ORDER_A,))
    sealed = store.commit(
        ORDER_A, {**draft, "status": "sealed", "draft": None}, event("sealed", "draft", "sealed"), 1,
        request={"order_id": ORDER_A, "request_hash": HASH},
    )
    assert sealed["status"] == "sealed"
    assert store.read_request(ORDER_A) == {"order_id": ORDER_A, "request_hash": HASH}

    refused_by_store(
        ReasonCode.STORE_IMMUTABLE,
        lambda: store.commit(ORDER_A, {**sealed, "reason": "x"}, event("cancelled", "sealed", "sealed"), sealed["version"], request={"other": 1}),
    )
    with raw(store_root) as conn:
        with pytest.raises(sqlite3.IntegrityError, match="STORE_IMMUTABLE"):
            conn.execute("UPDATE requests SET body='{}' WHERE order_id=?", (ORDER_A,))
        with pytest.raises(sqlite3.IntegrityError, match="STORE_IMMUTABLE"):
            conn.execute("DELETE FROM requests WHERE order_id=?", (ORDER_A,))
    assert store.read_request(ORDER_A) == {"order_id": ORDER_A, "request_hash": HASH}
    assert store.read_order(ORDER_A)["version"] == sealed["version"], "the refused commit changed nothing"


@pytest.mark.parametrize("body", ["{not json", "[1, 2]", '"text"', "null", ""])
def test_read_request_tampered_body_refused(store, store_root, body):
    from tests.support.raw_db import set_request_body

    seal(store)
    set_request_body(store_root, ORDER_A, body)
    refused_by_store(ReasonCode.HASH_MISMATCH, lambda: store.read_request(ORDER_A))


def test_sealed_request_survives_status_regression(store, store_root):
    seal(store)
    sealed = store.read_order(ORDER_A)
    with raw(store_root) as conn:
        with pytest.raises(sqlite3.IntegrityError, match="STORE_IMMUTABLE"):
            conn.execute("UPDATE orders SET status='draft', version=version+1 WHERE order_id=?", (ORDER_A,))
    refused_by_store(
        ReasonCode.STORE_IMMUTABLE,
        lambda: store.commit(ORDER_A, {**sealed, "status": "draft"}, event("draft_updated", "sealed", "draft"), sealed["version"]),
    )
    assert store.read_order(ORDER_A) == sealed


def test_a_dispatched_event_consumes_approval_and_attempt_once(store):
    seal(store)
    sealed = store.read_order(ORDER_A)
    dispatched = event("dispatched", "sealed", "launching", request_hash=HASH, approval_source="operator_signal")
    refused_by_store(  # no approval and no marker: nothing would be consumed
        ReasonCode.STORE_IMMUTABLE,
        lambda: store.commit(ORDER_A, {**sealed, "status": "launching"}, dispatched, sealed["version"]),
    )
    refused_by_store(ReasonCode.STORE_IMMUTABLE, lambda: store.append_event(ORDER_A, dispatched, sealed["version"]))
    launching = dispatch(store)
    refused_by_store(  # a second dispatched event, even with the same rows
        ReasonCode.ALREADY_DISPATCHED,
        lambda: store.commit(ORDER_A, {**launching, "launch_attempt": None}, dispatched, launching["version"]),
    )
    assert [e["type"] for e in store.read_events(ORDER_A)].count("dispatched") == 1
