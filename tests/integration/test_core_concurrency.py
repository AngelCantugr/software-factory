"""SC-002 through the core: 100 racing dispatches over 20 orders from 2 processes give each order
one launch, one approval and no STORE_BUSY, and the launch log joins the dispatched events by hash
(FR-007, FR-008)."""

import json
import multiprocessing

from software_factory.core import OrderCore
from software_factory.errors import FactoryError
from software_factory.sqlite_store import SqliteStore
from tests.fakes.runner import FakeRunner
from tests.integration._store_helpers import check_invariants
from tests.support.raw_db import raw
from tests.unit.test_core_store import FIELDS

ORDERS = 20
PER_PROCESS = 50  # 2 processes x 50 = 100 dispatches, 5 per order


def dispatch_many(store_root, log_path, targets, results_path):
    """Child target: dispatch each (order id, hash); one outcome line per call."""
    core = OrderCore(
        store_root, {"stub": FakeRunner(log_path)}, store_options={"wait_seconds": 60}
    )
    lines = []
    for order_id, request_hash in targets:
        try:
            core.dispatch("operator", order_id, {"request_hash": request_hash, "source": "operator_signal"})
            lines.append(f"{order_id} ok")
        except FactoryError as err:
            lines.append(f"{order_id} {err.code}")
    with open(results_path, "w", encoding="utf-8") as out:
        out.write("\n".join(lines))


def test_hundred_racing_dispatches_one_launch_each(tmp_path, store_root):
    log_path = tmp_path / "runner-calls.jsonl"
    setup = OrderCore(store_root, {"stub": FakeRunner(log_path)})
    orders = []
    for _ in range(ORDERS):
        order_id = setup.create_order("model", dict(FIELDS))
        orders.append((order_id, setup.seal_order("operator", order_id)))

    forward = [orders[i % ORDERS] for i in range(PER_PROCESS)]
    backward = [orders[-1 - i % ORDERS] for i in range(PER_PROCESS)]
    ctx = multiprocessing.get_context("spawn")
    procs, outputs = [], []
    for name, targets in (("a", forward), ("b", backward)):
        out = tmp_path / f"{name}.txt"
        outputs.append(out)
        procs.append(
            ctx.Process(target=dispatch_many, args=(store_root, log_path, targets, str(out)))
        )
    for proc in procs:
        proc.start()
    for proc in procs:
        proc.join(180)
        assert proc.exitcode == 0, "a racing child must finish cleanly"

    outcomes = [line.split() for out in outputs for line in out.read_text().splitlines()]
    assert len(outcomes) == 100
    assert not [o for o in outcomes if o[1] == "STORE_BUSY"], "0 STORE_BUSY at a raised wait_seconds"
    for order_id, _ in orders:
        results = [o[1] for o in outcomes if o[0] == order_id]
        assert results.count("ok") == 1, f"exactly one dispatch wins {order_id}: {results}"
        assert set(results) <= {"ok", "ALREADY_DISPATCHED"}, results

    records = [json.loads(line) for line in log_path.read_text().splitlines() if line.strip()]
    launches = [r["order_id"] for r in records if r["method"] == "launch"]
    assert sorted(launches) == sorted(order_id for order_id, _ in orders), "one launch per order"

    with SqliteStore(store_root) as store:
        for order_id, sealed_hash in orders:
            dispatched = [e for e in store.read_events(order_id) if e["type"] == "dispatched"]
            assert len(dispatched) == 1, f"one dispatched event for {order_id}"
            assert dispatched[0]["request_hash"] == sealed_hash == store.read_request(order_id)[
                "request_hash"
            ], "the launch joins its dispatched event by hash (SC-002)"
    with raw(store_root) as conn:
        approvals = conn.execute("SELECT order_id, count(*) FROM approvals GROUP BY 1").fetchall()
        assert len(approvals) == ORDERS and all(count == 1 for _, count in approvals)
    check_invariants(store_root)
