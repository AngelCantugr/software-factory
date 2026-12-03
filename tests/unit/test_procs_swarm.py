"""The swarm, lock-holder and observer targets (spec FR-004, FR-005, FR-008a; research R6).

Contract pinned here (tests/support/procs_swarm.py). Every target is a top-level spawn-child
function, ends with exit code 0 when it did its job, and writes its result to ``results_path``:

* ``swarm_dispatch(root, log, targets, results_path)``: ``targets`` is a list of
  ``(order_id, request_hash)``. For each target, in order, the process calls ``OrderCore.dispatch``
  once and appends one JSON line ``{"order_id": ..., "outcome": ...}``: ``outcome`` is the returned
  status, or the refusal's reason code (for example ``ALREADY_DISPATCHED``). A refusal never stops
  the process.
* ``swarm_mixed(root, log, script, results_path)``: ``script`` is
  ``{"rounds": N, "ops": [names]}``. Each round creates a fresh order and runs the ops against it in
  listed order (``create``, ``update``, ``seal``, ``dispatch``, ``cancel``, ``resolve``, ``list``). One
  JSON line per op call: ``{"round": r, "op": name, "order_id": id, "outcome": ...}`` with the same
  outcome convention as above. A refusal never stops the process.
* ``hold_lock(root, seconds, ready_path)``: opens ``<root>/factory.db``, ``BEGIN IMMEDIATE``, creates
  ``ready_path``, sleeps ``seconds``, ``ROLLBACK``s and exits 0. Nothing is written to the store.
* ``observe(root, stop_path, results_path, ready_path=None)``: opens ``<root>/factory.db`` read-only, requires
  ``PRAGMA journal_mode`` to be ``wal`` (otherwise the process fails with a non-zero exit code),
  then loops read snapshots (one ``BEGIN`` .. ``ROLLBACK`` reading every order and its events)
  until ``stop_path`` exists, and writes ``{"snapshots": n, "mismatches": [order ids whose status
  differs from the to-status of their last event]}`` as JSON to ``results_path``.
"""

import json
import multiprocessing
import sqlite3
import time

from tests.support.journey import Journey
from tests.support.procs_swarm import hold_lock, observe, swarm_dispatch, swarm_mixed
from tests.unit.test_core_store import FIELDS

SPAWN = multiprocessing.get_context("spawn")


def _run(target, args, timeout=60):
    proc = SPAWN.Process(target=target, args=args)
    proc.start()
    proc.join(timeout)
    if proc.is_alive():
        proc.kill()
        proc.join()
    return proc.exitcode


def _lines(path, requirement):
    assert path.exists(), (
        f"{requirement}: the target must write its results file {path.name}"
    )
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def _sealed(tmp_path, count):
    journey = Journey(tmp_path)
    targets = [journey.seal(dict(FIELDS)) for _ in range(count)]
    journey.close()
    return journey, targets


def test_swarm_dispatch_reports_every_call(tmp_path):
    journey, targets = _sealed(tmp_path, 3)

    # First process: every order is free, so every call is a real dispatch with one launch.
    first = tmp_path / "first.jsonl"
    code = _run(swarm_dispatch, (journey.root, journey.log, targets, first))
    assert code == 0, f"FR-004: the swarm process must exit cleanly with 0, got {code}"
    lines = _lines(first, "FR-004")
    assert [line["order_id"] for line in lines] == [oid for oid, _ in targets], (
        "FR-004: one outcome line per dispatch call, one per target, in target order"
    )
    assert all(line["outcome"] == "running" for line in lines), (
        f"FR-004: a dispatch on a free sealed order reports the returned status 'running', got {lines}"
    )
    for order_id, _ in targets:
        assert journey.launches(order_id) == 1, (
            f"FR-004: order {order_id} must be launched exactly once"
        )

    # Second process over the same orders: every call is refused and reported, none stops the run.
    second = tmp_path / "second.jsonl"
    code = _run(swarm_dispatch, (journey.root, journey.log, targets, second))
    assert code == 0, (
        f"FR-004: refusals must not crash the swarm process, got exit code {code}"
    )
    lines = _lines(second, "FR-004")
    assert len(lines) == len(targets), (
        "FR-004: a refused call still gets its own outcome line"
    )
    assert all(line["outcome"] == "ALREADY_DISPATCHED" for line in lines), (
        f"FR-004: every refused dispatch is reported as ALREADY_DISPATCHED, got {lines}"
    )
    for order_id, _ in targets:
        assert journey.launches(order_id) == 1, (
            f"FR-004: a refused dispatch must not launch again (order {order_id})"
        )


def test_swarm_mixed_runs_its_script(tmp_path):
    journey = Journey(tmp_path / "full")
    journey.core()
    journey.close()
    script = {
        "rounds": 2,
        "ops": ["create", "update", "seal", "dispatch", "resolve", "list"],
    }
    results = tmp_path / "full.jsonl"
    code = _run(swarm_mixed, (journey.root, journey.log, script, results))
    assert code == 0, f"FR-005: the mixed process must exit cleanly with 0, got {code}"
    lines = _lines(results, "FR-005")
    assert [(line["round"], line["op"]) for line in lines] == [
        (r, op) for r in (0, 1) for op in script["ops"]
    ], "FR-005: one outcome line per op call, rounds in order, ops in script order"
    orders = []
    for r in (0, 1):
        ids = {
            line["order_id"]
            for line in lines
            if line["round"] == r and line["op"] != "list"
        }
        assert len(ids) == 1, (
            f"FR-005: round {r} works on the one order it created, got {ids}"
        )
        orders.append(ids.pop())
    assert orders[0] != orders[1], "FR-005: each round creates its own order"

    def outcome(r, op):
        return next(
            line["outcome"] for line in lines if line["round"] == r and line["op"] == op
        )

    for r, order_id in enumerate(orders):
        assert outcome(r, "dispatch") == "running", (
            "FR-005: the dispatch op reports the status it returned"
        )
        assert outcome(r, "resolve") == "INVALID_TRANSITION", (
            "FR-005: resolve on an order that is not launching is reported as INVALID_TRANSITION"
        )
        assert journey.launches(order_id) == 1, (
            f"FR-005: round {r} launches its order exactly once"
        )
        events = journey.core().get_events("operator", order_id)
        assert [e["type"] for e in events][:3] == [
            "created",
            "draft_updated",
            "sealed",
        ], "FR-005: create, update and seal each leave their event in order"
    journey.close()

    # A script that cancels before dispatch: the dispatch refusal is reported, nothing launches.
    cancelled = Journey(tmp_path / "cancelled")
    cancelled.core()
    cancelled.close()

    # An op outside the script vocabulary fails the process instead of being skipped silently.
    typo = Journey(tmp_path / "typo")
    typo.core()
    typo.close()
    results = tmp_path / "typo.jsonl"
    code = _run(
        swarm_mixed,
        (typo.root, typo.log, {"rounds": 1, "ops": ["create", "sael"]}, results),
    )
    assert code != 0, (
        "FR-005: an unknown op name must fail the mixed process, never be skipped"
    )
    script = {"rounds": 1, "ops": ["create", "seal", "cancel", "dispatch"]}
    results = tmp_path / "cancelled.jsonl"
    code = _run(swarm_mixed, (cancelled.root, cancelled.log, script, results))
    assert code == 0, (
        f"FR-005: a refused op must not crash the mixed process, got {code}"
    )
    lines = _lines(results, "FR-005")
    assert [line["op"] for line in lines] == script["ops"], (
        "FR-005: every op is reported, refused or not"
    )
    assert lines[3]["outcome"] != "running", (
        "FR-005: a dispatch after a cancel must be refused"
    )
    assert cancelled.launches(lines[0]["order_id"]) == 0, (
        "FR-005: a cancelled order is never launched"
    )
    assert (
        cancelled.core()._store.read_order(lines[0]["order_id"])["status"]
        == "cancelled"
    ), "FR-005: the cancel op leaves the order cancelled"
    cancelled.close()


def test_hold_lock_holds_and_signals(tmp_path):
    journey = Journey(tmp_path)
    journey.seal(dict(FIELDS))
    before = journey.events_total()
    ready = tmp_path / "ready"
    seconds = 0.8
    proc = SPAWN.Process(target=hold_lock, args=(journey.root, seconds, ready))
    proc.start()
    try:
        deadline = time.monotonic() + 10
        while not ready.exists() and time.monotonic() < deadline:
            time.sleep(0.005)
        assert ready.exists(), "FR-008a: the holder must write its ready file"
        seen = time.monotonic()

        # The ready file means the lock is already held: a second writer is refused right away.
        probe = sqlite3.connect(journey.root / "factory.db", timeout=0)
        try:
            probe.execute("BEGIN IMMEDIATE")
        except sqlite3.OperationalError as error:
            assert "locked" in str(error).lower() or "busy" in str(error).lower()
        else:
            raise AssertionError(
                "FR-008a: once the ready file exists, the holder must hold the write lock"
            )
        finally:
            probe.close()
    finally:
        proc.join(30)
        if proc.is_alive():
            proc.kill()
            proc.join()
    released = time.monotonic()
    assert proc.exitcode == 0, (
        f"FR-008a: the holder must exit cleanly after its hold, got {proc.exitcode}"
    )
    assert released - seen >= seconds - 0.15, (
        f"FR-008a: the lock must be kept for the given {seconds} seconds after ready, "
        f"was held {released - seen:.2f}s past the ready signal"
    )

    # Afterwards the lock is free and the holder wrote nothing.
    free = sqlite3.connect(journey.root / "factory.db", timeout=0)
    try:
        free.execute("BEGIN IMMEDIATE")
        free.execute("ROLLBACK")
    finally:
        free.close()
    assert journey.events_total() == before, (
        "FR-008a: the holder rolls back and leaves the event count unchanged"
    )
    journey.close()


def test_observe_snapshots_in_wal_mode(tmp_path):
    journey = Journey(tmp_path / "wal")
    journey.seal(
        dict(FIELDS)
    )  # the open core is the parent's connection that keeps WAL alive (R6)
    stop = tmp_path / "stop"
    results = tmp_path / "observed.json"
    proc = SPAWN.Process(target=observe, args=(journey.root, stop, results))
    proc.start()
    try:
        for _ in range(3):  # writes while the observer reads
            journey.seal(dict(FIELDS))
            time.sleep(0.1)
    finally:
        stop.touch()
        proc.join(60)
        if proc.is_alive():
            proc.kill()
            proc.join()
    assert proc.exitcode == 0, (
        f"FR-005: the observer must exit cleanly once stopped, got {proc.exitcode}"
    )
    assert results.exists(), "FR-005: the observer must write its snapshot count"
    report = json.loads(results.read_text())
    assert report["snapshots"] >= 1, (
        "FR-005: the observer must take at least 1 snapshot before it stops"
    )
    assert report["mismatches"] == [], (
        f"FR-005: a consistent store never shows a status that differs from its last event: {report}"
    )
    journey.close()

    # A store whose order status differs from its last event is reported by the observer.
    broken = Journey(tmp_path / "broken")
    order_id, _ = broken.seal(dict(FIELDS))
    conn = sqlite3.connect(broken.root / "factory.db")
    conn.execute(
        "UPDATE orders SET status = 'cancelled', version = version + 1 WHERE order_id = ?",
        (order_id,),
    )
    conn.commit()
    conn.close()
    stop = tmp_path / "stop2"
    stop.touch()  # already stopped: the observer still takes at least one snapshot
    results = tmp_path / "observed2.json"
    code = _run(observe, (broken.root, stop, results))
    assert code == 0, (
        f"FR-005: the observer reports mismatches, it does not crash on them, got {code}"
    )
    assert results.exists(), "FR-005: the observer must write its report"
    report = json.loads(results.read_text())
    assert report["snapshots"] >= 1, (
        "FR-005: a stop file that already exists still allows one snapshot"
    )
    assert report["mismatches"] == [order_id], (
        f"FR-005: an order whose status differs from its last event's to-status must be reported: {report}"
    )
    broken.close()

    # Not in WAL mode: the observer refuses to run and writes no snapshot count.
    plain = tmp_path / "plain"
    plain.mkdir()
    db = sqlite3.connect(plain / "factory.db")
    db.execute("PRAGMA journal_mode = DELETE")
    db.execute("CREATE TABLE orders (order_id TEXT, status TEXT)")
    db.execute(
        "CREATE TABLE events (order_id TEXT, seq INTEGER, to_status TEXT)"
    )  # full shape: only the WAL check can fail
    db.commit()
    db.close()
    stop = tmp_path / "stop3"
    stop.touch()
    results = tmp_path / "observed3.json"
    code = _run(observe, (plain, stop, results))
    assert code != 0, (
        "FR-005: the observer must assert journal mode wal and fail on any other mode"
    )
    assert not results.exists(), (
        "FR-005: an observer that failed the wal check reports no snapshot count"
    )


def test_outcome_reports_every_lifecycle_status_as_itself():
    from software_factory.lifecycle import TRANSITIONS
    from tests.support.procs_swarm import _outcome

    statuses = set(TRANSITIONS).union(*TRANSITIONS.values())
    assert {"delivered", "closed", "running"} <= statuses, "setup: the lifecycle names these statuses"
    for status in sorted(statuses):
        assert _outcome(lambda s=status: s) == status, (
            f"FR-004: a call returning the lifecycle status {status!r} must be recorded as that status"
        )


def test_observe_signals_ready_and_reports_event_counts_seen(tmp_path):
    journey = Journey(tmp_path / "ready")
    journey.seal(dict(FIELDS))
    stop = tmp_path / "stop"
    ready = tmp_path / "ready-flag"
    results = tmp_path / "observed.json"
    proc = SPAWN.Process(target=observe, args=(journey.root, stop, results, ready))
    proc.start()
    try:
        deadline = time.monotonic() + 30
        while not ready.exists() and time.monotonic() < deadline:
            time.sleep(0.02)
        assert ready.exists(), "FR-005: the observer must touch ready_path after its first snapshot"
        journey.seal(dict(FIELDS))  # a write after the first snapshot changes the event count
        time.sleep(0.3)
    finally:
        stop.touch()
        proc.join(60)
        if proc.is_alive():
            proc.kill()
            proc.join()
    report = json.loads(results.read_text())
    assert len(report["event_counts"]) >= 2, (
        "FR-005: the report must list every distinct total event count a snapshot saw, so a test can "
        f"prove the observer watched the store change; got {report}"
    )
    journey.close()
