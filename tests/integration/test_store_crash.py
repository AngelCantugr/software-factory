"""Killing the process around every write leaves the store consistent (FR-002, FR-003, SC-001).

A spawn child runs one operation and ends with ``os._exit`` at a named point; the parent reopens
the store and checks the invariants. A process kill does not model power loss: ``synchronous=FULL``
is reviewed in code and its pragma is read back in test_store_open.
"""

import multiprocessing

import pytest

from software_factory.sqlite_store import SqliteStore
from tests.integration._store_helpers import (
    CRASH,
    check_invariants,
    open_only,
    run_operation,
)
from tests.support.records import (
    MARKER,
    ORDER_A,
    ORDER_B,
    dispatch,
    event,
    record,
    seal,
)


def run_child(target, args):
    proc = multiprocessing.get_context("spawn").Process(target=target, args=args)
    proc.start()
    try:
        proc.join(60)
        assert not proc.is_alive(), "crash child did not finish within 60s"
    finally:
        if proc.is_alive():
            proc.kill()
            proc.join()
    return proc.exitcode


def event_count(store_root):
    with SqliteStore(store_root) as store:
        return {oid: len(store.read_events(oid)) for oid in store.list_order_ids()}


@pytest.mark.parametrize("point", ["before", "after"])
def test_kill_around_create_and_commit(store_root, point):
    with SqliteStore(store_root) as store:
        store.create_order(record(), event())
    base = event_count(store_root)

    assert run_child(run_operation, (store_root, "create_order", f"create_order:{point}")) == CRASH
    check_invariants(store_root)
    created = event_count(store_root)
    assert created.get("ord_00000000000000c3", 0) == (1 if point == "after" else 0), (
        "the new order and its event are both there or both absent"
    )
    assert created[ORDER_A] == base[ORDER_A]

    assert run_child(run_operation, (store_root, "commit", f"commit:{point}")) == CRASH
    check_invariants(store_root)
    with SqliteStore(store_root) as store:
        order = store.read_order(ORDER_A)
        events = store.read_events(ORDER_A)
        assert (order["status"], len(events)) == (
            ("sealed", 2) if point == "after" else ("draft", 1)
        ), "the order change, its event and its request land together or not at all"
        assert (store.read_events(ORDER_A) == events), "reopening writes no event"


@pytest.mark.parametrize("point", ["before", "after"])
def test_kill_around_event_only_append(store_root, point):
    with SqliteStore(store_root) as store:
        seal(store)
        dispatch(store)
        store.append_event(ORDER_A, event("resolution_inconclusive", "launching", "launching", actor="core"), 3)
    before = event_count(store_root)[ORDER_A]
    assert run_child(run_operation, (store_root, "append_event", f"append_event:{point}")) == CRASH
    check_invariants(store_root)
    assert event_count(store_root)[ORDER_A] == before + (1 if point == "after" else 0)
    with SqliteStore(store_root) as store:
        assert store.read_events(ORDER_A)[-1]["type"] == (
            "dispatch_refused" if point == "after" else "resolution_inconclusive"
        )


@pytest.mark.parametrize("point", ["before", "after"])
def test_kill_around_clear_marker(store_root, point):
    with SqliteStore(store_root) as store:
        seal(store)
        dispatch(store)
    assert run_child(run_operation, (store_root, "clear_marker", f"clear_marker:{point}")) == CRASH
    check_invariants(store_root)
    with SqliteStore(store_root) as store:
        marker = store.read_order(ORDER_A)["launch_attempt"]
        assert marker == (None if point == "after" else MARKER), "set or cleared, never torn"
        assert len(store.read_events(ORDER_A)) == 3


@pytest.mark.parametrize("point", ["init:before", "init:after"])
def test_kill_during_initialisation(store_root, point):
    assert run_child(open_only, (store_root, point)) == CRASH
    with SqliteStore(store_root) as store:
        assert store.list_order_ids() == []
        store.create_order(record(ORDER_B), event())
    check_invariants(store_root)
