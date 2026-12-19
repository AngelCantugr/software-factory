"""One order's run recorded once, however many callers and conflicts there are (005 FR-015, SC-002).

Expected values are written out from spec.md (FR-009, FR-012, FR-013, FR-015, SC-002) and the
core-operations contract.
"""

import json
import queue
import threading

import pytest

from software_factory.core import OrderCore
from software_factory.errors import FactoryError, StoreConflict
from software_factory.runner import Poll
from software_factory.sqlite_store import SqliteStore
from tests.fakes.runner import FakeRunner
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
TIMEOUT = 30
_DISPATCHED = ["created", "sealed", "dispatched", "launched"]
_OBSERVED_CANCELLED = {"status": "cancelled", "run": None, "last_activity": None}


class GatedRunner(FakeRunner):
    """FakeRunner whose ``release`` can be held open, so that several teardowns overlap."""

    def __init__(self, log_path):
        super().__init__(log_path)
        self.gate = None
        self.entered_release = threading.Semaphore(0)

    def release(self, order_id, handle, launch_description):
        result = super().release(order_id, handle, launch_description)
        self.entered_release.release()
        if self.gate is not None:
            # Longer than the test's own waits, so the test reports the stall, not this call.
            self.gate.wait(TIMEOUT * 2)
        return result


@pytest.fixture
def runner(tmp_path):
    return GatedRunner(tmp_path / "runner-calls.jsonl")


@pytest.fixture
def core(store_root, runner, fixed_clock, fixed_ids):
    return OrderCore(store_root, {"stub": runner}, clock=fixed_clock, ids=fixed_ids)


@pytest.fixture
def store(store_root, core):
    return SqliteStore(store_root)


def _running(core):
    order_id = core.create_order("operator", dict(FIELDS))
    sealed_hash = core.seal_order("operator", order_id)
    core.dispatch("operator", order_id, {"request_hash": sealed_hash, "source": "operator_signal"})
    return order_id


def _calls(runner):
    """Every runner call so far as ``(method, order_id)``, from the fake's durable log."""
    records = map(json.loads, runner.log_path.read_text().splitlines())
    return [(record["method"], record["order_id"]) for record in records]


def _types(store, order_id):
    return [event["type"] for event in store.read_events(order_id)]


def _start_together(call, count, results):
    """Start ``count`` threads that make ``call`` at once, each putting its outcome in ``results``."""
    barrier = threading.Barrier(count, timeout=TIMEOUT)

    def worker():
        try:
            barrier.wait()
            results.put(call())
        except FactoryError as refusal:
            results.put(str(refusal.code))
        except BaseException as crash:  # noqa: BLE001 - a crashed worker must fail the test
            results.put(f"CRASH {type(crash).__name__}: {crash}")

    threads = [threading.Thread(target=worker, daemon=True) for _ in range(count)]
    for thread in threads:
        thread.start()
    return threads


def _take(results, count):
    try:
        return [results.get(timeout=TIMEOUT) for _ in range(count)]
    except queue.Empty:
        pytest.fail(f"fewer than {count} calls returned within {TIMEOUT}s (SC-002)")


def test_twenty_concurrent_calls_record_once(core, store, runner):
    order_id = _running(core)
    other_id = _running(core)
    runner.poll_returns(Poll("running", None))
    runner.gate = threading.Event()
    cancelled, observed = queue.Queue(), queue.Queue()
    threads = []

    try:
        # Ten cancels race for the transition; the winner is then held inside `release`.
        threads += _start_together(
            lambda: core.cancel_order("operator", order_id), 10, cancelled
        )
        refused = _take(cancelled, 9)
        assert runner.entered_release.acquire(timeout=TIMEOUT), (
            "the cancel that commits cancelled must go on to release (FR-012)"
        )
        # Ten observes meet an order that still owes its teardown, so all eleven record it at once.
        threads += _start_together(lambda: core.observe_order("core", order_id), 10, observed)
        for number in range(10):
            assert runner.entered_release.acquire(timeout=TIMEOUT), (
                f"each observe of a cancelled order with no released event must retry the "
                f"release, only {number} of 10 did (FR-013)"
            )
    finally:
        runner.gate.set()
        for thread in threads:
            thread.join(TIMEOUT)

    assert not any(thread.is_alive() for thread in threads), "a concurrent call hung (SC-002)"
    outcomes = sorted(refused + _take(cancelled, 1))
    assert outcomes == ["INVALID_TRANSITION"] * 9 + ["cancelled"], (
        f"of 10 concurrent cancels one makes the transition and 9 are refused, got {outcomes} "
        f"(FR-015, SC-002)"
    )
    observations = _take(observed, 10)
    assert observations == [_OBSERVED_CANCELLED] * 10, (
        f"every observe of the cancelled order returns it without failing, got {observations} "
        f"(FR-009, FR-013)"
    )
    history = [*_DISPATCHED, "cancelled", "usage_missing", "released"]
    assert _types(store, order_id) == history, (
        f"20 concurrent calls leave exactly 1 cancelled transition, 1 usage_missing and 1 released "
        f"event, got "
        f"{_types(store, order_id)} (FR-015, SC-002)"
    )

    calls = _calls(runner)
    for _ in range(10):
        assert core.observe_order("core", order_id) == _OBSERVED_CANCELLED, (
            "a repeated observe of a released order returns it unchanged (FR-009)"
        )
        try:
            outcome = core.cancel_order("operator", order_id)
        except FactoryError as refusal:
            outcome = str(refusal.code)
        assert outcome == "INVALID_TRANSITION", (
            f"a repeated cancel is refused, got {outcome!r} (FR-012)"
        )

    assert _calls(runner) == calls, (
        f"repeated calls on a released order call no runner, added {_calls(runner)[len(calls):]} "
        f"(contracts/core-operations.md, observe_order: owes no teardown)"
    )
    assert _types(store, order_id) == history, (
        f"repeated calls add no event, got {_types(store, order_id)} (FR-015, SC-002)"
    )
    stops = [c for c in _calls(runner) if c[1] == other_id and c[0] in ("cancel", "release")]
    assert stops == [], f"the other running order is never stopped or released, got {stops} (SC-002)"
    assert store.read_order(other_id)["status"] == "running", "the other order stays running (SC-002)"
    assert _types(store, other_id) == _DISPATCHED, "the other order gets no event (SC-002)"


@pytest.mark.parametrize("committed_meanwhile", ["stop_unconfirmed", "released"])
def test_conflict_while_recording_release(core, store, runner, monkeypatch, committed_meanwhile):
    """Another caller commits between the read and the write of ``released``."""
    order_id = _running(core)
    commit = SqliteStore.commit
    after_rival = []
    conflicts = []

    def commit_after_a_rival(self, *args, **kwargs):
        _, _, event, _ = args
        if event["type"] != "released" or after_rival:
            return commit(self, *args, **kwargs)
        after_rival.append(None)  # set first: the rival's own commit comes back through here
        reason = "STOP_UNCONFIRMED" if committed_meanwhile == "stop_unconfirmed" else None
        rival = {
            "type": committed_meanwhile,
            "actor": "core",
            "reason": reason,
            "from_status": "cancelled",
            "to_status": "cancelled",
        }
        seed_commit(store, order_id, store.read_order(order_id), rival)
        after_rival[0] = (store.read_order(order_id)["version"], store.read_events(order_id))
        try:
            return commit(self, *args, **kwargs)
        except StoreConflict:
            conflicts.append(event["type"])
            raise

    monkeypatch.setattr(SqliteStore, "commit", commit_after_a_rival)
    calls_before = len(_calls(runner))

    try:
        result = core.cancel_order("operator", order_id)
    except FactoryError as error:
        pytest.fail(
            f"a conflict while recording released turned a successful cancel into {error.code} "
            f"(contracts/core-operations.md: never into INVALID_TRANSITION)"
        )

    assert conflicts == ["released"], f"setup: the released write must conflict, got {conflicts}"
    assert result == "cancelled", f"the cancel still returns cancelled, got {result!r} (FR-012)"
    calls = _calls(runner)[calls_before:]
    assert calls == [
        ("cancel", order_id),
        ("save_transcripts", order_id),
        ("release", order_id),
    ], (
        f"a conflict while recording must not repeat a runner call, got {calls} "
        f"(contracts/core-operations.md)"
    )
    events = _types(store, order_id)
    expected = [*_DISPATCHED, "cancelled", "usage_missing", committed_meanwhile]
    if committed_meanwhile != "released":
        expected.append("released")
    assert events == expected, (
        f"one cancelled transition and exactly 1 released event after the conflict, got {events} "
        f"(FR-015)"
    )
    if committed_meanwhile == "released":
        version, rival_events = after_rival[0]
        assert (store.read_order(order_id)["version"], store.read_events(order_id)) == (
            version,
            rival_events,
        ), "nothing is written once released exists (contracts/core-operations.md)"
