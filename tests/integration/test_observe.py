"""Observing a run (005 FR-009 to FR-011, FR-013, FR-015): refusals, the FR-009 table of poll
against time limit, owed teardown, what happens when another call commits first, and handing over
the outputs of a finished run.

Expected values are written out from spec.md (FR-009, FR-010, FR-011, FR-013, FR-015, Edge Cases),
the data-model and the core-operations contract, which fixes the check order (actor, existence,
status) and the returned shape.
"""

import io
import json
import traceback
from datetime import date, datetime, timedelta, timezone
from functools import partial
from types import SimpleNamespace

import pytest

from software_factory.core import OrderCore
from software_factory.errors import FactoryError, ReasonCode
from software_factory.hashing import request_hash
from software_factory.runner import Outputs, Poll
from software_factory.sqlite_store import SqliteStore
from tests.fakes.runner import FakeRunner
from tests.support import raw_db
from tests.support.seed import seed_commit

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
    """FakeRunner that also keeps each observation call's arguments, with a hook inside each call.

    A hook runs before the call returns or raises: it stands for whatever another caller commits
    while this one is inside the runner.
    """

    def __init__(self, log_path):
        super().__init__(log_path)
        self.arguments = []
        self.on_poll = None
        self.on_cancel = None
        self.on_collect = None
        self.on_release = None

    def stop_raising(self):
        """Every runner method works again from here on."""
        self._observation_errors.clear()

    def poll(self, order_id, handle):
        self.arguments.append(("poll", order_id, handle))
        if self.on_poll is not None:
            self.on_poll()
        return super().poll(order_id, handle)

    def cancel(self, order_id, handle):
        self.arguments.append(("cancel", order_id, handle))
        if self.on_cancel is not None:
            self.on_cancel()
        return super().cancel(order_id, handle)

    def collect(self, order_id, handle, launch_description):
        self.arguments.append(("collect", order_id, handle, launch_description))
        if self.on_collect is not None:
            self.on_collect()
        return super().collect(order_id, handle, launch_description)

    def release(self, order_id, handle, launch_description):
        self.arguments.append(("release", order_id, handle, launch_description))
        if self.on_release is not None:
            self.on_release()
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
    core.dispatch("operator", running, {"request_hash": running_hash, "source": "operator_signal"})
    launching, launching_hash = _sealed(core)
    runner.raise_on_launch(RuntimeError("boom"))
    with pytest.raises(FactoryError):
        core.dispatch("operator", launching, {"request_hash": launching_hash, "source": "operator_signal"})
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
    core.dispatch("operator", order_id, {"request_hash": sealed_hash, "source": "operator_signal"})
    return order_id


def _calls(runner):
    """Every runner call so far, of any method, in order (from the fake's durable log)."""
    if not runner.log_path.exists():  # an order that was never launched leaves no log
        return []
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
@pytest.mark.parametrize("state", ["running", "waiting", "unknown"])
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
    # Aware, but with no UTC equivalent inside the calendar.
    "before-calendar-activity": (Poll("running", datetime.min.replace(tzinfo=timezone(timedelta(hours=1)))), "running"),
    "after-calendar-activity": (Poll("running", datetime.max.replace(tzinfo=timezone(timedelta(hours=-1)))), "running"),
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


@pytest.mark.parametrize(
    "problem", ["collect-raises", "collect-raises-after-limit", "hash-mismatch", "unknown-runner"]
)
def test_finished_with_failing_collect_or_bad_request(
    core, store, store_root, runner, fixed_clock, fixed_ids, problem
):
    order_id = _running_order(core, runner, fixed_clock)
    runner.poll_returns(Poll("finished", None))
    runner.collect_returns(Outputs(f"factory/{order_id}", None))
    order_before = store.read_order(order_id)
    events_before = store.read_events(order_id)

    if problem.startswith("collect-raises"):
        if problem == "collect-raises-after-limit":
            # A finished run is never timed out, even while its finish cannot be recorded.
            fixed_clock.advance(seconds=LIMIT * 2)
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
@pytest.mark.parametrize("state", ["running", "waiting", "unknown"])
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
    core.dispatch("operator", order_id, {"request_hash": sealed_hash, "source": "operator_signal"})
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
    assert calls == ["poll", "cancel", "save_transcripts", "release"], (
        f"cancel, save_transcripts then release, once each, got {calls} (FR-009)"
    )
    assert at_cancel == [("failed", "RUN_TIMED_OUT")], (
        f"the failure is committed before cancel is called, store held {at_cancel} (FR-010)"
    )
    assert runner.arguments[-2:] == [
        ("cancel", order_id, HANDLE),
        ("release", order_id, HANDLE, launch_description),
    ], "cancel and release act on the stored handle and the sealed launch description (FR-009)"
    assert added == [
        ("failed", "core", "RUN_TIMED_OUT", "running", "failed"),
        ("usage_missing", "core", "TRANSCRIPT_ABSENT", "failed", "failed"),
        ("released", "core", None, "failed", "failed"),
    ], f"one failed RUN_TIMED_OUT, the default usage_missing, then one released, added {added} (SC-001)"

    result, added, calls = _observe(core, store, runner, order_id)

    assert result == {"status": "failed", "run": None, "last_activity": None}, (
        f"a released order has run None, got {result!r} (FR-009)"
    )
    assert (added, calls) == ([], []), f"teardown happens once, then added {added}, called {calls} (FR-009)"


def _observe_without_raising(core, store, runner, order_id, why):
    """``_observe``, failing with ``why`` if the observation raises."""
    try:
        return _observe(core, store, runner, order_id)
    except Exception as error:  # noqa: BLE001 - raising at all is the failure under test
        pytest.fail(f"{why}: observe_order must not raise, raised {type(error).__name__}")


def _seed(store, order_id, type_, to_status=None, *, actor="core", reason=None):
    """Commit one event as another caller would; the status stays unless ``to_status`` is given."""
    order = store.read_order(order_id)
    from_status = order["status"]
    to_status = to_status or from_status
    record = {**order, "status": to_status}
    if type_ == "failed":
        record["reason"] = reason
    event = {"type": type_, "actor": actor, "reason": reason, "from_status": from_status, "to_status": to_status}
    seed_commit(store, order_id, record, event)


def _seed_cancelled(store, order_id):
    _seed(store, order_id, "cancelled", "cancelled", actor="operator")


def _seed_timed_out(store, order_id):
    _seed(store, order_id, "failed", "failed", reason="RUN_TIMED_OUT")


def _once(action):
    """A runner hook that acts on its first call only."""
    pending = [action]

    def hook():
        if pending:
            pending.pop()()

    return hook


@pytest.mark.parametrize(
    ("broken", "failure", "reason"),
    [
        ("cancel", "stop_unconfirmed", "STOP_UNCONFIRMED"),
        ("release", "teardown_incomplete", "TEARDOWN_INCOMPLETE"),
    ],
    ids=["cancel-raises", "release-raises"],
)
def test_failed_teardown_is_recorded_once_and_retried(
    core, store, store_root, runner, fixed_clock, broken, failure, reason
):
    order_id = _running_order(core, runner, fixed_clock)
    runner.poll_returns(Poll("running", None))
    getattr(runner, f"raise_on_{broken}")(RuntimeError(CANARY))
    # `release` is never tried on a session whose stop is not confirmed.
    attempted = ["cancel"] if broken == "cancel" else ["cancel", "save_transcripts", "release"]
    # The default save records its usage_missing once, in the first attempt that reaches the save.
    absent = ("usage_missing", "core", "TRANSCRIPT_ABSENT", "failed", "failed")
    saved_first = [absent] if broken == "release" else []
    fixed_clock.advance(seconds=LIMIT)
    why = f"a timeout whose {broken} raises (FR-013)"

    result, added, calls = _observe_without_raising(core, store, runner, order_id, why)

    returned = [result]
    assert result == {"status": "failed", "run": "running", "last_activity": None}, f"{why}: got {result!r}"
    assert added == [
        ("failed", "core", "RUN_TIMED_OUT", "running", "failed"),
        *saved_first,
        (failure, "core", reason, "failed", "failed"),
    ], f"{why}: one failed then one {failure}, added {added} (FR-013)"
    assert calls == ["poll", *attempted], f"{why}: expected poll then {attempted}, got {calls} (FR-013)"

    for attempt in (2, 3, 4):
        result, added, calls = _observe_without_raising(core, store, runner, order_id, why)
        returned.append(result)
        assert result == {"status": "failed", "run": None, "last_activity": None}, (
            f"observation {attempt}: the timed-out order stays failed, got {result!r} (FR-013)"
        )
        assert calls == attempted, (
            f"observation {attempt}: the owed teardown is retried as {attempted}, got {calls} (FR-013)"
        )
        assert added == [], f"observation {attempt}: {failure} is recorded once, added {added} (FR-015)"
    order = store.read_order(order_id)
    assert (order["status"], order["reason"]) == ("failed", "RUN_TIMED_OUT"), (
        f"a failing teardown leaves the order failed RUN_TIMED_OUT, got {order['status']} {order['reason']} (FR-013)"
    )

    runner.stop_raising()
    result, added, calls = _observe_without_raising(core, store, runner, order_id, why)
    returned.append(result)

    assert result == {"status": "failed", "run": None, "last_activity": None}, (
        f"the retry that works leaves the order failed with run None, got {result!r} (FR-009)"
    )
    assert calls == ["cancel", "save_transcripts", "release"], (
        f"the retry that works stops, saves then releases, got {calls} (FR-013)"
    )
    assert added == [
        *([absent] if broken == "cancel" else []),
        ("released", "core", None, "failed", "failed"),
    ], (
        f"a later successful observation records one released, added {added} (FR-013)"
    )
    result, added, calls = _observe_without_raising(core, store, runner, order_id, why)
    returned.append(result)
    assert result == {"status": "failed", "run": None, "last_activity": None}, (
        f"a released order stays failed with run None, got {result!r} (FR-009)"
    )
    assert (added, calls) == ([], []), f"nothing is owed once released, added {added}, called {calls} (FR-015)"
    assert CANARY not in repr(returned), "no runner exception text in any return value (SC-003)"
    assert CANARY not in _persisted_text(store_root, store), "no runner exception text in the store or export (SC-003)"


def test_each_teardown_failure_has_its_own_single_event(core, store, runner, fixed_clock):
    order_id = _running_order(core, runner, fixed_clock)
    runner.poll_returns(Poll("running", None))
    fixed_clock.advance(seconds=LIMIT)
    stop = ("stop_unconfirmed", "core", "STOP_UNCONFIRMED", "failed", "failed")
    incomplete = ("teardown_incomplete", "core", "TEARDOWN_INCOMPLETE", "failed", "failed")
    timed_out = ("failed", "core", "RUN_TIMED_OUT", "running", "failed")
    absent = ("usage_missing", "core", "TRANSCRIPT_ABSENT", "failed", "failed")

    for step, (broken, expected) in enumerate(
        [("cancel", [timed_out, stop]), ("release", [absent, incomplete]), ("cancel", []), ("release", [])],
        start=1
    ):
        runner.stop_raising()
        getattr(runner, f"raise_on_{broken}")(RuntimeError(CANARY))
        _, added, _ = _observe_without_raising(core, store, runner, order_id, f"step {step}, {broken} raises (FR-013)")
        assert added == expected, (
            f"step {step}: stop_unconfirmed and teardown_incomplete are each recorded once per order; "
            f"expected {expected}, added {added} (FR-015)"
        )


@pytest.mark.parametrize("broken", ["cancel", "release"])
def test_no_teardown_failure_is_recorded_after_released(core, store, runner, fixed_clock, broken):
    order_id = _running_order(core, runner, fixed_clock)
    runner.poll_returns(Poll("running", None))
    getattr(runner, f"raise_on_{broken}")(RuntimeError(CANARY))
    # Another observation completes the teardown while this one is inside the failing call.
    setattr(runner, f"on_{broken}", _once(lambda: _seed(store, order_id, "released")))
    fixed_clock.advance(seconds=LIMIT)

    _, added, _ = _observe_without_raising(core, store, runner, order_id, f"{broken} raises after released (FR-013)")

    # A failing release comes after the save, so the default usage_missing is recorded first.
    saved = [("usage_missing", "core", "TRANSCRIPT_ABSENT", "failed", "failed")] if broken == "release" else []
    assert added == [
        ("failed", "core", "RUN_TIMED_OUT", "running", "failed"),
        *saved,
        ("released", "core", None, "failed", "failed"),
    ], f"no stop_unconfirmed or teardown_incomplete after released, added {added} (FR-015)"


def _cancelled_with_handle(core, store, runner, clock):
    order_id = _running_order(core, runner, clock)
    _seed_cancelled(store, order_id)
    return order_id


def _failed_with_late_handle(core, store, runner, clock):
    """The order is failed while its launch is still in flight, so the handle arrives late."""
    runner.launch_returns(HANDLE)
    order_id = core.create_order("operator", {**FIELDS, "launch_description": dict(SEALED_LAUNCH)})
    sealed_hash = core.seal_order("operator", order_id)
    runner.hook = lambda: _seed(store, order_id, "failed", "failed", reason="LAUNCH_NOT_FOUND")
    core.dispatch("operator", order_id, {"request_hash": sealed_hash, "source": "operator_signal"})
    return order_id


def _closed_after_cancel(core, store, runner, clock):
    order_id = _cancelled_with_handle(core, store, runner, clock)
    _seed(store, order_id, "closed", "closed", actor="operator")
    return order_id


def _closed_after_timeout(core, store, runner, clock):
    order_id = _running_order(core, runner, clock)
    _seed_timed_out(store, order_id)
    _seed(store, order_id, "closed", "closed", actor="operator")
    return order_id


def _run_failed(core, store, runner, clock):
    order_id = _running_order(core, runner, clock)
    _seed(store, order_id, "failed", "failed", reason="RUN_FAILED")
    return order_id


def _run_failed_after_handle_replaced_while_running(core, store, runner, clock):
    order_id = _running_order(core, runner, clock)
    _seed(store, order_id, "late_handle")
    _seed(store, order_id, "failed", "failed", reason="RUN_FAILED")
    return order_id


def _cancelled_without_handle(core, store, runner, clock):
    order_id = core.create_order("operator", {**FIELDS, "launch_description": dict(SEALED_LAUNCH)})
    core.seal_order("operator", order_id)
    _seed_cancelled(store, order_id)
    return order_id


def _already_released(core, store, runner, clock):
    order_id = _cancelled_with_handle(core, store, runner, clock)
    _seed(store, order_id, "released")
    return order_id


@pytest.mark.parametrize(
    ("build", "status", "owes"),
    [
        pytest.param(_cancelled_with_handle, "cancelled", True, id="cancelled-with-handle"),
        pytest.param(_failed_with_late_handle, "failed", True, id="failed-with-late-handle"),
        pytest.param(_closed_after_cancel, "closed", True, id="closed-after-cancel"),
        pytest.param(_closed_after_timeout, "closed", True, id="closed-after-timeout"),
        pytest.param(_run_failed, "failed", False, id="run-failed"),
        pytest.param(
            _run_failed_after_handle_replaced_while_running, "failed", False, id="run-failed-late-handle-while-running"
        ),
        pytest.param(_cancelled_without_handle, "cancelled", False, id="cancelled-without-handle"),
        pytest.param(_already_released, "cancelled", False, id="released"),
    ],
)
def test_owed_teardown_comes_from_history(core, store, runner, fixed_clock, build, status, owes):
    order_id = build(core, store, runner, fixed_clock)
    assert store.read_order(order_id)["status"] == status, f"setup: expected a {status} order"

    result, added, calls = _observe(core, store, runner, order_id)

    assert result == {"status": status, "run": None, "last_activity": None}, (
        f"an order past running has run None and keeps its status, got {result!r} (FR-013)"
    )
    if not owes:
        assert calls == [], f"nothing is owed: no runner method is called, got {calls} (FR-013)"
        assert added == [], f"nothing is owed: no event is added, added {added} (FR-013)"
        return
    assert calls == ["cancel", "save_transcripts", "release"], (
        f"the owed teardown stops, saves then releases, got {calls} (FR-013)"
    )
    assert runner.arguments == [
        ("cancel", order_id, HANDLE),
        ("release", order_id, HANDLE, SEALED_LAUNCH),
    ], f"the teardown acts on the stored handle and sealed launch description, got {runner.arguments} (FR-013)"
    assert added == [
        ("usage_missing", "core", "TRANSCRIPT_ABSENT", status, status),
        ("released", "core", None, status, status),
    ], (
        f"a completed teardown adds the default usage_missing and one released, added {added} (FR-013)"
    )
    _, added, calls = _observe(core, store, runner, order_id)
    assert (added, calls) == ([], []), f"teardown happens once, then added {added}, called {calls} (FR-013)"


@pytest.mark.parametrize("path", ["owed", "timeout"])
def test_hash_mismatch_still_stops(core, store, store_root, runner, fixed_clock, path):
    order_id = _running_order(core, runner, fixed_clock)
    if path == "owed":
        _seed_cancelled(store, order_id)
        status, run, polled, transitions = "cancelled", None, [], []
    else:
        runner.poll_returns(Poll("running", None))
        fixed_clock.advance(seconds=LIMIT)
        status, run, polled = "failed", "running", ["poll"]
        transitions = [("failed", "core", "RUN_TIMED_OUT", "running", "failed")]

    def change(request):
        request["launch_description"]["model"] = "model-y"
        return request

    raw_db.edit_sealed_request(store_root, order_id, change)
    why = f"teardown on the {path} path with an altered sealed request (FR-013)"

    result, added, calls = _observe_without_raising(core, store, runner, order_id, why)

    assert result == {"status": status, "run": run, "last_activity": None}, f"{why}: got {result!r}"
    assert calls == [*polled, "cancel"], f"{why}: cancel is called and release skipped, got {calls}"
    assert runner.arguments[-1] == ("cancel", order_id, HANDLE), f"{why}: cancel gets the stored handle"
    assert added == [*transitions, ("teardown_incomplete", "core", "TEARDOWN_INCOMPLETE", status, status)], (
        f"{why}: teardown_incomplete is recorded and never released, added {added}"
    )

    result, added, calls = _observe_without_raising(core, store, runner, order_id, why)

    assert result == {"status": status, "run": None, "last_activity": None}, f"{why}, again: got {result!r}"
    assert calls == ["cancel"], f"{why}, again: still stopped, still not released, got {calls}"
    assert added == [], f"{why}, again: teardown_incomplete is recorded once, added {added} (FR-015)"


# What another caller commits while this observation is inside the runner, and what then holds:
# (commits, final status, final reason, events in order, runner stops this observation makes).
_BY_CANCEL = ("cancelled", "operator", None, "running", "cancelled")
_BY_FINISH = ("run_finished", "core", None, "running", "running")
_BY_TIMEOUT = ("failed", "core", "RUN_TIMED_OUT", "running", "failed")
_COMMITTED_FIRST = {
    "cancelled": (
        [_seed_cancelled],
        "cancelled",
        None,
        [
            _BY_CANCEL,
            ("usage_missing", "core", "TRANSCRIPT_ABSENT", "cancelled", "cancelled"),
            ("released", "core", None, "cancelled", "cancelled"),
        ],
        ["cancel", "save_transcripts", "release"],
    ),
    "run-finished": (
        [lambda store, order_id: _seed(store, order_id, "run_finished")],
        "running",
        None,
        [_BY_FINISH],
        [],
    ),
    "timed-out": (
        [_seed_timed_out],
        "failed",
        "RUN_TIMED_OUT",
        [
            _BY_TIMEOUT,
            ("usage_missing", "core", "TRANSCRIPT_ABSENT", "failed", "failed"),
            ("released", "core", None, "failed", "failed"),
        ],
        ["cancel", "save_transcripts", "release"],
    ),
    "timed-out-and-released": (
        [_seed_timed_out, lambda store, order_id: _seed(store, order_id, "released")],
        "failed",
        "RUN_TIMED_OUT",
        [_BY_TIMEOUT, ("released", "core", None, "failed", "failed")],
        [],
    ),
}
# (polled state, seconds after dispatch, the runner call during which the other commit lands)
_DECISIONS = {
    "finished-during-poll": ("finished", LIMIT - 1, "poll"),
    "finished-during-collect": ("finished", LIMIT - 1, "collect"),
    "failed": ("failed", LIMIT - 1, "poll"),
    "time-limit": ("running", LIMIT, "poll"),
}


@pytest.mark.parametrize("decision", list(_DECISIONS))
@pytest.mark.parametrize("first", list(_COMMITTED_FIRST))
def test_decision_is_rechecked_at_commit(core, store, runner, fixed_clock, first, decision):
    commits, status, reason, events, stops = _COMMITTED_FIRST[first]
    state, elapsed, during = _DECISIONS[decision]
    order_id = _running_order(core, runner, fixed_clock)
    runner.poll_returns(Poll(state, None))
    runner.collect_returns(Outputs(f"factory/{order_id}", None))
    setattr(runner, f"on_{during}", _once(lambda: [commit(store, order_id) for commit in commits]))
    fixed_clock.advance(seconds=elapsed)
    why = f"{first} committed first, then this observation decided on {decision} (FR-015)"

    result, added, calls = _observe_without_raising(core, store, runner, order_id, why)

    assert added == events, f"{why}: only the first commit and any owed teardown, expected {events}, added {added}"
    order = store.read_order(order_id)
    assert (order["status"], order["reason"]) == (status, reason), (
        f"{why}: the order stays {status} {reason}, got {order['status']} {order['reason']}"
    )
    assert result["status"] == status, f"{why}: the returned status is the order's status, got {result!r} (FR-009)"
    # Whether `collect` is still tried once the order has moved is the implementation's choice.
    assert [call for call in calls if call != "collect"] == ["poll", *stops], (
        f"{why}: expected poll then {stops}, got {calls}"
    )
    if state != "finished":
        assert "collect" not in calls, f"{why}: only a finished poll collects, got {calls} (FR-011)"
    else:
        assert "collect" not in calls or (calls.index("collect") == 1 and calls.count("collect") == 1), (
            f"{why}: collect, if tried, comes once and before any stop, got {calls} (FR-015)"
        )


@pytest.mark.parametrize("meanwhile", ["released", "closed"])
def test_recording_released_rechecks_the_order(core, store, runner, fixed_clock, meanwhile):
    order_id = _running_order(core, runner, fixed_clock)
    runner.poll_returns(Poll("running", None))
    timed_out = ("failed", "core", "RUN_TIMED_OUT", "running", "failed")
    absent = ("usage_missing", "core", "TRANSCRIPT_ABSENT", "failed", "failed")
    if meanwhile == "released":
        commit = partial(_seed, store, order_id, "released")
        events = [timed_out, absent, ("released", "core", None, "failed", "failed")]
    else:
        commit = partial(_seed, store, order_id, "closed", "closed", actor="operator")
        events = [
            timed_out,
            absent,
            ("closed", "operator", None, "failed", "closed"),
            ("released", "core", None, "closed", "closed"),
        ]
    runner.on_release = _once(commit)
    fixed_clock.advance(seconds=LIMIT)
    why = f"the order got {meanwhile} while release ran (FR-015)"

    _, added, calls = _observe_without_raising(core, store, runner, order_id, why)

    assert added == events, f"{why}: released exactly once and no second transition, expected {events}, added {added}"
    assert calls == ["poll", "cancel", "save_transcripts", "release"], (
        f"{why}: no runner call is repeated, got {calls}"
    )


def _finished_order(core, store, runner, clock):
    """A running order whose run one observation has recorded finished."""
    order_id = _running_order(core, runner, clock)
    runner.poll_returns(Poll("finished", None))
    runner.collect_returns(Outputs(f"factory/{order_id}", f"/factory-root/{order_id}/work"))
    core.observe_order("core", order_id)
    assert "run_finished" in [e["type"] for e in store.read_events(order_id)], "setup: the finish is recorded"
    return order_id


def _stored(store, order_id):
    return store.read_order(order_id), store.read_events(order_id)


def _get_outputs(core):
    get_outputs = getattr(core, "get_outputs", None)
    assert callable(get_outputs), (
        "OrderCore.get_outputs(actor, order_id) must exist and hand over a finished run's outputs (FR-011)"
    )
    return get_outputs


@pytest.mark.parametrize("checkout", ["present", "absent", "absent-after-released"])
@pytest.mark.parametrize("actor", ["core", "operator"])
def test_outputs_of_a_finished_run(core, store, runner, fixed_clock, actor, checkout):
    order_id = _finished_order(core, store, runner, fixed_clock)
    if checkout == "absent-after-released":
        _seed(store, order_id, "released")
    # Unlike what the recording observation collected, so only a fresh `collect` can supply them.
    branch = f"factory/{order_id}-at-outputs"
    directory = f"/factory-root/{order_id}/at-outputs" if checkout == "present" else None
    runner.collect_returns(Outputs(branch, directory))
    stored_before = _stored(store, order_id)
    calls_before = len(_calls(runner))
    get_outputs = _get_outputs(core)

    returned = get_outputs(actor, order_id)

    assert returned == {"branch": branch, "checkout": directory}, (
        f"get_outputs by {actor} must return the branch and checkout `collect` gave, "
        f"checkout None when absent ({checkout}), got {returned!r} (FR-011)"
    )
    calls = _calls(runner)[calls_before:]
    assert calls == ["collect"], f"get_outputs only collects: no poll, stop or release, got {calls} (FR-011)"
    assert runner.arguments[-1] == ("collect", order_id, HANDLE, SEALED_LAUNCH), (
        "collect gets the stored handle and the sealed launch description (FR-011)"
    )
    assert _stored(store, order_id) == stored_before, "get_outputs writes nothing to the store (FR-011)"


def _draft_order(core, store, runner, clock):
    return core.create_order("operator", dict(FIELDS))


def _unfinished_order(core, store, runner, clock):
    return _running_order(core, runner, clock)


def _cancelled_after_finish(core, store, runner, clock):
    order_id = _finished_order(core, store, runner, clock)
    _seed_cancelled(store, order_id)
    return order_id


@pytest.mark.parametrize(
    ("build", "actor", "target", "expected"),
    [
        # A finished order is the one a missing actor check would go on to hand over.
        pytest.param(_finished_order, "model", None, ReasonCode.INVALID_ACTOR, id="model"),
        # The actor is checked before existence.
        pytest.param(_finished_order, "model", UNKNOWN_ID, ReasonCode.INVALID_ACTOR, id="model-unknown-id"),
        pytest.param(_finished_order, "core", UNKNOWN_ID, ReasonCode.ORDER_NOT_FOUND, id="unknown-id"),
        pytest.param(_draft_order, "operator", None, ReasonCode.INVALID_TRANSITION, id="draft"),
        pytest.param(_unfinished_order, "core", None, ReasonCode.INVALID_TRANSITION, id="running-unfinished"),
        pytest.param(_run_failed, "operator", None, ReasonCode.INVALID_TRANSITION, id="failed"),
        # The recorded finish alone is not enough: the order must still be running.
        pytest.param(
            _cancelled_after_finish, "core", None, ReasonCode.INVALID_TRANSITION, id="cancelled-after-finish"
        ),
        pytest.param(_finished_order, "operator", None, ReasonCode.HASH_MISMATCH, id="tampered-request"),
        pytest.param(_finished_order, "core", None, ReasonCode.OUTPUTS_UNAVAILABLE, id="collect-raises"),
    ],
)
def test_outputs_refusals(core, store, store_root, runner, fixed_clock, build, actor, target, expected):
    order_id = build(core, store, runner, fixed_clock)
    if expected is ReasonCode.HASH_MISMATCH:

        def change(request):
            request["launch_description"]["model"] = "model-y"
            return request

        raw_db.edit_sealed_request(store_root, order_id, change)
    collect_raises = expected is ReasonCode.OUTPUTS_UNAVAILABLE
    if collect_raises:
        runner.raise_on_collect(RuntimeError(CANARY))
    stored_before = _stored(store, order_id)
    calls_before = len(_calls(runner))
    get_outputs = _get_outputs(core)
    case = f"get_outputs by {actor} ({expected} case)"

    try:
        returned = get_outputs(actor, target or order_id)
    except Exception as error:  # noqa: BLE001 - which exception escapes is what is under test
        refusal = error
    else:
        pytest.fail(f"{case} must be refused {expected}, returned {returned!r} (FR-011)")

    assert isinstance(refusal, FactoryError) and refusal.code is expected, (
        f"{case} must raise FactoryError {expected}, got {type(refusal).__name__} "
        f"{getattr(refusal, 'code', '')} (FR-011)"
    )
    assert refusal.__cause__ is None and refusal.__context__ is None, (
        f"{case}: no exception may be chained to the refusal (FR-011, SC-003)"
    )
    shown = "".join(traceback.format_exception(refusal)) + repr(refusal.args) + repr(vars(refusal))
    assert CANARY not in shown, f"{case}: no `collect` exception text in the error (SC-003)"
    calls = _calls(runner)[calls_before:]
    assert calls == (["collect"] if collect_raises else []), (
        f"{case}: only a call that passes every check reaches the runner, got {calls} (FR-011)"
    )
    assert _stored(store, order_id) == stored_before, f"{case}: nothing is written to the store (FR-011)"
    assert CANARY not in _persisted_text(store_root, store), f"{case}: no `collect` text in the store (SC-003)"
