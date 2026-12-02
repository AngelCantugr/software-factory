"""Spawn-child targets and invariants for SqliteStore crash and race tests (research R10)."""

import os
import sqlite3

from software_factory.sqlite_store import SqliteStore
from tests.support.records import (
    HASH,
    MARKER,
    NOW,
    ORDER_A,
    event,
    record,
)

CRASH = 77


def kill_at(point):
    """A fault hook that ends the process at the named point, as a power cut would."""

    def fault(name):
        if name == point:
            os._exit(CRASH)

    return fault


def run_operation(store_root, operation, point):
    """Child target: run one write operation against a prepared store, dying at ``point``."""
    store = SqliteStore(store_root, fault=kill_at(point))
    if operation == "create_order":
        store.create_order(record("ord_00000000000000c3"), event())
    elif operation == "commit":
        order = store.read_order(ORDER_A)
        store.commit(
            ORDER_A, {**order, "status": "sealed", "draft": None}, event("sealed", "draft", "sealed"),
            order["version"], request={"order_id": ORDER_A, "request_hash": HASH},
        )
    elif operation == "append_event":
        order = store.read_order(ORDER_A)
        store.append_event(ORDER_A, event("dispatch_refused", order["status"], order["status"]), order["version"])
    elif operation == "clear_marker":
        store.clear_marker(ORDER_A, store.read_order(ORDER_A)["version"])
    elif operation == "init":
        pass
    store.close()


def open_only(store_root, point):
    """Child target: open (and so initialise) a store, dying at ``point``."""
    SqliteStore(store_root, fault=kill_at(point)).close()


def dispatch_race(store_root, order_ids, wait_seconds, results_path):
    """Child target: try to dispatch every order; record each outcome on its own line."""
    from software_factory.errors import FactoryError, StoreConflict

    store = SqliteStore(store_root, wait_seconds=wait_seconds)
    lines = []
    for order_id in order_ids:
        order = store.read_order(order_id)
        try:
            store.commit(
                order_id,
                {**order, "status": "launching",
                 "approval": {"source": "operator_signal", "request_hash": HASH, "at": NOW},
                 "launch_attempt": {**MARKER, "pid": os.getpid()}},
                event("dispatched", "sealed", "launching", request_hash=HASH, approval_source="operator_signal"),
                order["version"],
            )
            lines.append(f"{order_id} won")
        except StoreConflict:
            lines.append(f"{order_id} conflict")
        except FactoryError as refusal:
            lines.append(f"{order_id} {refusal.code}")
    with open(results_path, "w", encoding="utf-8") as out:
        out.write("\n".join(lines))
    store.close()


def check_invariants(store_root):
    """The SC-001 invariants, read through a raw connection so the store cannot hide a defect."""
    conn = sqlite3.connect(store_root / "factory.db", isolation_level=None)
    try:
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        for order_id, status, version in conn.execute("SELECT order_id, status, version FROM orders").fetchall():
            events = conn.execute(
                "SELECT seq, version, type, from_status, to_status FROM events WHERE order_id=? ORDER BY seq",
                (order_id,),
            ).fetchall()
            assert [e[0] for e in events] == list(range(1, len(events) + 1)), "seq is gap-free"
            assert events[-1][1] == version, "the last event carries the order's version"
            versions = [e[1] for e in events]
            assert versions == sorted(versions), "event versions never go backwards"
            moves = [e for e in events if e[2] == "created" or e[3] != e[4]]
            assert moves[-1][4] == status, "status equals the last status-changing event's to_status"
            marker = conn.execute("SELECT marker FROM attempts WHERE order_id=?", (order_id,)).fetchone()
            approvals = conn.execute("SELECT count(*) FROM approvals WHERE order_id=?", (order_id,)).fetchone()[0]
            dispatched = [e for e in events if e[2] == "dispatched"]
            assert len(dispatched) == approvals <= 1
            assert marker is None or approvals == 1
    finally:
        conn.close()
