"""Cancelling an order (005 FR-012, FR-015): a running order's session is stopped and released
after `cancelled` is committed, and a teardown that does not finish is recorded and reported.

Expected values are written out from spec.md (FR-012, FR-015, SC-003, Edge Cases), the data-model
and the core-operations contract.
"""

import io
import json
import traceback

import pytest

from software_factory.core import OrderCore
from software_factory.errors import FactoryError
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
def core(store_root, runner, fixed_clock, fixed_ids):
    return OrderCore(store_root, {"stub": runner}, clock=fixed_clock, ids=fixed_ids)


@pytest.fixture
def store(store_root, core):
    return SqliteStore(store_root)


def _sealed(core):
    order_id = core.create_order("operator", dict(FIELDS))
    return order_id, core.seal_order("operator", order_id)


def _running(core, runner):
    runner.launch_returns(HANDLE)
    order_id, sealed_hash = _sealed(core)
    core.dispatch("operator", order_id, {"request_hash": sealed_hash})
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
    assert calls == ["cancel", "release"], (
        f"cancel of a running order ({run}) must call the runner's cancel then release, "
        f"once each, got {calls} (FR-012)"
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
        ("released", "core", None, "cancelled", "cancelled"),
    ], f"one cancelled then one released, added {added} (FR-012, FR-013)"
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
        ("release-raises", "teardown_incomplete", "TEARDOWN_INCOMPLETE", ["cancel", "release"]),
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
    assert added == [
        ("cancelled", "operator", None, "running", "cancelled"),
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
    assert calls == ["cancel", "release"], (
        f"the next observation must finish the teardown after {fault}, got {calls} (FR-013)"
    )
    types = _types(store, order_id)
    assert types == [*_DISPATCHED, "cancelled", failure, "released"], (
        f"cancelled, {failure} and released are recorded once each, got {types} (FR-013, FR-015)"
    )
    export = io.StringIO()
    store.export_events(export)
    stored = b"".join(path.read_bytes() for path in sorted(store_root.rglob("*")) if path.is_file())
    assert CANARY.encode() not in stored and CANARY not in export.getvalue(), (
        "no runner exception text in the store or export (SC-003)"
    )
