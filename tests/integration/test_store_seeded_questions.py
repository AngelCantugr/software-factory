"""A seeded store of known shape answers every question exactly (SC-007)."""

import io
import json

from software_factory.core import OrderCore
from software_factory.sqlite_store import SqliteStore
from tests.support.raw_db import delete_approval, plant_event, set_approval_hash
from tests.support.records import HASH, dispatch, event, record

REPOS = ["repo-a", "repo-b"]
DAY = "2026-12-0{day}T10:00:00+00:00"


def order_id(n):
    return f"ord_{n:016x}"


def seed_thirty(store):
    """30 orders: 10 draft, 10 sealed, 10 dispatched, over three days and two repos."""
    for n in range(1, 31):
        created = DAY.format(day=1 + n % 3)
        oid = order_id(n)
        store.create_order(
            record(oid, repo=REPOS[n % 2], created_at=created, updated_at=created), event(at=created)
        )
        if n % 3 != 1:  # 20 orders are sealed
            order = store.read_order(oid)
            store.commit(
                oid, {**order, "status": "sealed", "draft": None}, event("sealed", "draft", "sealed", at=created),
                1, request={"order_id": oid, "request_hash": HASH},
            )
        if n % 3 == 0:  # 10 of them dispatched
            dispatch(store, oid)


def test_seeded_store_known_answers(store_root):
    with SqliteStore(store_root) as store:
        seed_thirty(store)

        dispatched = [order_id(n) for n in range(1, 31) if n % 3 == 0]
        assert len(dispatched) == 10
        assert store.unapproved_dispatches() == [] and store.repeated_dispatches() == []

        delete_approval(store_root, dispatched[0])
        set_approval_hash(store_root, dispatched[1], "sha256:" + "00" * 32)
        plant_event(store_root, dispatched[2], version=9, request_hash="sha256:" + "11" * 32,
                    approval_source="operator_signal")
        plant_event(store_root, dispatched[3], version=9, request_hash=HASH, approval_source="operator_signal")

        assert store.unapproved_dispatches() == sorted(dispatched[:3])
        assert store.repeated_dispatches() == sorted([dispatched[2], dispatched[3]])

        assert store.count_by_status()["draft"] == 10
        assert store.count_by_status()["sealed"] == 10
        assert store.count_by_status()["launching"] == 10
        start, end = "2026-12-01T00:00:00+00:00", "2026-12-04T00:00:00+00:00"
        assert store.count_created(start, end) == 30
        assert store.count_created(start, end, repo="repo-a") == 15
        assert store.count_created("2026-12-02T00:00:00+00:00", "2026-12-03T00:00:00+00:00") == 10
        per_day = sum(store.count_created(f"2026-12-0{d}T00:00:00+00:00", f"2026-12-0{d + 1}T00:00:00+00:00") for d in (1, 2, 3))
        assert per_day == 30

        for oid in store.list_order_ids():
            out = io.StringIO()
            store.export_events(out, oid)
            assert [json.loads(line) for line in out.getvalue().splitlines()] == store.read_events(oid)


def test_core_get_events_equals_the_exported_history(store_root):
    # SC-007, core part: what the core reports for an order is the store's exported history.
    with SqliteStore(store_root) as store:
        seed_thirty(store)
    core = OrderCore(store_root, {})
    with SqliteStore(store_root) as store:
        for oid in store.list_order_ids():
            out = io.StringIO()
            store.export_events(out, oid)
            exported = [json.loads(line) for line in out.getvalue().splitlines()]
            assert core.get_events("operator", oid) == exported, f"history of {oid} differs"
