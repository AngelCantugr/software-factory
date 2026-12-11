"""verify_order (006 FR-001, FR-015, FR-016): the refusals, none of which looks or stores anything.

Expected codes are written out from spec.md FR-001 and FR-016. States are reached through the public
operations; ``closed`` has no operation yet, so its event is committed through the store.
"""

import pytest

from software_factory.core import OrderCore
from software_factory.errors import FactoryError, ReasonCode
from software_factory.runner import Outputs, Poll
from software_factory.sqlite_store import SqliteStore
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
STORED_TABLES = (*raw_db.TABLES, "verifications", "verification_checks", "verify_claims")


def _create(core, runner):
    return core.create_order("operator", dict(FIELDS))


def _sealed(core, runner):
    order_id = _create(core, runner)
    core.seal_order("operator", order_id)
    return order_id


def _dispatch(core, order_id):
    sealed_hash = core.seal_order("operator", order_id)
    core.dispatch("operator", order_id, {"request_hash": sealed_hash})


def _running(core, runner):
    runner.launch_returns(HANDLE)
    order_id = _create(core, runner)
    _dispatch(core, order_id)
    return order_id


def _launching(core, runner):
    order_id = _create(core, runner)
    runner.raise_on_launch(RuntimeError("boom"))
    with pytest.raises(FactoryError):
        _dispatch(core, order_id)
    return order_id


def _finished(core, runner):
    order_id = _running(core, runner)
    runner.poll_returns(Poll("finished", None))
    runner.collect_returns(Outputs("factory/x", None))
    core.observe_order("core", order_id)
    return order_id


def _failed(core, runner):
    order_id = _running(core, runner)
    runner.poll_returns(Poll("failed", None))
    core.observe_order("core", order_id)
    return order_id


def _cancelled(core, runner):
    order_id = _sealed(core, runner)
    core.cancel_order("operator", order_id)
    return order_id


def _closed(core, runner):
    order_id = _cancelled(core, runner)
    store = core._store
    order = store.read_order(order_id)
    event = {"type": "closed", "actor": "operator", "from_status": "cancelled", "to_status": "closed"}
    seed_commit(store, order_id, {**order, "status": "closed"}, event)
    return order_id


def _unknown(core, runner):
    return UNKNOWN_ID


def _stored(store_root):
    """Every row of every table, verification and claim tables included."""
    with raw_db.raw(store_root) as conn:
        return {t: conn.execute(f"SELECT * FROM {t} ORDER BY 1, 2").fetchall() for t in STORED_TABLES}


# (build the order, expected status, actor, whether a verifier is configured, expected refusal)
_REFUSALS = {
    # A finished order is the one a missing actor check would go on to verify.
    "actor-model": (_finished, "running", "model", True, ReasonCode.INVALID_ACTOR),
    "actor-none": (_finished, "running", None, True, ReasonCode.INVALID_ACTOR),
    "actor-unknown-string": (_finished, "running", "admin", True, ReasonCode.INVALID_ACTOR),
    "actor-before-existence": (_unknown, None, "model", True, ReasonCode.INVALID_ACTOR),
    "unknown-id": (_unknown, None, "core", True, ReasonCode.ORDER_NOT_FOUND),
    "draft": (_create, "draft", "core", True, ReasonCode.INVALID_TRANSITION),
    "sealed": (_sealed, "sealed", "operator", True, ReasonCode.INVALID_TRANSITION),
    "launching": (_launching, "launching", "core", True, ReasonCode.INVALID_TRANSITION),
    "running-not-finished": (_running, "running", "core", True, ReasonCode.INVALID_TRANSITION),
    "failed": (_failed, "failed", "core", True, ReasonCode.INVALID_TRANSITION),
    "cancelled": (_cancelled, "cancelled", "core", True, ReasonCode.INVALID_TRANSITION),
    "closed": (_closed, "closed", "core", True, ReasonCode.INVALID_TRANSITION),
    "status-before-outputs": (_create, "draft", "core", False, ReasonCode.INVALID_TRANSITION),
    "no-verifier": (_finished, "running", "core", False, ReasonCode.OUTPUTS_UNAVAILABLE),
}


@pytest.mark.parametrize(
    ("build", "status", "actor", "has_verifier", "expected"),
    list(_REFUSALS.values()),
    ids=list(_REFUSALS),
)
def test_refusals_store_nothing(
    tmp_path, store_root, fixed_clock, fixed_ids, build, status, actor, has_verifier, expected
) -> None:
    runner = FakeRunner(tmp_path / "runner-calls.jsonl")
    setup = OrderCore(store_root, {"stub": runner}, clock=fixed_clock, ids=fixed_ids)
    order_id = build(setup, runner)
    store = SqliteStore(store_root)
    if status is not None:
        order = store.read_order(order_id)
        assert order["status"] == status, f"setup: expected a {status} order"
    if build is _finished:
        types = [event["type"] for event in store.read_events(order_id)]
        assert "run_finished" in types, "setup: the run must be recorded finished"

    assert callable(getattr(OrderCore, "verify_order", None)), (
        f"OrderCore.verify_order(actor, order_id) must exist and refuse with {expected} (006 FR-001)"
    )
    verifier = FakeVerifier(tmp_path / "verifier-calls.jsonl")
    options = {"verifier": verifier} if has_verifier else {}
    core = OrderCore(store_root, {"stub": runner}, clock=fixed_clock, ids=fixed_ids, **options)

    stored_before = _stored(store_root)
    collects_before = runner.collect_count(order_id)
    try:
        returned = core.verify_order(actor, order_id)
    except FactoryError as refusal:
        assert refusal.code is expected, f"verify_order must be refused {expected}, got {refusal.code} (FR-001)"
    else:
        pytest.fail(f"verify_order must be refused {expected}, returned {returned!r} (FR-001)")

    assert runner.collect_count(order_id) == collects_before, "a refused verify makes 0 collect calls (FR-001)"
    assert verifier.run_commands_count(order_id) == 0, "a refused verify runs 0 commands (FR-001)"
    assert _stored(store_root) == stored_before, "a refused verify stores nothing (FR-001, FR-015)"
