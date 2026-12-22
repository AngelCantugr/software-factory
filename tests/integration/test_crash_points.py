"""Crash points 2 and 3 of dispatch, resolved by lookup, never by relaunch (FR-021, FR-010, SC-005).

A spawn child dispatches and ``os._exit``s at the chosen point (the patch lives in the child,
research R10); the parent then confirms the marker's process is dead and resolves with
``launch_grace=0``. Expected end states come from FR-021 and FR-010: after the launch call
(point 3) the launch exists, so lookup finds it and the order is running; before it (point 2)
there is nothing to find, so the order fails. Event shapes are plan-sourced (data-model.md).
"""

import json
import multiprocessing
import os

import pytest

from software_factory.core import OrderCore
from software_factory.sqlite_store import SqliteStore as Store
from tests.fakes.runner import FakeRunner

CRASH_EXIT_CODE = 77
FIELDS = {
    "intent": "Add a health endpoint",
    "brief": "Implement GET /health returning 200.",
    "repo": "example/service",
    "base_sha": "b" * 40,
    "runner_id": "stub",
    "launch_description": {"model": "model-x", "args": ["--fast"]},
    "deliverable_predicate": {
        "branch": "factory/x",
        "min_commits_past_base": 1,
        "verify": [{"cmd": "pytest", "expect": "0"}],
        "tasks": ["T1"],
        "pr": "optional",
        "report_path": "report.md",
    },
    "memories": [],
    "conventions": "",
}


def dispatch_then_crash(store_root, log_path, order_id, request_hash, point):
    """Spawn-child target: dispatch, dying at crash point 2 or 3 of FR-021."""
    runner = FakeRunner(log_path)
    if point == 2:
        # After the launching commit, before the runner call: die before anything is recorded.
        def launch_never_reached(order_id, launch_description):
            os._exit(CRASH_EXIT_CODE)

        runner.launch = launch_never_reached
    else:
        # After the runner call, before the handle is stored: the fake logs the launch, then exits.
        runner.exit_after_launch(CRASH_EXIT_CODE)
    core = OrderCore(store_root, {"stub": runner})
    core.dispatch("operator", order_id, {"request_hash": request_hash, "source": "operator_signal"})


def log_methods(log_path, order_id):
    try:
        with open(log_path, encoding="utf-8") as log:
            records = [json.loads(line) for line in log if line.strip()]
    except FileNotFoundError:
        return []
    return [r["method"] for r in records if r["order_id"] == order_id]


@pytest.mark.parametrize(
    "point, expected_status, expected_launches",
    [(2, "failed", 0), (3, "running", 1)],
)
def test_dead_marker_resolved_by_lookup(
    tmp_path, store_root, fixed_ids, point, expected_status, expected_launches
):
    log_path = tmp_path / "crash-runner-calls.jsonl"
    parent_runner = FakeRunner(log_path)
    setup = OrderCore(store_root, {"stub": parent_runner}, ids=fixed_ids)
    order_id = setup.create_order("model", dict(FIELDS))
    sealed_hash = setup.seal_order("operator", order_id)

    ctx = multiprocessing.get_context("spawn")
    proc = ctx.Process(
        target=dispatch_then_crash,
        args=(str(store_root), str(log_path), order_id, sealed_hash, point),
    )
    proc.start()
    proc.join(60)
    if proc.is_alive():
        proc.kill()
        proc.join()
        raise AssertionError("crash child did not finish within 60s")
    assert proc.exitcode == CRASH_EXIT_CODE, (
        f"child must reach crash point {point} and exit {CRASH_EXIT_CODE}; got {proc.exitcode}"
    )

    store = Store(store_root)
    order = store.read_order(order_id)
    assert order["status"] == "launching", f"crash point {point} leaves the order launching (FR-021)"
    marker = order["launch_attempt"]
    assert marker is not None and marker["pid"] == proc.pid, (
        f"the in-flight marker names the dead dispatcher (pid {proc.pid}), got {marker!r}"
    )
    with pytest.raises(ProcessLookupError):
        os.kill(marker["pid"], 0)  # the marker's process is dead
    assert log_methods(log_path, order_id).count("launch") == expected_launches, (
        f"precondition: the crash left {expected_launches} logged launch(es)"
    )

    # The runner finds a launch exactly when one was made (adapters MUST make a launch findable).
    if expected_launches:
        parent_runner.lookup_returns("handle-recovered")
    resolver = OrderCore(store_root, {"stub": parent_runner}, launch_grace=0)
    result = resolver.resolve("core", order_id)

    assert result == expected_status, (
        f"crash point {point}: resolve returns {expected_status!r} (FR-021, FR-010), got {result!r}"
    )
    order = store.read_order(order_id)
    assert order["status"] == expected_status
    if point == 3:
        assert order["response"]["handle"] == "handle-recovered", "the found handle is stored"
    else:
        assert order["reason"] == "LAUNCH_NOT_FOUND", "no launch found: failed LAUNCH_NOT_FOUND"
    methods = log_methods(log_path, order_id)
    assert methods.count("lookup") == 1, (
        f"resolve calls lookup once for a dead, expired marker (FR-021), log: {methods!r}"
    )
    assert methods.count("launch") == expected_launches, (
        f"recovery never launches again (FR-021, SC-005), log: {methods!r}"
    )


def _die_at(point):
    """A store fault hook that ends the process at the named commit point (research R10)."""

    def fault(name):
        if name == point:
            os._exit(CRASH_EXIT_CODE)

    return fault


def dispatch_crash_at(store_root, log_path, order_id, request_hash, point):
    """Spawn-child target: die at a store fault point of dispatch's first commit."""
    core = OrderCore(
        store_root, {"stub": FakeRunner(log_path)}, store_options={"fault": _die_at(point)}
    )
    core.dispatch("operator", order_id, {"request_hash": request_hash, "source": "operator_signal"})


def run_child(target, args):
    """Run `target` in a spawn child, bounded: joined with a timeout and killed in a finally."""
    proc = multiprocessing.get_context("spawn").Process(target=target, args=args)
    proc.start()
    try:
        proc.join(60)
        assert not proc.is_alive(), "crash child did not finish within 60s"
    finally:
        if proc.is_alive():
            proc.kill()
            proc.join()
    return proc


def test_crash_before_commit(tmp_path, store_root, fixed_ids):
    log_path = tmp_path / "crash1-runner-calls.jsonl"
    parent_runner = FakeRunner(log_path)
    setup = OrderCore(store_root, {"stub": parent_runner}, ids=fixed_ids)
    order_id = setup.create_order("model", dict(FIELDS))
    sealed_hash = setup.seal_order("operator", order_id)

    proc = run_child(
        dispatch_crash_at, (str(store_root), str(log_path), order_id, sealed_hash, "commit:before")
    )
    assert proc.exitcode == CRASH_EXIT_CODE, (
        f"child must reach crash point 1 and exit {CRASH_EXIT_CODE}; got {proc.exitcode}"
    )

    order = Store(store_root).read_order(order_id)
    assert order["status"] == "sealed", f"crash point 1 leaves the order sealed (FR-021), got {order['status']!r}"
    assert order.get("approval") is None, "the attempt is unconsumed: no approval recorded"
    assert order.get("launch_attempt") is None, "no in-flight marker was written"
    assert log_methods(log_path, order_id) == [], "no launch reached the fake's durable log"

    status = OrderCore(store_root, {"stub": parent_runner}).dispatch(
        "operator", order_id, {"request_hash": sealed_hash, "source": "operator_signal"}
    )
    assert status == "running", f"a later dispatch still succeeds, got {status!r}"
    assert log_methods(log_path, order_id) == ["launch"], "exactly one launch after the retry"


def test_dispatched_event_lands_with_the_commit_and_passes_join(tmp_path, store_root, fixed_ids):
    log_path = tmp_path / "crash-event-runner-calls.jsonl"
    parent_runner = FakeRunner(log_path)
    setup = OrderCore(store_root, {"stub": parent_runner}, ids=fixed_ids)
    order_id = setup.create_order("model", dict(FIELDS))
    sealed_hash = setup.seal_order("operator", order_id)

    proc = run_child(
        dispatch_crash_at, (str(store_root), str(log_path), order_id, sealed_hash, "commit:after")
    )
    assert proc.exitcode == CRASH_EXIT_CODE, (
        f"child must exit {CRASH_EXIT_CODE} just after the dispatch commit; got {proc.exitcode}"
    )

    store = Store(store_root)
    order = store.read_order(order_id)
    assert order["status"] == "launching" and order["approval"]["request_hash"] == sealed_hash
    dispatched = [e for e in store.read_events(order_id) if e["type"] == "dispatched"]
    assert len(dispatched) == 1, (
        f"the order and its dispatched event commit together, got {len(dispatched)} events"
    )
    assert dispatched[0]["request_hash"] == store.read_request(order_id)["request_hash"], (
        "dispatched.request_hash equals the sealed request's request_hash (SC-002)"
    )
    assert dispatched[0]["approval_source"] == "operator_signal", (
        "dispatched.approval_source is operator_signal (SC-002)"
    )

    parent_runner.lookup_returns("handle-recovered")
    OrderCore(store_root, {"stub": parent_runner}, launch_grace=0).resolve("core", order_id)

    after = [e for e in store.read_events(order_id) if e["type"] == "dispatched"]
    assert len(after) == 1, "resolving appends no second dispatched event"
    assert log_methods(log_path, order_id).count("launch") == 0, "recovery never launches"
