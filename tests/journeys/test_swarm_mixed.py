"""Mixed swarm journeys (spec FR-005, SC-002): ten rounds over four spawned processes, three orders
cancelled before dispatch, three cancel-versus-dispatch races, and an observer that reads the whole
time. Each journey ends with the book audit.
"""

import json
import multiprocessing
import time
from collections import Counter

from software_factory.errors import FactoryError
from tests.fakes.runner import FakeRunner
from tests.journeys.test_file_inspection import FIELDS
from tests.support.audit import assert_clean
from tests.support.journey import Journey
from tests.support.procs_swarm import observe, swarm_dispatch, swarm_mixed

SPAWN = multiprocessing.get_context("spawn")
JOIN_SECONDS = 90
FULL = ["create", "update", "seal", "dispatch", "cancel", "resolve", "list"]
CANCEL_FIRST = ["create", "update", "seal", "cancel", "dispatch", "resolve", "list"]
# 10 rounds over 4 processes: process 0 cancels 3 orders before dispatch, the rest run the full script.
SCRIPTS = (
    {"rounds": 3, "ops": CANCEL_FIRST},
    {"rounds": 3, "ops": FULL},
    {"rounds": 2, "ops": FULL},
    {"rounds": 2, "ops": FULL},
)
RACES = 3
RESOLVE_OUTCOMES = {"INVALID_TRANSITION", "launching"}


def _join(procs):
    for proc in procs:
        proc.join(JOIN_SECONDS)
        if proc.is_alive():
            proc.kill()
            proc.join()
    codes = [proc.exitcode for proc in procs]
    assert all(code == 0 for code in codes), (
        f"FR-005: every spawned process must exit 0, got {codes}"
    )


def _read(path):
    assert path.exists(), f"FR-005: the process must write its results file {path.name}"
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def _run_mixed(j, tmp_path):
    """Run the four mixed processes to completion; return every result line, tagged by process."""
    paths = [tmp_path / f"mixed-{n}.jsonl" for n in range(len(SCRIPTS))]
    procs = [
        SPAWN.Process(target=swarm_mixed, args=(j.root, j.log, script, path))
        for script, path in zip(SCRIPTS, paths, strict=True)
    ]
    for proc in procs:
        proc.start()
    return procs, paths


def _check_mixed(j, paths):
    cancelled_first = 0
    for number, (script, path) in enumerate(zip(SCRIPTS, paths, strict=True)):
        lines = _read(path)
        assert len(lines) == script["rounds"] * len(script["ops"]), (
            f"FR-005: process {number} reports one line per op call, got {len(lines)}"
        )
        by_order = {}
        for line in lines:
            by_order.setdefault(line["order_id"], {})[line["op"]] = line["outcome"]
        for order_id, ops in by_order.items():
            if "dispatch" not in ops:
                continue
            if script["ops"] is CANCEL_FIRST:
                cancelled_first += 1
                assert ops["cancel"] == "cancelled", (
                    f"FR-005: the cancel before dispatch must succeed for {order_id}, got {ops}"
                )
                assert ops["dispatch"] == "ORDER_CANCELLED", (
                    f"FR-005: a dispatch after the cancel must be ORDER_CANCELLED for {order_id}, got {ops}"
                )
                assert j.launches(order_id) == 0, (
                    f"FR-005/SC-002: a cancelled-before-dispatch order {order_id} is never launched"
                )
            else:
                assert ops["dispatch"] == "running", (
                    f"FR-005: a lone dispatch on a sealed order must run, got {ops}"
                )
                assert j.launches(order_id) == 1, (
                    f"FR-005/SC-002: {order_id} must be launched exactly once"
                )
            assert ops["resolve"] in RESOLVE_OUTCOMES, (
                f"FR-005: resolve must be INVALID_TRANSITION or leave launching, got {ops['resolve']} for {order_id}"
            )
            assert FakeRunner(j.log).lookup_count(order_id) == 0, (
                f"FR-005: a refused or inconclusive resolve makes 0 lookups ({order_id})"
            )
    assert cancelled_first == 3, (
        f"FR-005: exactly 3 orders are cancelled before dispatch, got {cancelled_first}"
    )


def _classify(dispatch, cancel, status, launches):
    """The User Story 3 scenario 2 outcome name, or None when the pair is not one of the three."""
    if (dispatch, cancel, status, launches) == (
        "ORDER_CANCELLED",
        "cancelled",
        "cancelled",
        0,
    ):
        return "cancel-first"
    if (dispatch, cancel, status, launches) == (
        "running",
        "INVALID_TRANSITION",
        "running",
        1,
    ):
        return "cancel-while-launching"
    if (dispatch, cancel, status, launches) == ("running", "cancelled", "cancelled", 1):
        return "cancel-after-running"
    return None


def _race(j, tmp_path):
    """Seal ``RACES`` orders, dispatch them from a spawned process while this process cancels them."""
    targets = [j.seal(dict(FIELDS)) for _ in range(RACES)]
    core = j.core()
    results = tmp_path / "race.jsonl"
    proc = SPAWN.Process(target=swarm_dispatch, args=(j.root, j.log, targets, results))
    proc.start()
    cancels = {}
    for index, (order_id, _) in enumerate(targets):
        # Cancel order i as the process finishes order i-1, so each cancel races the next dispatch.
        deadline = time.monotonic() + JOIN_SECONDS
        while (
            index
            and time.monotonic() < deadline
            and (not results.exists() or len(results.read_text().splitlines()) < index)
        ):
            time.sleep(0.001)
        try:
            cancels[order_id] = core.cancel_order("operator", order_id)
        except FactoryError as refusal:
            cancels[order_id] = str(refusal.code.value)
    _join([proc])
    dispatches = {line["order_id"]: line["outcome"] for line in _read(results)}
    for order_id, _ in targets:
        status = core.get_order("operator", order_id)["status"]
        launches = j.launches(order_id)
        outcome = _classify(dispatches[order_id], cancels[order_id], status, launches)
        assert outcome is not None, (
            f"FR-005: the race on {order_id} must end in one of the three outcomes, got "
            f"dispatch={dispatches[order_id]}, cancel={cancels[order_id]}, status={status}, launches={launches}"
        )
        assert launches <= 1, (
            f"FR-005/SC-002: at most 1 launch per order, got {launches}"
        )


def test_mixed_swarm_and_races(tmp_path):
    j = Journey(tmp_path)
    j.core()
    j.close()

    procs, paths = _run_mixed(j, tmp_path)
    try:
        _join(procs)
    finally:
        for proc in procs:
            if proc.is_alive():
                proc.kill()
    _check_mixed(j, paths)
    _race(j, tmp_path)

    launches = Counter()
    for order in j.core().list_orders("operator"):
        launches[order["order_id"]] = j.launches(order["order_id"])
    assert max(launches.values()) <= 1, (
        f"FR-005/SC-002: launches per order are at most 1, got {dict(launches)}"
    )
    j.close()
    assert_clean(j.root, j.log)


def _wait_for(path, seconds=30):
    deadline = time.monotonic() + seconds
    while not path.exists():
        assert time.monotonic() < deadline, f"FR-005: {path.name} never appeared"
        time.sleep(0.02)


def test_observer_sees_consistent_snapshots(tmp_path):
    j = Journey(tmp_path)
    j.core()
    connection = (
        j.store_connection()
    )  # the parent keeps one store connection open (WAL stays on)
    assert connection is not None, (
        "FR-005: the parent must hold a store connection open"
    )
    stop = tmp_path / "stop"
    report_path = tmp_path / "observed.json"
    first_snapshot = tmp_path / "first-snapshot"
    watcher = SPAWN.Process(target=observe, args=(j.root, stop, report_path, first_snapshot))
    watcher.start()
    try:
        _wait_for(first_snapshot)  # the observer is reading before any swarm write begins
        procs, _ = _run_mixed(j, tmp_path)
        _join(procs)
    finally:
        stop.touch()
        watcher.join(JOIN_SECONDS)
        if watcher.is_alive():
            watcher.kill()
            watcher.join()
    assert watcher.exitcode == 0, (
        f"FR-005: the observer must exit 0, got {watcher.exitcode}"
    )
    assert report_path.exists(), "FR-005: the observer must write its report"
    report = json.loads(report_path.read_text())
    assert report["snapshots"] >= 1, (
        f"FR-005: the observer must take at least 1 snapshot, got {report['snapshots']}"
    )
    assert len(report["event_counts"]) >= 2, (
        "FR-005: the observer must see the store change while the swarm writes (two or more distinct "
        f"event counts across its snapshots), got {report['event_counts']}"
    )
    assert report["mismatches"] == [], (
        f"FR-005: no order's status may differ from its last event's to-status: {report}"
    )
    j.close()
    assert_clean(j.root, j.log)
