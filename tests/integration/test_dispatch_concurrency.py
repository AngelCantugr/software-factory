"""Concurrent dispatch: one launch per order, and the launch log joins the event history
(FR-008, SC-001, SC-002). Expected values come from the spec, never from the core."""

import json
import threading

import pytest

from software_factory.core import OrderCore
from software_factory.errors import FactoryError
from software_factory.sqlite_store import SqliteStore as Store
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
TIMEOUT = 60


@pytest.fixture
def runner(tmp_path):
    return FakeRunner(tmp_path / "runner-calls.jsonl")


@pytest.fixture
def core(store_root, runner, fixed_clock, fixed_ids):
    return OrderCore(store_root, {"stub": runner}, clock=fixed_clock, ids=fixed_ids)


def make_sealed(core):
    order_id = core.create_order("model", dict(FIELDS))
    return order_id, core.seal_order("operator", order_id)


def dispatch_concurrently(core, targets):
    """Run one dispatch per (order_id, hash) in `targets` on its own thread, released together.

    Returns one outcome per target, in order: "ok" or the refusal's reason code.
    """
    barrier = threading.Barrier(len(targets), timeout=TIMEOUT)
    outcomes = [None] * len(targets)

    def worker(i, order_id, request_hash):
        try:
            barrier.wait()
            core.dispatch("operator", order_id, {"request_hash": request_hash, "source": "operator_signal"})
            outcomes[i] = "ok"
        except FactoryError as err:
            outcomes[i] = str(err.code)
        except BaseException as exc:  # a crashed worker must fail the test, not hang it
            outcomes[i] = f"CRASH {type(exc).__name__}: {exc}"

    threads = [
        threading.Thread(target=worker, args=(i, oid, h), daemon=True)
        for i, (oid, h) in enumerate(targets)
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join(TIMEOUT)
    assert not any(t.is_alive() for t in threads), "concurrent dispatches did not finish in time"
    return outcomes


def test_hundred_concurrent_dispatches_one_launch(core, runner, store_root):
    order_id, sealed_hash = make_sealed(core)

    outcomes = dispatch_concurrently(core, [(order_id, sealed_hash)] * 100)

    assert runner.launch_count(order_id) == 1, (
        f"100 concurrent dispatches must give exactly one launch, the fake's log shows "
        f"{runner.launch_count(order_id)} (FR-008, SC-001)"
    )
    assert outcomes.count("ok") == 1, f"exactly one dispatch succeeds, got {outcomes.count('ok')}"
    assert outcomes.count("ALREADY_DISPATCHED") == 99, (
        f"the other 99 are refused ALREADY_DISPATCHED (FR-008), got "
        f"{sorted(set(o for o in outcomes if o != 'ok'))!r} x{len(outcomes) - outcomes.count('ok')}"
    )
    assert Store(store_root).read_order(order_id)["status"] == "running"


def test_launch_log_joins_dispatched_events(core, runner, store_root):
    orders = [make_sealed(core) for _ in range(3)]

    outcomes = dispatch_concurrently(core, [t for t in orders for _ in range(8)])

    assert len(outcomes) == 24
    launches = []
    if runner.log_path.exists():
        with open(runner.log_path, encoding="utf-8") as log:
            records = map(json.loads, filter(str.strip, log))
            launches = [r for r in records if r["method"] == "launch"]
    assert len(launches) == 3, f"each of 3 orders is launched once, log has {len(launches)}"

    store = Store(store_root)
    for launch in launches:
        order_id = launch["order_id"]
        request = Store(store_root).read_request(order_id)
        dispatched = [e for e in store.read_events(order_id) if e["type"] == "dispatched"]
        assert len(dispatched) == 1, f"launch of {order_id} needs exactly one dispatched event"
        assert dispatched[0]["request_hash"] == request["request_hash"], (
            "dispatched.request_hash equals request.json's request_hash (SC-002)"
        )
        assert dispatched[0]["approval_source"] == "operator_signal", (
            "dispatched.approval_source is operator_signal (SC-002)"
        )
    assert {launch["order_id"] for launch in launches} == {oid for oid, _ in orders}


def test_second_dispatch_refused_while_launch_in_flight(core, runner):
    import time

    order_id, sealed_hash = make_sealed(core)
    runner.block_launch()
    result = {}

    def first():
        try:
            result["status"] = core.dispatch("operator", order_id, {"request_hash": sealed_hash, "source": "operator_signal"})
        except BaseException as exc:  # noqa: BLE001 - surfaced by the assertions below
            result["error"] = exc

    thread = threading.Thread(target=first, daemon=True)
    try:
        thread.start()
        deadline = time.monotonic() + TIMEOUT
        while runner.launch_count(order_id) < 1 and time.monotonic() < deadline:
            time.sleep(0.01)
        assert runner.launch_count(order_id) == 1, "dispatch A never reached the runner"

        second_done = {}

        def second():
            try:
                core.dispatch("operator", order_id, {"request_hash": sealed_hash, "source": "operator_signal"})
            except FactoryError as err:
                second_done["code"] = str(err.code)
            except BaseException as exc:  # noqa: BLE001
                second_done["code"] = f"CRASH {type(exc).__name__}: {exc}"

        refuser = threading.Thread(target=second, daemon=True)
        refuser.start()
        refuser.join(TIMEOUT)
        assert not refuser.is_alive(), "the second dispatch blocked behind the in-flight launch"
        assert second_done.get("code") == "ALREADY_DISPATCHED", second_done
        assert thread.is_alive(), "dispatch A must still be blocked in the runner"
    finally:
        runner.open_launch_gate()
        thread.join(TIMEOUT)

    assert not thread.is_alive(), "dispatch A did not finish after release"
    assert "error" not in result, f"dispatch A failed: {result.get('error')!r}"
    assert result["status"] == "running"
    assert runner.launch_count(order_id) == 1
