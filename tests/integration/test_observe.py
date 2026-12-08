"""Observing a run (005 FR-009): who may observe, and which orders can be observed.

Expected codes are written out from spec.md (FR-009, Edge Cases) and the core-operations contract,
which fixes the check order: actor, then existence, then status.
"""

import pytest

from software_factory.core import OrderCore
from software_factory.errors import FactoryError, ReasonCode
from software_factory.sqlite_store import SqliteStore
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
UNKNOWN_ID = "ord_" + "f" * 16


@pytest.fixture
def runner(tmp_path):
    return FakeRunner(tmp_path / "runner-calls.jsonl")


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
