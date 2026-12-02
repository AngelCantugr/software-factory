"""Resolve: lookup-only recovery of a `launching` order (FR-010, FR-020, FR-021).

Expected values come from the spec (FR-010 outcomes), the contract (`resolve` returns the status:
`running`, `failed` or unchanged) and research R5 (in-flight marker, grace period). Event shapes
for resolve's own commits (type `launched` / `failed`, actor `core`) are plan-sourced from
data-model.md and FR-020. Orders reach `launching` through the public dispatch path with the fake
runner raising on launch; the marker states in the last two tests are seeded with ``Store.commit``.
"""

import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from software_factory.core import OrderCore
from software_factory.errors import FactoryError
from software_factory.store import Store
from tests.fakes.runner import FakeRunner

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
NOW = "2026-01-01T12:00:00+00:00"  # the fixed_clock fixture's instant
TIMEOUT = 30


@pytest.fixture
def runner(tmp_path):
    return FakeRunner(tmp_path / "runner-calls.jsonl")


@pytest.fixture
def core(store_root, runner, fixed_clock, fixed_ids):
    return OrderCore(store_root, {"stub": runner}, clock=fixed_clock, ids=fixed_ids)


@pytest.fixture
def store(store_root, core):
    return Store(store_root)


def make_sealed(core):
    order_id = core.create_order("model", dict(FIELDS))
    return order_id, core.seal_order("operator", order_id)


def make_launching_after_failed_launch(core, runner):
    """A launching order whose in-process launch raised: marker cleared, one launch consumed."""
    order_id, sealed_hash = make_sealed(core)
    runner.raise_on_launch(RuntimeError("boom"))
    with pytest.raises(FactoryError) as err:
        core.dispatch("operator", order_id, {"request_hash": sealed_hash})
    assert err.value.code == "LAUNCH_OUTCOME_UNKNOWN", f"precondition failed: {err.value.code!r}"
    return order_id


def types(events):
    return [e["type"] for e in events]


def test_resolve_found_goes_running(core, store, runner):
    order_id = make_launching_after_failed_launch(core, runner)
    runner.lookup_returns("handle-found-1")
    before = store.read_events(order_id)

    result = core.resolve("core", order_id)

    assert result == "running", f"lookup found the launch: resolve returns 'running', got {result!r}"
    order = store.read_order(order_id)
    assert order["status"] == "running", "a found launch moves the order to running (FR-010)"
    assert order["response"] is not None and order["response"]["handle"] == "handle-found-1", (
        "the handle lookup found is stored in response.handle (FR-010)"
    )
    assert order["launch_attempt"] is None
    assert runner.launch_count(order_id) == 1, "resolve never launches again (FR-010)"
    assert runner.lookup_count(order_id) == 1, "resolve uses lookup exactly once (FR-010)"
    new = store.read_events(order_id)[len(before):]
    assert types(new) == ["launched"], f"exactly one launched event, got {types(new)!r}"
    assert (new[0]["actor"], new[0]["from_status"], new[0]["to_status"]) == (
        "core",
        "launching",
        "running",
    ), "resolve's event carries actor core, launching -> running (FR-020; plan-sourced type)"


def test_resolve_not_found_goes_failed(core, store, runner):
    order_id = make_launching_after_failed_launch(core, runner)
    before = store.read_events(order_id)

    result = core.resolve("core", order_id)

    assert result == "failed", f"lookup found nothing: resolve returns 'failed', got {result!r}"
    order = store.read_order(order_id)
    assert order["status"] == "failed", "no launch found moves the order to failed (FR-010)"
    assert order["reason"] == "LAUNCH_NOT_FOUND", "the failure reason is LAUNCH_NOT_FOUND (FR-010)"
    assert order["response"] is None
    assert runner.launch_count(order_id) == 1, "resolve never launches again (FR-010)"
    assert runner.lookup_count(order_id) == 1
    new = store.read_events(order_id)[len(before):]
    assert types(new) == ["failed"], f"exactly one failed event, got {types(new)!r}"
    assert (new[0]["actor"], new[0]["from_status"], new[0]["to_status"], new[0]["reason"]) == (
        "core",
        "launching",
        "failed",
        "LAUNCH_NOT_FOUND",
    ), "failed event: actor core, launching -> failed, reason LAUNCH_NOT_FOUND (FR-020; plan-sourced)"

    with pytest.raises(FactoryError) as again:
        core.dispatch("operator", order_id, {"request_hash": order_hash(core, store, order_id)})
    assert again.value.code == "ALREADY_DISPATCHED", "a failed order is not dispatched again"
    assert runner.launch_count(order_id) == 1


def order_hash(core, store, order_id):
    return store.read_order(order_id)["approval"]["request_hash"]


def test_lookup_error_is_inconclusive(core, store, runner):
    order_id = make_launching_after_failed_launch(core, runner)
    runner.raise_on_lookup(RuntimeError("SECRET-LOOKUP-MARKER"))
    before_order = store.read_order(order_id)
    before = store.read_events(order_id)

    result = core.resolve("core", order_id)

    assert result == "launching", f"a lookup error leaves the order launching, got {result!r}"
    order = store.read_order(order_id)
    assert order["status"] == "launching", "stays launching on lookup error (FR-010)"
    assert order == before_order, "resolution_inconclusive is event-only: order.json is unchanged"
    new = store.read_events(order_id)[len(before):]
    assert types(new) == ["resolution_inconclusive"], (
        f"exactly one resolution_inconclusive event, got {types(new)!r}"
    )
    assert (new[0]["actor"], new[0]["from_status"], new[0]["to_status"]) == (
        "core",
        "launching",
        "launching",
    ), "inconclusive event carries actor core (FR-020)"
    assert "SECRET-LOOKUP-MARKER" not in repr(new), "runner text is never stored"
    assert runner.launch_count(order_id) == 1, "launch count unchanged (FR-010)"
    assert runner.lookup_count(order_id) == 1


def seed_unlogged_commit(store, order_id):
    record = store.read_order(order_id)
    store.commit(
        order_id,
        record,
        {
            "type": "draft_updated",
            "actor": "operator",
            "reason": None,
            "from_status": record["status"],
            "to_status": record["status"],
        },
    )
    return record["version"] + 1


def test_resolve_wrong_state_and_actor(core, store, runner):
    draft_id = core.create_order("model", dict(FIELDS))
    sealed_id, _ = make_sealed(core)
    running_id, running_hash = make_sealed(core)
    core.dispatch("operator", running_id, {"request_hash": running_hash})
    assert store.read_order(running_id)["status"] == "running", "precondition"

    for label, oid in (("draft", draft_id), ("sealed", sealed_id), ("running", running_id)):
        events_before = store.read_events(oid)
        order_before = store.read_order(oid)
        with pytest.raises(FactoryError) as err:
            core.resolve("core", oid)
        assert err.value.code == "INVALID_TRANSITION", (
            f"resolve on a {label} order is INVALID_TRANSITION (FR-010), got {err.value.code!r}"
        )
        assert store.read_order(oid) == order_before, f"refusal leaves the {label} order unchanged"
        assert store.read_events(oid) == events_before, f"refusal appends no event ({label})"
    assert runner.lookup_count(sealed_id) == 0 and runner.lookup_count(running_id) == 0

    launching_id = make_launching_after_failed_launch(core, runner)
    events_before = store.read_events(launching_id)
    for bad_actor in ("operator", "model", "nobody", None):
        with pytest.raises(FactoryError) as err:
            core.resolve(bad_actor, launching_id)
        assert err.value.code == "INVALID_ACTOR", (
            f"resolve by actor {bad_actor!r} is INVALID_ACTOR (FR-020), got {err.value.code!r}"
        )
    assert store.read_events(launching_id) == events_before, "an actor refusal appends no event"
    assert store.read_order(launching_id)["status"] == "launching"
    assert runner.lookup_count(launching_id) == 0, "a refused actor never reaches lookup"

    # reconcile runs right after taking the lock, on the success path and on the refusal path
    version = seed_unlogged_commit(store, launching_id)
    runner.lookup_returns("handle-after-reconcile")
    core.resolve("core", launching_id)
    events = store.read_events(launching_id)
    new = events[len(events_before):]
    assert types(new) == ["draft_updated", "launched"], (
        f"resolve reconciles first: recovered event, then its own, got {types(new)!r}"
    )
    assert new[0]["recovered"] is True and new[0]["version"] == version
    assert new[0]["actor"] == "operator"

    version = seed_unlogged_commit(store, sealed_id)
    before = store.read_events(sealed_id)
    with pytest.raises(FactoryError) as err:
        core.resolve("core", sealed_id)
    assert err.value.code == "INVALID_TRANSITION"
    new = store.read_events(sealed_id)[len(before):]
    assert types(new) == ["draft_updated"] and new[0]["recovered"] is True, (
        f"a refused resolve still reconciles first (FR-012), got {new!r}"
    )
    assert new[0]["version"] == version


def test_live_marker_makes_resolve_inconclusive(core, store, runner, fixed_clock):
    order_id, sealed_hash = make_sealed(core)
    runner.block_launch()
    runner.lookup_returns("must-not-be-looked-up")
    result = {}

    def dispatcher():
        try:
            result["status"] = core.dispatch("operator", order_id, {"request_hash": sealed_hash})
        except BaseException as exc:  # noqa: BLE001 - surfaced by the assertions below
            result["error"] = exc

    thread = threading.Thread(target=dispatcher, daemon=True)
    try:
        thread.start()
        deadline = time.monotonic() + TIMEOUT
        while runner.launch_count(order_id) < 1 and time.monotonic() < deadline:
            time.sleep(0.01)
        assert runner.launch_count(order_id) == 1, "dispatch never reached the runner"
        assert store.read_order(order_id)["launch_attempt"] is not None, "precondition: marker set"
        fixed_clock.advance(hours=1)  # far past the grace period: only liveness can hold resolve
        before = store.read_events(order_id)

        resolved = core.resolve("core", order_id)

        assert resolved == "launching", (
            f"a live in-flight launch makes resolve inconclusive, got {resolved!r} (FR-021, FR-010)"
        )
        assert store.read_order(order_id)["status"] == "launching"
        new = store.read_events(order_id)[len(before):]
        assert types(new) == ["resolution_inconclusive"], (
            f"exactly one resolution_inconclusive event, got {types(new)!r}"
        )
        assert runner.lookup_count(order_id) == 0, (
            "resolve must not call lookup while the marker's process is alive (FR-021)"
        )
    finally:
        runner.release()
        thread.join(TIMEOUT)
    assert not thread.is_alive(), "the blocked dispatch did not finish after release"
    assert "error" not in result, f"dispatch failed: {result.get('error')!r}"
    assert result["status"] == "running"
    assert runner.launch_count(order_id) == 1


def dead_pid():
    """The pid of a process that has already exited and been reaped."""
    done = subprocess.run(
        [sys.executable, "-c", "import os; print(os.getpid())"],
        capture_output=True,
        text=True,
        timeout=TIMEOUT,
        check=True,
    )
    return int(done.stdout.strip())


def test_dead_but_young_marker_waits_out_grace(core, store, runner, fixed_clock):
    order_id, sealed_hash = make_sealed(core)
    record = store.read_order(order_id)
    store.commit(
        order_id,
        {
            **record,
            "status": "launching",
            "approval": {"source": "operator_signal", "request_hash": sealed_hash, "at": NOW},
            "launch_attempt": {"pid": dead_pid(), "process_token": "tok-dead", "started_at": NOW},
        },
        {
            "type": "dispatched",
            "actor": "operator",
            "reason": None,
            "from_status": "sealed",
            "to_status": "launching",
        },
    )
    store.reconcile(order_id)  # the seeded commit carries its event, as a completed commit does
    runner.lookup_returns("handle-after-grace")

    assert core.resolve("core", order_id) == "launching", (
        "dead process, marker age 0s < 60s grace: inconclusive (FR-021, R5)"
    )
    assert runner.lookup_count(order_id) == 0, "no lookup while the marker is younger than the grace"

    fixed_clock.advance(seconds=59)
    assert core.resolve("core", order_id) == "launching", (
        "dead process, marker age 59s < 60s default grace: still inconclusive (R5)"
    )
    assert runner.lookup_count(order_id) == 0, "no lookup at 59s"
    inconclusive = [e for e in store.read_events(order_id) if e["type"] == "resolution_inconclusive"]
    assert len(inconclusive) == 2, f"one resolution_inconclusive per call, got {len(inconclusive)}"
    assert store.read_order(order_id)["status"] == "launching"

    fixed_clock.advance(seconds=2)  # marker age 61s: past the default 60 second grace
    result = core.resolve("core", order_id)

    assert result == "running", f"past the grace period resolve uses lookup: running, got {result!r}"
    assert runner.lookup_count(order_id) == 1, "lookup is called once the grace period has passed"
    assert store.read_order(order_id)["response"]["handle"] == "handle-after-grace"
    assert runner.launch_count(order_id) == 0, "resolve never launches (FR-010)"


def seed_launching(core, store, marker):
    """A launching order whose in-flight marker is `marker`, seeded with ``Store.commit``."""
    order_id, sealed_hash = make_sealed(core)
    record = store.read_order(order_id)
    store.commit(
        order_id,
        {
            **record,
            "status": "launching",
            "approval": {"source": "operator_signal", "request_hash": sealed_hash, "at": NOW},
            "launch_attempt": marker,
        },
        {
            "type": "dispatched",
            "actor": "operator",
            "reason": None,
            "from_status": "sealed",
            "to_status": "launching",
        },
    )
    store.reconcile(order_id)  # the seeded commit carries its event, as a completed commit does
    return order_id


def test_resolve_clears_the_marker(core, store, runner, fixed_clock):
    found_id = seed_launching(
        core, store, {"pid": dead_pid(), "process_token": "tok-found", "started_at": NOW}
    )
    missing_id = seed_launching(
        core, store, {"pid": dead_pid(), "process_token": "tok-missing", "started_at": NOW}
    )
    assert store.read_order(found_id)["launch_attempt"] is not None, "precondition: marker set"
    assert store.read_order(missing_id)["launch_attempt"] is not None, "precondition: marker set"
    fixed_clock.advance(seconds=61)  # past the default 60 second grace, the process is gone

    runner.lookup_returns("handle-found")
    assert core.resolve("core", found_id) == "running", "precondition: lookup found the launch"
    runner.lookup_returns(None)
    assert core.resolve("core", missing_id) == "failed", "precondition: lookup found nothing"

    for label, oid, status in (("found", found_id, "running"), ("not found", missing_id, "failed")):
        order = store.read_order(oid)
        assert order["status"] == status
        assert order["launch_attempt"] is None, (
            f"resolve that {label} the launch leaves no in-flight marker (FR-010, FR-021)"
        )


def test_order_changed_during_lookup_is_not_overwritten(core, store, runner, fixed_clock):
    order_id = make_launching_after_failed_launch(core, runner)
    fixed_clock.advance(seconds=61)  # past the grace period, so resolve reaches lookup
    runner.lookup_returns("handle-too-late")
    seen = {}
    original_lookup = runner.lookup

    def lookup_while_order_changes(oid):
        record = store.read_order(oid)
        last = {
            "type": "cancelled",
            "actor": "operator",
            "reason": None,
            "from_status": "launching",
            "to_status": "cancelled",
        }
        written = store.commit(oid, {**record, "status": "cancelled", "launch_attempt": None}, last)
        store.append_event(oid, {**last, "version": written["version"], "at": NOW})
        seen["order"] = store.read_order(oid)
        seen["events"] = store.read_events(oid)
        return original_lookup(oid)

    runner.lookup = lookup_while_order_changes

    result = core.resolve("core", order_id)

    assert "order" in seen, "resolve must call lookup"
    assert result == "cancelled", f"resolve returns the current status, got {result!r} (FR-010)"
    assert store.read_order(order_id) == seen["order"], "resolve does not overwrite the changed order"
    assert store.read_order(order_id)["status"] == "cancelled"
    assert store.read_events(order_id) == seen["events"], "resolve appends no event of its own"
    assert runner.lookup_count(order_id) == 1


def test_marker_liveness_pid_and_token(store_root, runner, fixed_clock, fixed_ids):
    core = OrderCore(store_root, {"stub": runner}, clock=fixed_clock, ids=fixed_ids, launch_grace=0)
    store = Store(store_root)

    # (a) this process's own pid with a token no launch here registered: dead, so lookup runs
    own_id = seed_launching(
        core,
        store,
        {"pid": os.getpid(), "process_token": "tok-never-registered", "started_at": NOW},
    )
    runner.lookup_returns("handle-own-pid")

    assert core.resolve("core", own_id) == "running", (
        "an own-pid marker with an unregistered token is dead: resolve uses lookup (FR-021, R5)"
    )
    assert runner.lookup_count(own_id) == 1, "lookup is called once for the dead own-pid marker"

    # (b) a live foreign pid, started_at far past the grace period: still live, no lookup
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(600)"])
    try:
        assert child.pid != os.getpid()
        foreign_id = seed_launching(
            core,
            store,
            {"pid": child.pid, "process_token": "tok-foreign", "started_at": NOW},
        )
        fixed_clock.advance(hours=1)
        before = store.read_events(foreign_id)

        result = core.resolve("core", foreign_id)

        assert result == "launching", f"a live foreign process keeps resolve inconclusive, got {result!r}"
        assert runner.lookup_count(foreign_id) == 0, "no lookup while the foreign pid is alive (FR-021)"
        new = store.read_events(foreign_id)[len(before):]
        assert types(new) == ["resolution_inconclusive"], f"got {types(new)!r}"
        assert store.read_order(foreign_id)["status"] == "launching"
    finally:
        child.kill()
        child.wait(timeout=TIMEOUT)


def proc_start(pid):
    """Process start time in clock ticks: field 22 of /proc/<pid>/stat (Linux)."""
    with open(f"/proc/{pid}/stat") as fh:
        stat = fh.read()
    return int(stat[stat.rindex(")") + 2 :].split()[19])


def test_reused_pid_marker_is_not_alive(store_root, runner, fixed_clock, fixed_ids):
    if not os.path.exists("/proc/self/stat"):
        pytest.skip("process start identity is read from /proc (Linux)")
    core = OrderCore(store_root, {"stub": runner}, clock=fixed_clock, ids=fixed_ids, launch_grace=0)
    store = Store(store_root)
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(600)"])
    try:
        start = proc_start(child.pid)
        runner.lookup_returns("handle-reused-pid")

        # (a) the recorded start time is not this process's: the pid was reused, so the marker
        # is dead and resolve uses lookup instead of staying inconclusive
        reused_id = seed_launching(
            core,
            store,
            {"pid": child.pid, "process_token": "tok-reused", "started_at": NOW, "pid_start": start - 1},
        )
        fixed_clock.advance(hours=1)

        result = core.resolve("core", reused_id)

        assert result == "running", (
            f"a live pid whose start time differs from the marker's is a reused pid, not the "
            f"launcher: resolve must use lookup and return 'running', got {result!r} (FR-021)"
        )
        assert runner.lookup_count(reused_id) == 1, "lookup runs once for the reused-pid marker"

        # (b) the recorded start time matches the live process: still alive, inconclusive
        same_id = seed_launching(
            core,
            store,
            {"pid": child.pid, "process_token": "tok-same", "started_at": NOW, "pid_start": start},
        )
        fixed_clock.advance(hours=1)

        result = core.resolve("core", same_id)

        assert result == "launching", (
            f"a live pid with a matching start time is the launcher: inconclusive, got {result!r}"
        )
        assert runner.lookup_count(same_id) == 0, "no lookup while the launcher is alive (FR-021)"
    finally:
        child.kill()
        child.wait(timeout=TIMEOUT)


def test_resolve_refuses_a_tampered_request(core, store, runner, fixed_clock):
    # FR-021: resolve chooses the runner from request.json, so an edited request (hash no longer
    # matching) must be refused, not trusted.
    order_id = seed_launching(
        core, store, {"pid": dead_pid(), "process_token": "tok-tamper", "started_at": NOW}
    )
    path = Path(store._root_path) / order_id / "request.json"
    assert path.exists(), "precondition: request.json located"
    path.write_text(path.read_text().replace('"intent": "Add a health endpoint"', '"intent": "x"'))
    fixed_clock.advance(hours=1)

    with pytest.raises(FactoryError) as caught:
        core.resolve("core", order_id)

    assert str(caught.value.code) == "HASH_MISMATCH"
    assert runner.lookup_count(order_id) == 0, "no lookup on a tampered request"
