"""Dispatch swarm journey (spec FR-004, SC-002): four spawned processes each dispatch all 20 sealed
orders. Each order ends with one ``dispatched`` event and one launch; every other attempt is refused
with ``ALREADY_DISPATCHED``. The journey ends with the book audit.
"""

import json
import multiprocessing
from collections import Counter

from tests.journeys.test_file_inspection import FIELDS
from tests.support.audit import assert_clean
from tests.support.journey import Journey
from tests.support.procs_swarm import swarm_dispatch

PROCESSES = 4
ORDERS = 20
JOIN_SECONDS = 90
SPAWN = multiprocessing.get_context("spawn")


def _lines(path):
    assert path.exists(), (
        f"FR-004: the swarm process must write its results file {path.name}"
    )
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def test_dispatch_swarm_one_launch_each(tmp_path):
    j = Journey(tmp_path)
    targets = [j.seal(dict(FIELDS)) for _ in range(ORDERS)]
    j.close()

    results = [tmp_path / f"swarm-{n}.jsonl" for n in range(PROCESSES)]
    procs = [
        SPAWN.Process(target=swarm_dispatch, args=(j.root, j.log, targets, path))
        for path in results
    ]
    for proc in procs:
        proc.start()
    for proc in procs:
        proc.join(JOIN_SECONDS)
        if proc.is_alive():
            proc.kill()
            proc.join()
    assert [proc.exitcode for proc in procs] == [0] * PROCESSES, (
        f"FR-004: every swarm process must exit 0, got {[p.exitcode for p in procs]}"
    )

    outcomes = {order_id: Counter() for order_id, _ in targets}
    for path in results:
        lines = _lines(path)
        assert len(lines) == ORDERS, (
            f"FR-004: each process attempts every one of the {ORDERS} orders, got {len(lines)}"
        )
        for line in lines:
            outcomes[line["order_id"]][line["outcome"]] += 1

    launched = 0
    for order_id, _ in targets:
        assert outcomes[order_id] == Counter(
            {"running": 1, "ALREADY_DISPATCHED": PROCESSES - 1}
        ), (
            f"FR-004: one dispatch wins and the other {PROCESSES - 1} get ALREADY_DISPATCHED "
            f"for {order_id}, got {dict(outcomes[order_id])}"
        )
        types = [e["type"] for e in j.core().get_events("operator", order_id)]
        assert types.count("dispatched") == 1, (
            f"FR-004: {order_id} must have exactly one dispatched event, got {types}"
        )
        assert j.launches(order_id) == 1, (
            f"FR-004/SC-002: {order_id} must have exactly one launch"
        )
        launched += j.launches(order_id) == 1
    assert launched == ORDERS, (
        f"FR-004: {launched} of {ORDERS} orders launched exactly once"
    )
    j.close()
    assert_clean(j.root, j.log)
