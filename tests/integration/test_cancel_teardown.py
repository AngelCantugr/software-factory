"""Cancelling and tearing down an order (005 FR-012, FR-014, FR-015): a running order's session is
stopped and released after `cancelled` is committed, a verified or ended run is torn down on request,
and a teardown that does not finish is recorded and reported.

Expected values are written out from spec.md (FR-012 to FR-015, SC-003, Edge Cases), the data-model
and the core-operations contract. A verified order follows 006 FR-014, which amends 005 FR-014.
"""

import io
import json
import traceback

import pytest

from software_factory.core import OrderCore
from software_factory.errors import FactoryError
from software_factory.runner import Outputs, Poll
from software_factory.runners._proc import RunnerError
from software_factory.sqlite_store import SqliteStore
from software_factory.verifier import CommandResult
from tests.fakes.runner import FakeRunner
from tests.fakes.verifier import FakeVerifier
from tests.support import raw_db
from tests.support.seed import seed_commit

FIELDS = {
    "intent": "Add a health endpoint",
    "brief": "Implement GET /health returning 200.",
    "repo": "example/service",
    "base_sha": "b" * 40,
    "runner_id": "stub",
    "launch_description": {"model": "model-x", "args": ["--fast"], "time_limit_seconds": 60},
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
HANDLE = "run-handle-1"
CANARY = "CANARY-8c41f6d2-never-leak"
UNKNOWN_ID = "ord_" + "f" * 16
_DISPATCHED = ["created", "sealed", "dispatched", "launched"]


class WatchingRunner(FakeRunner):
    """FakeRunner that keeps the arguments of each stop and release, and what was committed then.

    ``committed`` is read inside the call and asserted afterwards: an assertion raised in here
    would be swallowed as a runner failure.
    """

    def __init__(self, log_path):
        super().__init__(log_path)
        self.arguments = []
        self.committed = []
        self.read_committed = None

    def stop_raising(self):
        self._observation_errors.clear()

    def cancel(self, order_id, handle):
        self._watch("cancel", order_id, handle)
        return super().cancel(order_id, handle)

    def release(self, order_id, handle, launch_description):
        self._watch("release", order_id, handle, launch_description)
        return super().release(order_id, handle, launch_description)

    def _watch(self, method, order_id, *arguments):
        self.arguments.append((method, order_id, *arguments))
        if self.read_committed is not None:
            self.committed.append((method, *self.read_committed(order_id)))


@pytest.fixture
def runner(tmp_path):
    return WatchingRunner(tmp_path / "runner-calls.jsonl")


@pytest.fixture
def verifier(tmp_path):
    return FakeVerifier(tmp_path / "verifier-calls.jsonl")


@pytest.fixture
def core(store_root, runner, verifier, fixed_clock, fixed_ids):
    return OrderCore(
        store_root, {"stub": runner}, clock=fixed_clock, ids=fixed_ids, verifier=verifier
    )


@pytest.fixture
def store(store_root, core):
    return SqliteStore(store_root)


def _sealed(core):
    order_id = core.create_order("operator", dict(FIELDS))
    return order_id, core.seal_order("operator", order_id)


def _running(core, runner):
    runner.launch_returns(HANDLE)
    order_id, sealed_hash = _sealed(core)
    core.dispatch("operator", order_id, {"request_hash": sealed_hash, "source": "operator_signal"})
    return order_id


def _calls(runner):
    """Every runner call so far, of any method, in order (from the fake's durable log)."""
    if not runner.log_path.exists():
        return []
    return [json.loads(line)["method"] for line in runner.log_path.read_text().splitlines()]


def _types(store, order_id):
    return [event["type"] for event in store.read_events(order_id)]


def _described(events):
    return [
        (e["type"], e["actor"], e["reason"], e["from_status"], e["to_status"]) for e in events
    ]


@pytest.mark.parametrize("run", ["working", "recorded-finished"])
def test_cancel_running_stops_and_releases(core, store, runner, run):
    order_id = _running(core, runner)
    history = list(_DISPATCHED)
    if run == "recorded-finished":
        runner.poll_returns(Poll("finished", None))
        runner.collect_returns(Outputs(f"factory/{order_id}", f"/factory-root/{order_id}/work"))
        core.observe_order("core", order_id)
        history.append("run_finished")
    assert _types(store, order_id) == history, f"setup: a {run} running order"
    calls_before = len(_calls(runner))
    runner.read_committed = lambda i: (store.read_order(i)["status"], _types(store, i))

    result = core.cancel_order("operator", order_id)

    assert result == "cancelled", f"cancel of a running order returns cancelled, got {result!r} (FR-012)"
    calls = _calls(runner)[calls_before:]
    assert calls == ["cancel", "save_transcripts", "release"], (
        f"cancel of a running order ({run}) must call the runner's cancel, save_transcripts then "
        f"release, once each, got {calls} (FR-012)"
    )
    assert runner.arguments == [
        ("cancel", order_id, HANDLE),
        ("release", order_id, HANDLE, FIELDS["launch_description"]),
    ], f"cancel and release act on this order's handle and sealed launch, got {runner.arguments} (FR-012)"
    assert runner.committed[0] == ("cancel", "cancelled", [*history, "cancelled"]), (
        f"cancelled must be committed before the runner is called, saw {runner.committed[0]} (FR-012)"
    )
    added = _described(store.read_events(order_id)[len(history) :])
    assert added == [
        ("cancelled", "operator", None, "running", "cancelled"),
        ("usage_missing", "core", "TRANSCRIPT_ABSENT", "cancelled", "cancelled"),
        ("released", "core", None, "cancelled", "cancelled"),
    ], f"one cancelled, the default usage_missing, then one released, added {added} (FR-012, FR-013)"
    assert store.read_order(order_id)["status"] == "cancelled", "the order stays cancelled (FR-012)"

    sealed_id, _ = _sealed(core)
    calls_before = len(_calls(runner))
    assert core.cancel_order("operator", sealed_id) == "cancelled", "cancel of a sealed order (FR-012)"
    calls = _calls(runner)[calls_before:]
    assert calls == [], f"cancel of a sealed order calls no runner, got {calls} (FR-012)"
    assert _types(store, sealed_id) == ["created", "sealed", "cancelled"], (
        f"a sealed order has no run to release, got {_types(store, sealed_id)} (FR-012)"
    )


def _set_model(store_root, order_id, model):
    def change(request):
        request["launch_description"]["model"] = model
        return request

    raw_db.edit_sealed_request(store_root, order_id, change)


@pytest.mark.parametrize(
    ("fault", "failure", "code", "attempted"),
    [
        ("cancel-raises", "stop_unconfirmed", "STOP_UNCONFIRMED", ["cancel"]),
        ("release-raises", "teardown_incomplete", "TEARDOWN_INCOMPLETE", ["cancel", "save_transcripts", "release"]),
        ("tampered-request", "teardown_incomplete", "TEARDOWN_INCOMPLETE", ["cancel"]),
    ],
    ids=["cancel-raises", "release-raises", "tampered-request"],
)
def test_cancel_reports_a_teardown_that_did_not_finish(
    core, store, store_root, runner, fault, failure, code, attempted
):
    order_id = _running(core, runner)
    if fault == "cancel-raises":
        runner.raise_on_cancel(RuntimeError(CANARY))
    elif fault == "release-raises":
        runner.raise_on_release(RuntimeError(CANARY))
    else:
        _set_model(store_root, order_id, "model-y")
    calls_before = len(_calls(runner))

    try:
        result = core.cancel_order("operator", order_id)
    except FactoryError as error:
        raised = error
    else:
        pytest.fail(f"cancel with {fault} must raise {code}, returned {result!r} (FR-012)")

    assert str(raised.code) == code, f"cancel with {fault} must raise {code}, raised {raised.code} (FR-012)"
    assert (raised.__cause__, raised.__context__) == (None, None), (
        f"the {code} error must have no chain, got cause={raised.__cause__!r} "
        f"context={raised.__context__!r} (contracts/core-operations.md, cancel_order: "
        "built outside any `except` block)"
    )
    assert CANARY not in "".join(traceback.format_exception(raised)), (
        "no runner exception text in the raised error (SC-003)"
    )
    calls = _calls(runner)[calls_before:]
    assert calls == attempted, f"cancel with {fault}: expected runner calls {attempted}, got {calls} (FR-012)"
    assert store.read_order(order_id)["status"] == "cancelled", (
        f"the order stays cancelled when {fault} (FR-012)"
    )
    added = _described(store.read_events(order_id)[len(_DISPATCHED) :])
    # The default save records its one usage_missing whenever teardown got as far as saving.
    saved = [("usage_missing", "core", "TRANSCRIPT_ABSENT", "cancelled", "cancelled")]
    saved = saved if "save_transcripts" in attempted else []
    assert added == [
        ("cancelled", "operator", None, "running", "cancelled"),
        *saved,
        (failure, "core", code, "cancelled", "cancelled"),
    ], f"cancel with {fault}: one cancelled then one {failure}, added {added} (FR-012)"

    if fault == "tampered-request":
        _set_model(store_root, order_id, "model-x")
    runner.stop_raising()
    calls_before = len(_calls(runner))

    observed = core.observe_order("core", order_id)

    assert observed == {"status": "cancelled", "run": None, "last_activity": None}, (
        f"observing the cancelled order after {fault}: got {observed!r} (FR-013)"
    )
    calls = _calls(runner)[calls_before:]
    # A teardown that stopped before saving saves on the retry; one that saved does not record again.
    retried = ["cancel", "save_transcripts", "release"]
    assert calls == retried, (
        f"the next observation must finish the teardown after {fault}, got {calls} (FR-013)"
    )
    types = _types(store, order_id)
    # The one usage_missing lands before the failure when the first attempt saved, else on the retry.
    teardown = [*(["usage_missing"] if saved else []), failure, *([] if saved else ["usage_missing"])]
    assert types == [*_DISPATCHED, "cancelled", *teardown, "released"], (
        f"cancelled, {failure}, one usage_missing and released are recorded once each, got {types} "
        "(FR-013, FR-015)"
    )
    export = io.StringIO()
    store.export_events(export)
    stored = b"".join(path.read_bytes() for path in sorted(store_root.rglob("*")) if path.is_file())
    assert CANARY.encode() not in stored and CANARY not in export.getvalue(), (
        "no runner exception text in the store or export (SC-003)"
    )


def _teardown_order(core):
    teardown = getattr(core, "teardown_order", None)
    assert callable(teardown), (
        "OrderCore.teardown_order(actor, order_id) must exist and release a finished or ended run "
        "(FR-014)"
    )
    return teardown


def _refused_teardown(core, actor, order_id, code, why):
    teardown = _teardown_order(core)
    try:
        result = teardown(actor, order_id)
    except FactoryError as error:
        assert str(error.code) == code, f"{why}: must raise {code}, raised {error.code}"
        return error
    pytest.fail(f"{why}: must raise {code}, returned {result!r}")


def _added(store, order_id, before):
    """Events written since ``before``, without the actor, which no requirement fixes here."""
    return [
        (e["type"], e["reason"], e["from_status"], e["to_status"])
        for e in store.read_events(order_id)[before:]
    ]


def _finished(core, store, runner):
    order_id = _running(core, runner)
    runner.poll_returns(Poll("finished", None))
    runner.collect_returns(Outputs(f"factory/{order_id}", f"/factory-root/{order_id}/work"))
    core.observe_order("core", order_id)
    assert _types(store, order_id) == [*_DISPATCHED, "run_finished"], "setup: the finish is recorded"
    return order_id


def _assert_no_leak(error, store, store_root):
    assert (error.__cause__, error.__context__) == (None, None), (
        f"the {error.code} error must carry no runner exception, got cause={error.__cause__!r} "
        f"context={error.__context__!r} (SC-003)"
    )
    export = io.StringIO()
    store.export_events(export)
    stored = b"".join(path.read_bytes() for path in sorted(store_root.rglob("*")) if path.is_file())
    assert CANARY not in "".join(traceback.format_exception(error)), (
        "no runner exception text in the raised error (SC-003)"
    )
    assert CANARY.encode() not in stored and CANARY not in export.getvalue(), (
        "no runner exception text in the store or export (SC-003)"
    )


def _script_work(runner, verifier, order_id, exit_code=0):
    """A branch that meets the predicate, apart from the verify command's ``exit_code``."""
    repo, base, branch = FIELDS["repo"], FIELDS["base_sha"], "factory/x"
    tip = "c" * 40
    runner.collect_returns(Outputs(branch, f"/factory-root/{order_id}/work"))
    verifier.answer("head", (repo, branch), tip)
    verifier.answer("is_ancestor", (repo, base, tip), True)
    verifier.answer("count_commits", (repo, base, tip), 1)
    for path in ("tasks.md", "report.md"):
        verifier.answer("file_kind", (repo, tip, path), "file")
        verifier.answer("file_size", (repo, tip, path), 64)
    verifier.answer("read_file", (repo, tip, "tasks.md"), "- [x] T1 one\n")
    verifier.answer("run_commands", (order_id,), [CommandResult("ran", exit_code, 7)])


def _verified(core, store, runner, verifier, outcome):
    order_id = _finished(core, store, runner)
    _script_work(runner, verifier, order_id, {"delivered": 0, "partial": 1}[outcome])
    status = core.verify_order("core", order_id)["status"]
    assert status == outcome, f"setup: the order must verify {outcome}, got {status}"
    return order_id


def _torn_down(teardown, actor, order_id, why):
    try:
        return teardown(actor, order_id)
    except FactoryError as error:
        pytest.fail(f"{why}: teardown must be accepted, raised {error.code} (006 FR-014)")


def _check_teardown_of_a_verified_order(core, store, store_root, runner, verifier, outcome):
    """Release only, recorded once; a failed release is recorded and a later call retries it."""
    released = [("released", None, outcome, outcome)]
    absent = ("usage_missing", "TRANSCRIPT_ABSENT", outcome, outcome)
    order_id = _verified(core, store, runner, verifier, outcome)
    teardown = _teardown_order(core)
    before = len(_types(store, order_id))
    calls_before = len(_calls(runner))
    arguments_before = len(runner.arguments)

    result = _torn_down(teardown, "operator", order_id, f"a {outcome} order with a handle")

    assert result == outcome, (
        f"teardown returns the order's status {outcome}, got {result!r} (006 FR-014)"
    )
    calls = _calls(runner)[calls_before:]
    assert calls == ["save_transcripts", "release"], (
        f"a {outcome} order is saved and released, never cancelled, got {calls} (006 FR-014)"
    )
    arguments = runner.arguments[arguments_before:]
    assert arguments == [("release", order_id, HANDLE, FIELDS["launch_description"])], (
        f"release gets this order's handle and sealed launch, got {arguments} (006 FR-014)"
    )
    added = _added(store, order_id, before)
    assert added == [absent, *released], (
        f"a completed teardown adds the default usage_missing and one released and keeps "
        f"{outcome}, added {added} "
        "(006 FR-014)"
    )

    before = len(_types(store, order_id))
    calls_before = len(_calls(runner))

    again = _torn_down(teardown, "core", order_id, f"a released {outcome} order")

    calls = _calls(runner)[calls_before:]
    added = _added(store, order_id, before)
    assert (again, calls, added) == (outcome, [], []), (
        f"a second teardown of a {outcome} order changes nothing, got {(again, calls, added)} "
        "(006 FR-014, 005 FR-015)"
    )

    stuck_id = _verified(core, store, runner, verifier, outcome)
    runner.raise_on_release(RuntimeError(CANARY))
    before = len(_types(store, stuck_id))
    calls_before = len(_calls(runner))
    why = f"a release of a {outcome} order that cannot complete (006 FR-014)"

    error = _refused_teardown(core, "core", stuck_id, "TEARDOWN_INCOMPLETE", why)

    _assert_no_leak(error, store, store_root)
    calls = _calls(runner)[calls_before:]
    assert calls == ["save_transcripts", "release"], (
        f"{why}: only save_transcripts and release are attempted, got {calls}"
    )
    added = _added(store, stuck_id, before)
    assert added == [absent, ("teardown_incomplete", "TEARDOWN_INCOMPLETE", outcome, outcome)], (
        f"{why}: one teardown_incomplete and no released, added {added}"
    )

    runner.stop_raising()
    before = len(_types(store, stuck_id))
    calls_before = len(_calls(runner))

    retried = _torn_down(teardown, "core", stuck_id, f"the retry on a {outcome} order")

    calls = _calls(runner)[calls_before:]
    added = _added(store, stuck_id, before)
    # The retry saves again; the usage_missing it would add is already recorded, so only released is new.
    assert (retried, calls, added) == (outcome, ["save_transcripts", "release"], released), (
        f"a later call retries the release, got {(retried, calls, added)} (006 FR-014)"
    )


def test_teardown_of_a_finished_run(core, store, store_root, runner, verifier):
    _check_teardown_of_a_verified_order(core, store, store_root, runner, verifier, "delivered")


def test_teardown_of_a_verified_order_and_refusal_of_a_running_one(
    core, store, store_root, runner, verifier
):
    for outcome in ("partial", "delivered"):
        _check_teardown_of_a_verified_order(core, store, store_root, runner, verifier, outcome)

    unfinished = _running(core, runner)
    finished = _finished(core, store, runner)
    uncollected = _finished(core, store, runner)
    runner.collect_returns(Outputs("factory/x", None))
    with pytest.raises(FactoryError) as unavailable:
        core.verify_order("core", uncollected)
    assert str(unavailable.value.code) == "OUTPUTS_UNAVAILABLE", "setup: the verify attempt fails"

    running = [
        ("not recorded finished", unfinished),
        ("recorded finished and never verified", finished),
        ("whose verify attempt failed", uncollected),
    ]
    for case, order_id in running:
        why = f"teardown of a running order {case} (006 FR-014)"
        assert store.read_order(order_id)["status"] == "running", f"setup: {why}"
        before = store.read_events(order_id)
        calls_before = len(_calls(runner))

        _refused_teardown(core, "operator", order_id, "INVALID_TRANSITION", why)

        calls = _calls(runner)[calls_before:]
        assert calls == [], f"{why}: a refusal makes 0 runner calls, got {calls}"
        assert store.read_events(order_id) == before, f"{why}: a refusal records nothing"


def _draft(core, store, runner):
    return core.create_order("operator", dict(FIELDS))


def _only_sealed(core, store, runner):
    order_id, _ = _sealed(core)
    return order_id


def _unfinished(core, store, runner):
    return _running(core, runner)


def _unknown(core, store, runner):
    return UNKNOWN_ID


@pytest.mark.parametrize(
    ("build", "actor", "code", "requirement"),
    [
        pytest.param(_finished, "model", "INVALID_ACTOR", "FR-014", id="model"),
        pytest.param(_finished, None, "INVALID_ACTOR", "FR-014; Edge Cases", id="no-actor"),
        pytest.param(_unknown, "operator", "ORDER_NOT_FOUND", "Edge Cases", id="unknown-id"),
        pytest.param(_draft, "operator", "INVALID_TRANSITION", "FR-014", id="draft"),
        pytest.param(_only_sealed, "operator", "INVALID_TRANSITION", "FR-014", id="sealed"),
        pytest.param(_unfinished, "operator", "INVALID_TRANSITION", "FR-014", id="unfinished-running"),
        pytest.param(
            _finished,
            "operator",
            "INVALID_TRANSITION",
            "006 FR-014",
            id="finished-unverified-running",
        ),
    ],
)
def test_teardown_refusals(core, store, runner, build, actor, code, requirement):
    order_id = build(core, store, runner)
    exists = build is not _unknown
    before = store.read_events(order_id) if exists else []
    calls_before = len(_calls(runner))
    why = f"teardown by {actor!r} of {build.__name__.lstrip('_')} ({requirement})"

    _refused_teardown(core, actor, order_id, code, why)

    calls = _calls(runner)[calls_before:]
    assert calls == [], f"{why}: a refusal makes 0 runner calls, got {calls}"
    if exists:
        assert store.read_events(order_id) == before, f"{why}: a refusal records nothing"


def _end(store, order_id, status, reason=None):
    """Commit the end of an order as another caller would, with no teardown."""
    order = store.read_order(order_id)
    record = {**order, "status": status, "reason": reason}
    event = {
        "type": status,
        "actor": "core",
        "reason": reason,
        "from_status": order["status"],
        "to_status": status,
    }
    seed_commit(store, order_id, record, event)


def _run_failed(core, store, runner):
    order_id = _running(core, runner)
    runner.poll_returns(Poll("failed", None))
    core.observe_order("core", order_id)
    return order_id


def _cancelled_with_handle(core, store, runner):
    order_id = _running(core, runner)
    _end(store, order_id, "cancelled")
    return order_id


def _late_handle(core, store, runner):
    """The order is failed while its launch is still in flight, so the handle arrives late."""
    runner.launch_returns(HANDLE)
    order_id, sealed_hash = _sealed(core)
    runner.hook = lambda: _end(store, order_id, "failed", "LAUNCH_NOT_FOUND")
    core.dispatch("operator", order_id, {"request_hash": sealed_hash, "source": "operator_signal"})
    assert _types(store, order_id)[-1] == "late_handle", "setup: the handle arrived late"
    return order_id


def _failed_without_handle(core, store, runner):
    runner.raise_on_launch(RuntimeError("launch outcome unknown"))
    order_id, sealed_hash = _sealed(core)
    with pytest.raises(FactoryError):
        core.dispatch("operator", order_id, {"request_hash": sealed_hash, "source": "operator_signal"})
    core.resolve("core", order_id)  # the fake's lookup finds nothing
    return order_id


@pytest.mark.parametrize(
    ("build", "status", "has_handle"),
    [
        pytest.param(_run_failed, "failed", True, id="failed"),
        pytest.param(_cancelled_with_handle, "cancelled", True, id="cancelled"),
        pytest.param(_late_handle, "failed", True, id="late-handle"),
        pytest.param(_failed_without_handle, "failed", False, id="failed-without-handle"),
    ],
)
def test_teardown_of_a_terminal_order(core, store, store_root, runner, build, status, has_handle):
    order_id = build(core, store, runner)
    order = store.read_order(order_id)
    assert (order["status"], bool(order["response"])) == (status, has_handle), "setup: the order"
    assert "released" not in _types(store, order_id), "setup: nothing is released yet"
    teardown = _teardown_order(core)
    before = len(_types(store, order_id))
    calls_before = len(_calls(runner))

    if not has_handle:
        why = f"teardown of a {status} order with no handle (FR-014)"
        _refused_teardown(core, "operator", order_id, "INVALID_TRANSITION", why)
        calls, added = _calls(runner)[calls_before:], _added(store, order_id, before)
        assert (calls, added) == ([], []), f"{why}: no runner call or event, got {(calls, added)}"
        return

    runner.raise_on_cancel(RuntimeError(CANARY))
    why = f"an unconfirmed stop of a {status} order (FR-014)"

    error = _refused_teardown(core, "operator", order_id, "STOP_UNCONFIRMED", why)

    _assert_no_leak(error, store, store_root)
    calls = _calls(runner)[calls_before:]
    assert calls == ["cancel"], f"{why}: release is never called, got {calls} (FR-014)"
    added = _added(store, order_id, before)
    assert added == [("stop_unconfirmed", "STOP_UNCONFIRMED", status, status)], (
        f"{why}: one stop_unconfirmed and no released, added {added} "
        "(contracts/core-operations.md, teardown_order)"
    )

    runner.stop_raising()
    runner.raise_on_release(RuntimeError(CANARY))
    before = len(_types(store, order_id))
    calls_before = len(_calls(runner))
    why = f"a release of a {status} order that cannot complete (FR-014)"

    error = _refused_teardown(core, "core", order_id, "TEARDOWN_INCOMPLETE", why)

    _assert_no_leak(error, store, store_root)
    calls = _calls(runner)[calls_before:]
    assert calls == ["cancel", "save_transcripts", "release"], (
        f"{why}: cancel comes before release, got {calls} (FR-014)"
    )
    added = _added(store, order_id, before)
    assert added == [
        ("usage_missing", "TRANSCRIPT_ABSENT", status, status),
        ("teardown_incomplete", "TEARDOWN_INCOMPLETE", status, status),
    ], (
        f"{why}: the default usage_missing, one teardown_incomplete and no released, added {added} "
        "(Edge Cases: teardown cannot complete)"
    )

    runner.stop_raising()
    _set_model(store_root, order_id, "model-y")
    before = len(_types(store, order_id))
    calls_before = len(_calls(runner))
    why = f"teardown of a {status} order whose sealed request was altered (Edge Cases)"

    _refused_teardown(core, "operator", order_id, "HASH_MISMATCH", why)

    calls = _calls(runner)[calls_before:]
    assert "release" not in calls, f"{why}: an altered request is never released with, got {calls}"
    added = _added(store, order_id, before)
    assert added == [], (
        f"{why}: no released, and teardown_incomplete is not recorded twice, added {added} (FR-015)"
    )

    _set_model(store_root, order_id, "model-x")
    arguments_before = len(runner.arguments)
    calls_before = len(_calls(runner))

    result = teardown("operator", order_id)

    assert result == status, (
        f"teardown returns the order's status {status}, got {result!r} (contracts/core-operations.md)"
    )
    calls = _calls(runner)[calls_before:]
    assert calls == ["cancel", "save_transcripts", "release"], (
        f"a {status} order is cancelled, saved, then released, got {calls} (FR-014)"
    )
    arguments = runner.arguments[arguments_before:]
    assert arguments == [
        ("cancel", order_id, HANDLE),
        ("release", order_id, HANDLE, FIELDS["launch_description"]),
    ], f"cancel and release act on this order's handle and sealed launch, got {arguments} (FR-014)"
    added = _added(store, order_id, before)
    assert added == [("released", None, status, status)], (
        f"a completed teardown adds one released event, added {added} (FR-013)"
    )


def test_teardown_incomplete_dedupes_per_type_and_reason(core, store, runner):
    """FR-014: a teardown_incomplete is recorded once per (type, reason), not once per type."""
    order_id = _run_failed(core, store, runner)
    teardown = _teardown_order(core)

    def incomplete():
        return [
            e["reason"] for e in store.read_events(order_id) if e["type"] == "teardown_incomplete"
        ]

    runner.raise_on_release(RuntimeError(CANARY))
    _refused_teardown(core, "operator", order_id, "TEARDOWN_INCOMPLETE", "a release that fails")
    assert incomplete() == ["TEARDOWN_INCOMPLETE"], (
        f"setup: one teardown_incomplete with reason TEARDOWN_INCOMPLETE, got {incomplete()}"
    )

    runner.stop_raising()
    runner.raise_on_save_transcripts(RunnerError())
    _refused_teardown(core, "operator", order_id, "TRANSCRIPT_NOT_SAVED", "a save that fails")
    assert incomplete() == ["TEARDOWN_INCOMPLETE", "TRANSCRIPT_NOT_SAVED"], (
        "an earlier TEARDOWN_INCOMPLETE must not hide a later TRANSCRIPT_NOT_SAVED: each reason "
        f"is recorded once, got {incomplete()} (FR-014)"
    )

    before = len(_types(store, order_id))
    runner.raise_on_save_transcripts(RunnerError())
    _refused_teardown(core, "operator", order_id, "TRANSCRIPT_NOT_SAVED", "a second failed save")
    assert incomplete() == ["TEARDOWN_INCOMPLETE", "TRANSCRIPT_NOT_SAVED"], (
        f"a second TRANSCRIPT_NOT_SAVED failure adds no event, got {incomplete()} (FR-014)"
    )
    added = _added(store, order_id, before)
    assert added == [], f"a repeated failure adds no event of any kind, added {added} (FR-014)"

    runner.raise_on_release(RuntimeError(CANARY))
    _refused_teardown(core, "operator", order_id, "TEARDOWN_INCOMPLETE", "a repeated bad release")
    assert incomplete() == ["TEARDOWN_INCOMPLETE", "TRANSCRIPT_NOT_SAVED"], (
        f"a repeated TEARDOWN_INCOMPLETE still adds no event, got {incomplete()} (FR-014)"
    )

    runner.stop_raising()
    assert teardown("operator", order_id) == "failed", "once the causes are fixed teardown finishes"
    assert _types(store, order_id).count("released") == 1, "the order is released exactly once"
