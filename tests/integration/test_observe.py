"""Observing a run (005 FR-009 to FR-011): refusals, and the FR-009 table of poll against time limit.

Expected values are written out from spec.md (FR-009, FR-010, FR-011, FR-015, Edge Cases), the
data-model and the core-operations contract, which fixes the check order (actor, existence, status)
and the returned shape.
"""

import io
import json
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from software_factory.core import OrderCore
from software_factory.errors import FactoryError, ReasonCode
from software_factory.hashing import request_hash
from software_factory.runner import Outputs, Poll
from software_factory.sqlite_store import SqliteStore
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
UNKNOWN_ID = "ord_" + "f" * 16
HANDLE = "run-handle-1"
LIMIT = 60
SEALED_LAUNCH = {"model": "model-x", "args": ["--fast"], "time_limit_seconds": LIMIT}
ACTIVITY = datetime(2026, 1, 1, 11, 59, 30, tzinfo=timezone.utc)
CANARY = "CANARY-5d0e2b7a-never-leak"


class RecordingRunner(FakeRunner):
    """FakeRunner that also keeps each observation call's arguments, with a hook inside ``cancel``."""

    def __init__(self, log_path):
        super().__init__(log_path)
        self.arguments = []
        self.on_cancel = None

    def poll(self, order_id, handle):
        self.arguments.append(("poll", order_id, handle))
        return super().poll(order_id, handle)

    def cancel(self, order_id, handle):
        self.arguments.append(("cancel", order_id, handle))
        if self.on_cancel is not None:
            self.on_cancel()
        return super().cancel(order_id, handle)

    def collect(self, order_id, handle, launch_description):
        self.arguments.append(("collect", order_id, handle, launch_description))
        return super().collect(order_id, handle, launch_description)

    def release(self, order_id, handle, launch_description):
        self.arguments.append(("release", order_id, handle, launch_description))
        return super().release(order_id, handle, launch_description)


@pytest.fixture
def runner(tmp_path):
    return RecordingRunner(tmp_path / "runner-calls.jsonl")


@pytest.fixture
def core(store_root, runner, fixed_clock, fixed_ids):
    return OrderCore(store_root, {"stub": runner}, clock=fixed_clock, ids=fixed_ids)


@pytest.fixture
def store(store_root, core):
    return SqliteStore(store_root)


def _sealed(core):
    order_id = core.create_order("operator", dict(FIELDS))
    return order_id, core.seal_order("operator", order_id)


def _orders_by_status(core, runner):
    """One order each in draft, sealed, running and launching, made through the public operations."""
    draft = core.create_order("operator", dict(FIELDS))
    sealed, _ = _sealed(core)
    running, running_hash = _sealed(core)
    core.dispatch("operator", running, {"request_hash": running_hash})
    launching, launching_hash = _sealed(core)
    runner.raise_on_launch(RuntimeError("boom"))
    with pytest.raises(FactoryError):
        core.dispatch("operator", launching, {"request_hash": launching_hash})
    return {"draft": draft, "sealed": sealed, "running": running, "launching": launching}


def test_observe_refusals(core, store, runner):
    orders = _orders_by_status(core, runner)
    for status, order_id in orders.items():
        assert store.read_order(order_id)["status"] == status, f"setup: expected a {status} order"
    observe = getattr(core, "observe_order", None)
    assert callable(observe), "OrderCore.observe_order(actor, order_id) must exist (FR-009)"

    calls_before = runner.log_path.read_text()
    events_before = {order_id: store.read_events(order_id) for order_id in orders.values()}

    cases = [
        # A running order is the one a missing actor check would go on to poll.
        *[
            (actor, orders["running"], ReasonCode.INVALID_ACTOR)
            for actor in ("model", "operator", None, 1, ["core"])
        ],
        # The actor is checked before existence and before status.
        ("operator", UNKNOWN_ID, ReasonCode.INVALID_ACTOR),
        ("operator", orders["draft"], ReasonCode.INVALID_ACTOR),
        ("core", UNKNOWN_ID, ReasonCode.ORDER_NOT_FOUND),
        ("core", orders["draft"], ReasonCode.INVALID_TRANSITION),
        ("core", orders["sealed"], ReasonCode.INVALID_TRANSITION),
        ("core", orders["launching"], ReasonCode.INVALID_TRANSITION),
    ]
    for actor, order_id, expected in cases:
        status = next((name for name, known in orders.items() if known == order_id), "unknown")
        case = f"observe_order by {actor!r} on the {status} order"
        try:
            returned = observe(actor, order_id)
        except FactoryError as refusal:
            assert refusal.code is expected, f"{case} must be refused {expected}, got {refusal.code} (FR-009)"
        else:
            pytest.fail(f"{case} must be refused {expected}, returned {returned!r} (FR-009)")

    assert runner.log_path.read_text() == calls_before, "a refused observation makes 0 runner calls (FR-009)"
    assert {
        order_id: store.read_events(order_id) for order_id in orders.values()
    } == events_before, "a refused observation adds 0 events (FR-009)"


def _running_order(core, runner, clock):
    """A running order with a 60 s limit, dispatched at the clock's current time."""
    runner.launch_returns(HANDLE)
    fields = {**FIELDS, "launch_description": dict(SEALED_LAUNCH)}
    order_id = core.create_order("operator", fields)
    sealed_hash = core.seal_order("operator", order_id)
    core.dispatch("operator", order_id, {"request_hash": sealed_hash})
    return order_id


def _calls(runner):
    """Every runner call so far, of any method, in order (from the fake's durable log)."""
    return [json.loads(line)["method"] for line in runner.log_path.read_text().splitlines()]


def _observe(core, store, runner, order_id):
    """Observe once; return (result, the events it added, the runner methods it called)."""
    events_before = len(store.read_events(order_id))
    calls_before = len(_calls(runner))
    result = core.observe_order("core", order_id)
    added = [
        (e["type"], e["actor"], e["reason"], e["from_status"], e["to_status"])
        for e in store.read_events(order_id)[events_before:]
    ]
    return result, added, _calls(runner)[calls_before:]


def _persisted_text(store_root, store):
    """Every byte of every store file, plus the event export."""
    export = io.StringIO()
    store.export_events(export)
    files = b"".join(path.read_bytes() for path in sorted(store_root.rglob("*")) if path.is_file())
    return files.decode("utf-8", errors="replace") + export.getvalue()


@pytest.mark.parametrize(
    ("last_activity", "expected_activity"),
    [
        (ACTIVITY, ACTIVITY),
        (ACTIVITY.astimezone(timezone(timedelta(hours=2))), ACTIVITY),
        (None, None),
    ],
    ids=["utc", "other-offset", "none"],
)
@pytest.mark.parametrize("state", ["running", "unknown"])
def test_before_limit_nothing_changes(
    core, store, runner, fixed_clock, state, last_activity, expected_activity
):
    order_id = _running_order(core, runner, fixed_clock)
    runner.poll_returns(Poll(state, last_activity))
    fixed_clock.advance(seconds=LIMIT - 1)
    order_before = store.read_order(order_id)

    result, added, calls = _observe(core, store, runner, order_id)

    assert isinstance(result, dict), (
        f"observe_order must return status, run and last_activity for a {state} poll, got {result!r} (FR-009)"
    )
    assert set(result) == {"status", "run", "last_activity"}, f"wrong observation keys: {result!r} (FR-009)"
    assert (result["status"], result["run"]) == ("running", state), (
        f"before the limit a {state} poll leaves the order running and run is {state!r}, got {result!r} (FR-009)"
    )
    if expected_activity is None:
        assert result["last_activity"] is None, f"no last activity must be None, got {result!r} (FR-009)"
    else:
        text = result["last_activity"]
        assert isinstance(text, str), f"last_activity must be an ISO 8601 string, got {text!r} (FR-009)"
        parsed = datetime.fromisoformat(text)
        assert parsed.utcoffset() == timedelta(0), f"last_activity must be in UTC, got {text!r} (FR-009)"
        assert parsed == expected_activity, f"last_activity must be the polled instant, got {text!r} (FR-009)"
    assert added == [], f"before the limit a {state} poll adds no event, added {added} (SC-001)"
    assert store.read_order(order_id) == order_before, "before the limit the order is unchanged (FR-009)"
    assert calls == ["poll"], f"before the limit only poll is called, got {calls} (SC-001)"
    assert runner.arguments == [("poll", order_id, HANDLE)], "poll gets the order's stored handle (FR-009)"


_UNREADABLE = {
    "raises": (RuntimeError(CANARY), "unreadable"),
    "returns-none": (None, "unreadable"),
    "returns-dict": ({"state": "running", "last_activity": None}, "unreadable"),
    "returns-lookalike": (SimpleNamespace(state="failed", last_activity=None), "unreadable"),
    "unlisted-state": (Poll(CANARY, None), "unreadable"),
    "unhashable-state": (Poll(["running"], None), "unreadable"),
}
# A usable state with an unusable time. Only before the limit: after it, `running` times out.
_BAD_ACTIVITY = {
    "naive-activity": (Poll("running", datetime(2026, 1, 1, 11, 59, 30)), "running"),
    "string-activity": (Poll("running", CANARY), "running"),
    "date-activity": (Poll("running", date(2026, 1, 1)), "running"),
}


@pytest.mark.parametrize(
    ("scripted", "expected_run", "elapsed"),
    [
        pytest.param(*case, elapsed, id=f"{name}-{when}")
        for name, case in _UNREADABLE.items()
        for when, elapsed in (("before", LIMIT - 1), ("after", LIMIT * 2))
    ]
    + [pytest.param(*case, LIMIT - 1, id=name) for name, case in _BAD_ACTIVITY.items()],
)
def test_unreadable_poll_changes_nothing(
    core, store, store_root, runner, fixed_clock, scripted, expected_run, elapsed
):
    order_id = _running_order(core, runner, fixed_clock)
    if isinstance(scripted, Exception):
        runner.raise_on_poll(scripted)
    else:
        runner.poll_returns(scripted)
    fixed_clock.advance(seconds=elapsed)
    order_before = store.read_order(order_id)

    result, added, calls = _observe(core, store, runner, order_id)

    assert result == {"status": "running", "run": expected_run, "last_activity": None}, (
        f"{elapsed} s after dispatch this poll must give run {expected_run!r}, status running and "
        f"no last activity, got {result!r} (FR-009)"
    )
    assert added == [], f"this poll changes nothing, added {added} (FR-009, SC-001)"
    assert store.read_order(order_id) == order_before, "the order is unchanged (FR-009)"
    assert calls == ["poll"], f"no stop and no release, only poll; got {calls} (SC-001)"
    assert CANARY not in repr(result), "no runner text in the return value (FR-009)"
    assert CANARY not in _persisted_text(store_root, store), "no runner text in the store or export (FR-009)"


@pytest.mark.parametrize("elapsed", [LIMIT - 1, LIMIT * 2], ids=["before", "after"])
def test_finished_is_recorded_once(core, store, runner, fixed_clock, elapsed):
    order_id = _running_order(core, runner, fixed_clock)
    runner.poll_returns(Poll("finished", ACTIVITY))
    runner.collect_returns(Outputs(f"factory/{order_id}", None))
    fixed_clock.advance(seconds=elapsed)

    result, added, calls = _observe(core, store, runner, order_id)

    assert result is not None and (result["status"], result["run"]) == ("running", "finished"), (
        f"a finished poll returns run finished and leaves the order running, got {result!r} (FR-009)"
    )
    assert datetime.fromisoformat(result["last_activity"]) == ACTIVITY, (
        f"the polled last activity is returned, got {result!r} (FR-009)"
    )
    assert calls == ["poll", "collect"], f"a finished poll calls collect once and never stops, got {calls} (FR-011)"
    assert runner.arguments[-1] == ("collect", order_id, HANDLE, SEALED_LAUNCH), (
        "collect gets the stored handle and the sealed launch description (FR-011)"
    )
    assert added == [("run_finished", "core", None, "running", "running")], (
        f"exactly one run_finished event with the status unchanged, added {added} (FR-011)"
    )
    order = store.read_order(order_id)
    assert (order["status"], order["reason"]) == ("running", None), "the order stays running (SC-001)"

    runner.poll_returns(Poll("failed", ACTIVITY))
    fixed_clock.advance(seconds=100_000)
    for attempt in (2, 3):
        result, added, calls = _observe(core, store, runner, order_id)
        assert result == {"status": "running", "run": "finished", "last_activity": None}, (
            f"observation {attempt}: a recorded finish is reported without polling, got {result!r} (FR-009)"
        )
        assert calls == [], f"observation {attempt}: no runner method is called, got {calls} (FR-009)"
        assert added == [], f"observation {attempt}: run_finished is recorded once, added {added} (FR-015)"


@pytest.mark.parametrize("problem", ["collect-raises", "hash-mismatch", "unknown-runner"])
def test_finished_with_failing_collect_or_bad_request(
    core, store, store_root, runner, fixed_clock, fixed_ids, problem
):
    order_id = _running_order(core, runner, fixed_clock)
    runner.poll_returns(Poll("finished", None))
    runner.collect_returns(Outputs(f"factory/{order_id}", None))
    order_before = store.read_order(order_id)
    events_before = store.read_events(order_id)

    if problem == "collect-raises":
        runner.raise_on_collect(RuntimeError(CANARY))
        for attempt in (1, 2):
            result, added, calls = _observe(core, store, runner, order_id)
            assert result == {"status": "running", "run": "finished", "last_activity": None}, (
                f"observation {attempt}: a failing collect still returns running/finished, got {result!r} (FR-011)"
            )
            assert calls == ["poll", "collect"], (
                f"observation {attempt}: collect is tried (again) after a failure, got {calls} (FR-011)"
            )
            assert added == [], f"observation {attempt}: a failing collect records nothing, added {added} (FR-011)"
            assert store.read_order(order_id) == order_before, "the order is left running (FR-011)"
            assert CANARY not in repr(result), "no collect text in the return value (FR-011)"
        assert CANARY not in _persisted_text(store_root, store), "no collect text in the store or export (FR-011)"
        return

    if problem == "hash-mismatch":
        expected = ReasonCode.HASH_MISMATCH
        observer = core

        def change(request):
            request["launch_description"]["model"] = "model-y"
            return request

        raw_db.edit_sealed_request(store_root, order_id, change)
    else:
        expected = ReasonCode.UNKNOWN_RUNNER
        observer = OrderCore(store_root, {"other": runner}, clock=fixed_clock, ids=fixed_ids)

    try:
        returned = observer.observe_order("core", order_id)
    except FactoryError as refusal:
        assert refusal.code is expected, f"{problem} must raise {expected}, got {refusal.code} (FR-011)"
    else:
        pytest.fail(f"{problem} on a finished run must raise {expected}, returned {returned!r} (FR-011)")
    assert runner.collect_count(order_id) == 0, f"{problem}: collect is not called (FR-011)"
    assert store.read_events(order_id) == events_before, f"{problem}: nothing is recorded (FR-011)"
    assert store.read_order(order_id) == order_before, f"{problem}: the order stays running (FR-011)"


@pytest.mark.parametrize("elapsed", [LIMIT - 1, LIMIT * 2], ids=["before", "after"])
def test_failed_run_keeps_checkout(core, store, runner, fixed_clock, elapsed):
    order_id = _running_order(core, runner, fixed_clock)
    runner.poll_returns(Poll("failed", None))
    fixed_clock.advance(seconds=elapsed)

    result, added, calls = _observe(core, store, runner, order_id)

    assert result == {"status": "failed", "run": "failed", "last_activity": None}, (
        f"a failed poll moves the order to failed, got {result!r} (FR-009)"
    )
    order = store.read_order(order_id)
    assert (order["status"], order["reason"]) == ("failed", "RUN_FAILED"), (
        f"the order must be failed RUN_FAILED, got {order['status']} {order['reason']} (SC-001)"
    )
    assert added == [("failed", "core", "RUN_FAILED", "running", "failed")], (
        f"exactly one failed event with RUN_FAILED, added {added} (FR-009)"
    )
    assert calls == ["poll"], f"the checkout is kept: neither cancel nor release, got {calls} (FR-009)"

    result, added, calls = _observe(core, store, runner, order_id)

    assert result == {"status": "failed", "run": None, "last_activity": None}, (
        f"a later observation of a failed order has run None, got {result!r} (FR-009)"
    )
    assert calls == [], f"a later observation makes no runner call, got {calls} (SC-001)"
    assert added == [], f"a later observation adds no event, added {added} (SC-001)"


@pytest.mark.parametrize("sealed_without_limit", [False, True], ids=["limit-60", "no-limit-key"])
@pytest.mark.parametrize("state", ["running", "unknown"])
def test_timeout_records_then_stops(
    core, store, store_root, runner, fixed_clock, state, sealed_without_limit
):
    runner.launch_returns(HANDLE)
    order_id = core.create_order("operator", {**FIELDS, "launch_description": dict(SEALED_LAUNCH)})
    sealed_hash = core.seal_order("operator", order_id)
    limit, launch_description = LIMIT, SEALED_LAUNCH
    if sealed_without_limit:
        # An order sealed before this feature: no limit key, and a hash that matches what it holds.
        limit = 21600
        launch_description = FIELDS["launch_description"]

        def drop_limit(request):
            del request["launch_description"]["time_limit_seconds"]
            request["request_hash"] = request_hash(request)
            return request

        raw_db.edit_sealed_request(store_root, order_id, drop_limit)
        sealed_hash = store.read_request(order_id)["request_hash"]
    # Creation, sealing, dispatch and the launch's return all get different times, so only a limit
    # measured from dispatch flips between limit - 1 and limit.
    fixed_clock.advance(seconds=1000)
    dispatched_at = fixed_clock.now
    runner.hook = lambda: fixed_clock.advance(seconds=30)
    core.dispatch("operator", order_id, {"request_hash": sealed_hash})
    runner.poll_returns(Poll(state, None))
    at_cancel = []
    runner.on_cancel = lambda: at_cancel.append(
        (store.read_order(order_id)["status"], store.read_order(order_id)["reason"])
    )

    fixed_clock.now = dispatched_at + timedelta(seconds=limit - 1)
    result, added, calls = _observe(core, store, runner, order_id)

    assert result == {"status": "running", "run": state, "last_activity": None}, (
        f"{limit - 1} s after dispatch nothing changes, got {result!r} (FR-010)"
    )
    assert added == [], f"{limit - 1} s after dispatch no event is added, added {added} (SC-001)"
    assert calls == ["poll"], f"{limit - 1} s after dispatch only poll is called, got {calls} (SC-001)"

    fixed_clock.now = dispatched_at + timedelta(seconds=limit)
    result, added, calls = _observe(core, store, runner, order_id)

    assert result == {"status": "failed", "run": state, "last_activity": None}, (
        f"{limit} s after dispatch the order has timed out, got {result!r} (FR-010)"
    )
    order = store.read_order(order_id)
    assert (order["status"], order["reason"]) == ("failed", "RUN_TIMED_OUT"), (
        f"the order must be failed RUN_TIMED_OUT, got {order['status']} {order['reason']} (SC-001)"
    )
    assert calls == ["poll", "cancel", "release"], f"cancel then release, once each, got {calls} (FR-009)"
    assert at_cancel == [("failed", "RUN_TIMED_OUT")], (
        f"the failure is committed before cancel is called, store held {at_cancel} (FR-010)"
    )
    assert runner.arguments[-2:] == [
        ("cancel", order_id, HANDLE),
        ("release", order_id, HANDLE, launch_description),
    ], "cancel and release act on the stored handle and the sealed launch description (FR-009)"
    assert added == [
        ("failed", "core", "RUN_TIMED_OUT", "running", "failed"),
        ("released", "core", None, "failed", "failed"),
    ], f"one failed RUN_TIMED_OUT then one released, added {added} (SC-001)"

    result, added, calls = _observe(core, store, runner, order_id)

    assert result == {"status": "failed", "run": None, "last_activity": None}, (
        f"a released order has run None, got {result!r} (FR-009)"
    )
    assert (added, calls) == ([], []), f"teardown happens once, then added {added}, called {calls} (FR-009)"
