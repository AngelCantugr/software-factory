"""Two processes racing the same orders leave one approval and one attempt each (FR-006, FR-007, SC-002)."""

import multiprocessing

from software_factory.sqlite_store import SqliteStore
from tests.integration._store_helpers import check_invariants, dispatch_race
from tests.support.raw_db import raw
from tests.support.records import seal

IDS = [f"ord_{n:016x}" for n in range(1, 21)]


def test_two_process_race_leaves_one_attempt_each(tmp_path, store_root):
    with SqliteStore(store_root) as store:
        for order_id in IDS:
            seal(store, order_id)

    ctx = multiprocessing.get_context("spawn")
    procs, outputs = [], []
    for name, order in (("a", IDS), ("b", list(reversed(IDS)))):
        out = tmp_path / f"{name}.txt"
        outputs.append(out)
        procs.append(ctx.Process(target=dispatch_race, args=(store_root, order, 60, str(out))))
    for proc in procs:
        proc.start()
    for proc in procs:
        proc.join(120)
        assert proc.exitcode == 0, "a racing child must finish cleanly"

    outcomes = [line.split() for out in outputs for line in out.read_text().splitlines()]
    assert len(outcomes) == 40
    assert not [o for o in outcomes if "STORE_BUSY" in o], "0 STORE_BUSY at a raised wait_seconds"
    for order_id in IDS:
        results = [o[1] for o in outcomes if o[0] == order_id]
        assert results.count("won") == 1, f"exactly one winner for {order_id}: {results}"
        assert set(results) <= {"won", "conflict", "ALREADY_DISPATCHED"}

    with raw(store_root) as conn:
        for table in ("approvals", "attempts"):
            rows = conn.execute(f"SELECT order_id, count(*) FROM {table} GROUP BY order_id").fetchall()
            assert len(rows) == 20 and all(count == 1 for _, count in rows)
        versions = [v for (v,) in conn.execute("SELECT version FROM orders")]
        assert versions == [3] * 20, "no lost update and no skipped version"
    check_invariants(store_root)
