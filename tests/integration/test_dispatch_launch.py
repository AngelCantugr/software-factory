"""Dispatch and launch: the commit, the single runner launch, the in-flight marker, late handles
and reconcile-first (FR-005, FR-007, FR-008, FR-010, FR-012, FR-020, FR-021, SC-005).

Expected values are written out from the spec, the contract and research R4/R5 (plan-sourced where
the spec is silent on field names), never computed by the core. Sealed orders come from the public
create/seal path; "other process raced us during the runner call" states are seeded with
``Store.commit`` from inside a runner hook, which runs while the core holds no lock (R5).
"""

import os

import pytest

from software_factory.core import OrderCore
from software_factory.errors import FactoryError, ReasonCode
from software_factory.sqlite_store import SqliteStore as Store
from tests.fakes.runner import FakeRunner
from tests.support import raw_db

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


class HookRunner(FakeRunner):
    """FakeRunner that notes its calls, runs a hook mid-launch and may force the handle."""

    def __init__(self, log_path):
        super().__init__(log_path)
        self.calls = []
        self.mid_launch_hook = None
        self.forced_handle = None
        self.returned = None

    def launch(self, order_id, launch_description):
        self.calls.append((order_id, launch_description))
        if self.mid_launch_hook is not None:
            self.mid_launch_hook(order_id)
        handle = super().launch(order_id, launch_description)
        if self.forced_handle is not None:
            handle = self.forced_handle
        self.returned = handle
        return handle


@pytest.fixture
def runner(tmp_path):
    return HookRunner(tmp_path / "runner-calls.jsonl")


@pytest.fixture
def core(store_root, runner, fixed_clock, fixed_ids):
    return OrderCore(store_root, {"stub": runner}, clock=fixed_clock, ids=fixed_ids)


@pytest.fixture
def store(store_root, core):
    return Store(store_root)


def make_sealed(core):
    order_id = core.create_order("model", dict(FIELDS))
    return order_id, core.seal_order("operator", order_id)


def dispatch_ignoring_unknown_outcome(core, order_id, request_hash):
    try:
        core.dispatch("operator", order_id, {"request_hash": request_hash, "source": "operator_signal"})
    except FactoryError as err:
        assert err.code == "LAUNCH_OUTCOME_UNKNOWN", f"unexpected refusal {err.code!r}"


def types(events):
    return [e["type"] for e in events]


def test_successful_dispatch(core, store, runner):
    order_id, sealed_hash = make_sealed(core)

    core.dispatch("operator", order_id, {"request_hash": sealed_hash, "source": "operator_signal"})

    order = store.read_order(order_id)
    assert order["status"] == "running", "a returned handle moves the order to running (FR-010)"
    assert order["approval"] == {
        "source": "operator_signal",
        "request_hash": sealed_hash,
        "at": NOW,
    }, "dispatch records the approval: source operator_signal, the hash, the time (FR-007)"
    assert order["response"] is not None and order["response"]["handle"] == runner.returned, (
        "the handle the runner returned is stored in response.handle (FR-010)"
    )
    assert order["launch_attempt"] is None
    assert runner.launch_count(order_id) == 1, "the runner gets exactly one launch (FR-007)"
    sealed_launch = {**FIELDS["launch_description"], "time_limit_seconds": 21600}
    assert runner.calls == [(order_id, sealed_launch)], (
        "the runner receives the sealed launch description (FR-007)"
    )
    events = store.read_events(order_id)
    assert types(events) == ["created", "sealed", "dispatched", "launched"], (
        f"dispatch appends a dispatched then a launched event, got {types(events)!r}"
    )
    dispatched, launched = events[2], events[3]
    assert (dispatched["actor"], dispatched["from_status"], dispatched["to_status"]) == (
        "operator",
        "sealed",
        "launching",
    ), "dispatched is by actor operator, sealed -> launching (FR-020, FR-007)"
    assert (launched["actor"], launched["from_status"], launched["to_status"]) == (
        "operator",
        "launching",
        "running",
    ), "launched is by actor operator, launching -> running (FR-020, FR-010)"

    with pytest.raises(FactoryError) as again:
        core.dispatch("operator", order_id, {"request_hash": sealed_hash, "source": "operator_signal"})
    assert again.value.code == "ALREADY_DISPATCHED", "the attempt is consumed (FR-007, FR-008)"
    assert runner.launch_count(order_id) == 1


def test_in_flight_marker_lifecycle(core, store, runner):
    order_id, sealed_hash = make_sealed(core)
    seen = {}

    def hook(oid):
        seen["order"] = store.read_order(oid)

    runner.mid_launch_hook = hook

    core.dispatch("operator", order_id, {"request_hash": sealed_hash, "source": "operator_signal"})

    assert "order" in seen, "dispatch must call the runner once the order is launching (FR-007)"
    during = seen["order"]
    assert during["status"] == "launching", "the runner is called while the order is launching"
    marker = during["launch_attempt"]
    assert isinstance(marker, dict) and set(marker) == {
        "pid",
        "process_token",
        "started_at",
        "pid_start",
    }, f"the launching commit writes launch_attempt {{pid, process_token, started_at, pid_start}}, got {marker!r}"
    assert marker["pid"] == os.getpid(), "the marker names the dispatching process"
    assert isinstance(marker["process_token"], str) and marker["process_token"]
    assert marker["started_at"] == NOW
    try:
        with open("/proc/self/stat") as stat:
            own_start = int(stat.read().rsplit(")", 1)[1].split()[19])
    except FileNotFoundError:
        own_start = None  # no /proc (macOS): the core records None where unavailable
    assert marker["pid_start"] == own_start, "the marker records the dispatching process start time"
    assert during["response"] is None, "no handle is stored before launch returns"
    after = store.read_order(order_id)
    assert after["launch_attempt"] is None, "storing the handle clears the marker (FR-010, FR-021)"
    assert after["status"] == "running"


def test_launch_exception_leaves_launching(core, store, runner):
    order_id, sealed_hash = make_sealed(core)
    runner.raise_on_launch(RuntimeError("SECRET-MARKER-xyz"))

    dispatch_ignoring_unknown_outcome(core, order_id, sealed_hash)

    order = store.read_order(order_id)
    assert order["status"] == "launching", "an unknown outcome leaves the order launching (FR-010)"
    assert order["launch_attempt"] is None, "the marker is cleared when launch returns or raises"
    assert order["response"] is None
    events = store.read_events(order_id)
    assert types(events) == ["created", "sealed", "dispatched", "launch_outcome_unknown"], (
        f"exactly one launch_outcome_unknown follows dispatched, got {types(events)!r}"
    )
    unknown = events[3]
    assert (unknown["actor"], unknown["from_status"], unknown["to_status"]) == (
        "core",
        "launching",
        "launching",
    )
    assert unknown["reason"] == "LAUNCH_OUTCOME_UNKNOWN"
    assert "SECRET-MARKER-xyz" not in repr(events) + repr(order), "runner text is never stored"

    with pytest.raises(FactoryError) as again:
        core.dispatch("operator", order_id, {"request_hash": sealed_hash, "source": "operator_signal"})
    assert again.value.code == "ALREADY_DISPATCHED", "the attempt stays consumed (FR-010, FR-008)"
    assert runner.launch_count(order_id) == 1, "no relaunch"


def _race(store, order_id, status, response, event_type, to_status):
    """Commit, as another process would while the runner call is in flight (no lock held)."""
    record = store.read_order(order_id)
    from_status = record["status"]
    record["status"] = status
    record["response"] = response
    last = {
        "type": event_type,
        "actor": "core",
        "reason": None,
        "from_status": from_status,
        "to_status": to_status,
    }
    store.commit(order_id, record, {**last, "at": NOW}, record["version"])


def test_same_handle_already_stored_is_noop(core, store, runner):
    order_id, sealed_hash = make_sealed(core)
    runner.forced_handle = "handle-abc"
    seen = {}

    def hook(oid):
        _race(store, oid, "running", {"handle": "handle-abc", "launched_at": NOW}, "launched", "running")
        seen["events"] = store.read_events(oid)
        seen["order"] = store.read_order(oid)

    runner.mid_launch_hook = hook

    core.dispatch("operator", order_id, {"request_hash": sealed_hash, "source": "operator_signal"})

    order = store.read_order(order_id)
    assert "order" in seen, "dispatch must call the runner (FR-007)"
    assert seen["order"]["launch_attempt"] is not None, "precondition: marker still set mid-launch"
    assert order["status"] == "running"
    assert order["response"] == {"handle": "handle-abc", "launched_at": NOW}, (
        "the already stored response is left as it was"
    )
    assert order["launch_attempt"] is None, "the returning dispatch clears the marker (FR-010)"
    assert store.read_events(order_id) == seen["events"], (
        "same handle already stored: the returning dispatch appends no event (FR-010)"
    )
    assert runner.launch_count(order_id) == 1


@pytest.mark.parametrize(
    "status, stored_response",
    [
        ("failed", None),
        ("running", {"handle": "other-handle", "launched_at": NOW}),
    ],
)
def test_late_handle_recorded_without_transition(core, store, runner, status, stored_response):
    order_id, sealed_hash = make_sealed(core)
    runner.forced_handle = "late-handle"
    seen = {}

    def hook(oid):
        _race(store, oid, status, stored_response, status if status == "failed" else "launched", status)
        seen["events"] = store.read_events(oid)

    runner.mid_launch_hook = hook

    core.dispatch("operator", order_id, {"request_hash": sealed_hash, "source": "operator_signal"})

    order = store.read_order(order_id)
    assert order["status"] == status, "a late handle causes no transition (FR-010)"
    assert order["response"] == {"handle": "late-handle", "launched_at": NOW}, (
        "the late handle is stored in response (FR-010)"
    )
    assert order["launch_attempt"] is None
    new = store.read_events(order_id)[len(seen["events"]) :]
    assert types(new) == ["late_handle"], f"exactly one late_handle event, got {types(new)!r}"
    assert new[0]["actor"] == "core", "late_handle carries actor core (FR-010, FR-008)"
    assert (new[0]["from_status"], new[0]["to_status"]) == (status, status)
    assert runner.launch_count(order_id) == 1, "never relaunch (FR-008)"


def test_dispatch_returns_running_status(core):
    order_id, sealed_hash = make_sealed(core)

    result = core.dispatch("operator", order_id, {"request_hash": sealed_hash, "source": "operator_signal"})

    assert result == "running", f"a successful dispatch returns the status 'running', got {result!r}"


def test_unknown_outcome_error_is_clean_and_covers_non_launching(core, store, runner, store_root):
    marker = "SECRET-MARKER-clean-7f3a"
    order_id, sealed_hash = make_sealed(core)
    runner.raise_on_launch(RuntimeError(marker))

    with pytest.raises(FactoryError) as caught:
        core.dispatch("operator", order_id, {"request_hash": sealed_hash, "source": "operator_signal"})

    err = caught.value
    assert err.code == "LAUNCH_OUTCOME_UNKNOWN"
    assert marker not in str(err), "the runner's text is not in str(err)"
    assert marker not in repr(err), "the runner's text is not in repr(err)"
    assert marker not in repr(err.args), "the runner's text is not in err.args"
    assert marker not in raw_db.database_text(store_root), "the runner's text is never stored"
    assert err.__cause__ is None, "the runner's exception is not chained as the cause (R6)"
    assert err.__context__ is None, "the runner's exception is not the implicit context (R6)"

    # Non-launching branch: the order is cancelled while the launch is in flight, then it raises.
    cancelled_id, cancelled_hash = make_sealed(core)
    seen = {}

    def hook(oid):
        _race(store, oid, "cancelled", None, "cancelled", "cancelled")
        seen["events"] = store.read_events(oid)

    runner.mid_launch_hook = hook

    with pytest.raises(FactoryError) as again:
        core.dispatch("operator", cancelled_id, {"request_hash": cancelled_hash, "source": "operator_signal"})

    assert again.value.code == "LAUNCH_OUTCOME_UNKNOWN", "the same error is still raised"
    order = store.read_order(cancelled_id)
    assert order["status"] == "cancelled"
    assert order["launch_attempt"] is None, "the marker is cleared"
    assert store.read_events(cancelled_id) == seen["events"], "no launch_outcome_unknown is added"
    assert "launch_outcome_unknown" not in types(store.read_events(cancelled_id))
    assert marker not in raw_db.database_text(store_root)


def test_phase_two_busy_reports_unknown_and_resolve_recovers(
    core, store, runner, store_root, fixed_clock, fixed_ids
):
    # FR-007, FR-008, FR-014: the launch happened but the store was busy when the handle was to be
    # stored; the caller is told the outcome is unknown, the order stays launching, and resolve
    # finds the launch by lookup instead of launching again.
    order_id, sealed_hash = make_sealed(core)
    real_commit = core._store.commit

    def busy_for_launched(oid, record, event, *args, **kwargs):
        if event["type"] == "launched":
            raise FactoryError(ReasonCode.STORE_BUSY)
        return real_commit(oid, record, event, *args, **kwargs)

    core._store.commit = busy_for_launched

    with pytest.raises(FactoryError) as caught:
        core.dispatch("operator", order_id, {"request_hash": sealed_hash, "source": "operator_signal"})

    assert caught.value.code == "LAUNCH_OUTCOME_UNKNOWN", (
        f"a busy store in phase two reports an unknown outcome, got {caught.value.code!r}"
    )
    order = store.read_order(order_id)
    assert order["status"] == "launching" and order["response"] is None
    assert order["launch_attempt"] is None, (
        "the marker is released so a resolver in another process is not told a launch is live"
    )
    assert runner.launch_count(order_id) == 1

    runner.lookup_returns("handle-found")
    resolver = OrderCore(store_root, {"stub": runner}, clock=fixed_clock, launch_grace=0)
    fixed_clock.advance(hours=1)

    assert resolver.resolve("core", order_id) == "running"
    assert store.read_order(order_id)["response"]["handle"] == "handle-found"
    assert runner.launch_count(order_id) == 1, "recovery never launches again (FR-008)"
