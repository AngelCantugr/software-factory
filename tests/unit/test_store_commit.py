"""SqliteStore orders, events and commits (FR-001, FR-002, FR-004, FR-006, FR-007, FR-008, FR-017)."""

import pytest

from software_factory.errors import FactoryError, IdCollision, ReasonCode, StoreConflict
from software_factory.sqlite_store import SqliteStore
from tests.support.raw_db import raw
from tests.support.records import (
    HASH,
    MARKER,
    NOW,
    ORDER_A,
    ORDER_B,
    dispatch,
    event,
    record,
    seal,
)

UNKNOWN = "ord_00000000000000ff"


@pytest.fixture
def store(store_root):
    with SqliteStore(store_root) as opened:
        yield opened


def counts(store_root):
    with raw(store_root) as conn:
        return {
            t: conn.execute(f"SELECT count(*) FROM {t}").fetchone()[0]
            for t in ("orders", "requests", "approvals", "attempts", "responses", "events")
        }


def test_create_and_read_round_trip(store):
    created = store.create_order(record(), event())

    assert created == ORDER_A
    order = store.read_order(ORDER_A)
    assert order == {
        "order_id": ORDER_A, "repo": "repo-a", "status": "draft", "version": 1,
        "created_at": NOW, "updated_at": NOW, "draft": {"intent": "x"}, "approval": None,
        "launch_attempt": None, "response": None, "reason": None,
    }
    assert store.read_events(ORDER_A) == [
        {"order_id": ORDER_A, "seq": 1, "version": 1, "type": "created", "actor": "operator",
         "reason": None, "from_status": None, "to_status": "draft", "at": NOW}
    ]


def test_duplicate_order_id_refused(store, store_root):
    store.create_order(record(), event())
    before = store.read_order(ORDER_A)
    with pytest.raises(IdCollision):
        store.create_order(record(repo="other"), event())
    assert store.read_order(ORDER_A) == before
    assert counts(store_root)["events"] == 1


def test_unknown_order_refused_everywhere(store, store_root):
    before = counts(store_root)
    calls = [
        lambda: store.read_order(UNKNOWN),
        lambda: store.commit(UNKNOWN, record(UNKNOWN), event("sealed"), 1),
        lambda: store.append_event(UNKNOWN, event("dispatch_refused"), 1),
        lambda: store.clear_marker(UNKNOWN, 1),
        lambda: store.read_events(UNKNOWN),
        lambda: store.read_request(UNKNOWN),
        lambda: store.read_order("not-an-id"),
    ]
    for call in calls:
        with pytest.raises(FactoryError) as caught:
            call()
        assert caught.value.code == ReasonCode.ORDER_NOT_FOUND
    assert counts(store_root) == before


def test_read_events_order_and_list_ids(store):
    store.create_order(record(ORDER_B), event())
    store.create_order(record(ORDER_A), event())
    store.commit(ORDER_A, {**store.read_order(ORDER_A), "status": "sealed"}, event("sealed", "draft", "sealed"), 1)
    store.append_event(ORDER_A, event("dispatch_refused", "sealed", "sealed"), 2)

    assert store.list_order_ids() == [ORDER_A, ORDER_B]
    assert [(e["seq"], e["type"]) for e in store.read_events(ORDER_A)] == [
        (1, "created"), (2, "sealed"), (3, "dispatch_refused")
    ]


def test_commit_writes_order_and_event_together(store, store_root):
    store.create_order(record(), event())
    written = store.commit(
        ORDER_A, {**store.read_order(ORDER_A), "status": "sealed", "draft": None},
        event("sealed", "draft", "sealed"), 1,
    )
    assert written["version"] == 2 and written["status"] == "sealed" and written["draft"] is None
    events = store.read_events(ORDER_A)
    assert [(e["seq"], e["version"], e["type"]) for e in events] == [(1, 1, "created"), (2, 2, "sealed")]
    assert "recovered" not in events[1]
    assert store.read_order(ORDER_A) == written


def test_stale_version_conflicts_and_writes_nothing(store, store_root):
    store.create_order(record(), event())
    before = counts(store_root)
    order = store.read_order(ORDER_A)
    with pytest.raises(StoreConflict) as raised:
        store.commit(ORDER_A, {**order, "status": "sealed"}, event("sealed"), 7)
    assert not isinstance(raised.value, FactoryError)
    assert counts(store_root) == before
    assert store.read_order(ORDER_A) == order


def test_append_event_is_event_only_and_version_checked(store):
    store.create_order(record(), event())
    order = store.read_order(ORDER_A)
    with pytest.raises(StoreConflict):
        store.append_event(ORDER_A, event("dispatch_refused", "draft", "draft"), 2)
    assert len(store.read_events(ORDER_A)) == 1

    stored = store.append_event(ORDER_A, event("dispatch_refused", "draft", "draft"), 1)
    assert stored["seq"] == 2 and stored["version"] == 1, "event-only: the current version"
    assert store.read_order(ORDER_A) == order, "no order field changed"


def test_clear_marker_no_event_no_version(store, store_root):
    seal(store)
    dispatch(store)
    before_events = store.read_events(ORDER_A)
    version = store.read_order(ORDER_A)["version"]
    assert store.read_order(ORDER_A)["launch_attempt"] == MARKER

    with pytest.raises(StoreConflict):
        store.clear_marker(ORDER_A, version - 1)
    assert store.read_order(ORDER_A)["launch_attempt"] == MARKER

    assert store.clear_marker(ORDER_A, version) is None
    order = store.read_order(ORDER_A)
    assert order["launch_attempt"] is None and order["version"] == version
    assert store.read_events(ORDER_A) == before_events
    assert counts(store_root)["attempts"] == 1, "the consumed attempt row stays"


def test_side_tables_map_equal_new_and_marker_rules(store, store_root):
    seal(store)
    launching = dispatch(store)
    assert launching["approval"] == {"source": "operator_signal", "request_hash": HASH, "at": NOW}
    assert launching["launch_attempt"] == MARKER

    # An equal approval and marker on a later commit is a no-op.
    order = store.read_order(ORDER_A)
    store.commit(ORDER_A, {**order, "reason": "kept"}, event("launch_outcome_unknown", "launching", "launching"), order["version"])
    assert counts(store_root)["approvals"] == 1 and counts(store_root)["attempts"] == 1

    # The marker is not written by any other event type.
    other = record(ORDER_B)
    store.create_order(other, event())
    fresh = store.read_order(ORDER_B)
    with pytest.raises(FactoryError) as caught:
        store.commit(ORDER_B, {**fresh, "launch_attempt": MARKER}, event("draft_updated", "draft", "draft"), 1)
    assert caught.value.code == ReasonCode.STORE_IMMUTABLE
    assert store.read_order(ORDER_B) == fresh

    # launching, then running (marker cleared with the commit), then cancelled.
    order = store.read_order(ORDER_A)
    running = store.commit(
        ORDER_A,
        {**order, "status": "running", "launch_attempt": None,
         "response": {"handle": "h1", "launched_at": NOW}},
        event("launched", "launching", "running"), order["version"],
    )
    assert running["launch_attempt"] is None and running["response"]["handle"] == "h1"
    cancelled = store.commit(
        ORDER_A, {**running, "status": "cancelled"}, event("cancelled", "running", "cancelled"), running["version"]
    )
    assert cancelled["approval"] == launching["approval"] and cancelled["response"] == running["response"]


def test_marker_fields_round_trip(store):
    seal(store)
    dispatch(store, marker={"pid": 1, "process_token": "t", "started_at": NOW, "pid_start": None})
    assert store.read_order(ORDER_A)["launch_attempt"] == {
        "pid": 1, "process_token": "t", "started_at": NOW, "pid_start": None
    }
