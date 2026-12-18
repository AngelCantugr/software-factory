"""The core talks to its store only through the public seam operations (FR-009, SC-006).

The core's store is replaced by a guard that exposes exactly the operations the new store will
implement. Any other name (``lock``, ``reconcile``, a private helper) fails the call, so a core
that still reaches around the seam cannot pass.
"""

import re

import pytest

from software_factory.core import OrderCore
from software_factory.errors import FactoryError
from tests.support.seed import seed_commit

SEAM = frozenset(
    {
        "create_order",
        "read_order",
        "list_order_ids",
        "commit",
        "append_event",
        "clear_marker",
        "read_events",
        "read_request",
        "read_artefacts",
        "commit_artefacts",
        "claim_verification",
        "release_claim",
        "read_verification",
        "read_claim",
        "record_command_group",
    }
)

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


class SeamGuard:
    """Forwards the seam operations to a real store and refuses every other name."""

    def __init__(self, store):
        self._store = store
        self.calls = []

    def __getattr__(self, name):
        if name not in SEAM:
            raise AssertionError(f"the core reached around the store seam: {name!r}")
        operation = getattr(self._store, name)

        def call(*args, **kwargs):
            self.calls.append((name, args, kwargs))
            return operation(*args, **kwargs)

        return call


@pytest.fixture
def guarded(store_root, stub_runner, fixed_clock, fixed_ids):
    core = OrderCore(store_root, {"stub": stub_runner}, clock=fixed_clock, ids=fixed_ids)
    guard = SeamGuard(core._store)
    core._store = guard
    return core, guard


def _sealed(core):
    order_id = core.create_order("model", dict(FIELDS))
    return order_id, core.seal_order("operator", order_id)


def test_create_update_seal_use_public_store_operations(guarded):
    core, guard = guarded
    _, sealed_hash = _sealed(core)
    core.update_draft("model", core.create_order("model", {"repo": "r"}), {"intent": "x"})

    assert sealed_hash
    names = {name for name, _, _ in guard.calls}
    assert {"create_order", "commit", "read_order"} <= names
    commits = [(args, kwargs) for name, args, kwargs in guard.calls if name == "commit"]
    assert commits and all(
        len(args) == 4 for args, _ in commits
    ), "every commit passes the order id, record, event and expected version"
    sealed = [c for c in commits if c[0][2]["type"] == "sealed"]
    assert sealed and "request" in sealed[0][1], "seal writes the request inside its commit"


def test_dispatch_uses_public_store_operations(guarded, stub_runner):
    core, guard = guarded
    order_id, sealed_hash = _sealed(core)

    assert core.dispatch("operator", order_id, {"request_hash": sealed_hash, "source": "operator_signal"}) == "running"

    commits = [(args, kwargs) for name, args, kwargs in guard.calls if name == "commit"]
    dispatched = [c for c in commits if c[0][2]["type"] == "dispatched"]
    launched = [c for c in commits if c[0][2]["type"] == "launched"]
    assert dispatched and launched
    versions = {c[0][3] for c in commits}
    assert all(isinstance(v, int) for v in versions), "each phase passes its expected_version"
    # The phase that sets the marker and the phase that stores the handle read different versions.
    assert dispatched[0][0][3] < launched[0][0][3]

    assert core.get_order("core", order_id)["status"] == "running"
    with pytest.raises(FactoryError) as refused:  # a second dispatch is refused, and audited
        core.dispatch("operator", order_id, {"request_hash": sealed_hash, "source": "operator_signal"})
    assert refused.value.code == "ALREADY_DISPATCHED"
    audits = [(args, kwargs) for name, args, kwargs in guard.calls if name == "append_event"]
    assert audits, "the refusal is audited through append_event"
    assert all(len(args) == 3 for args, _ in audits), "the audit passes its expected_version"


def test_remaining_operations_use_public_store_operations(guarded, stub_runner, fixed_clock):
    core, guard = guarded
    order_id, sealed_hash = _sealed(core)

    # resolve: a launching order whose launcher is gone, settled by lookup
    store = guard._store
    record = store.read_order(order_id)
    seed_commit(
        store,
        order_id,
        {
            **record,
            "status": "launching",
            "approval": {"source": "operator_signal", "request_hash": sealed_hash,
                         "at": record["updated_at"]},
            "launch_attempt": {"pid": 2**22 + 12345, "process_token": "t",
                               "started_at": "2020-01-01T00:00:00+00:00"},
        },
        {"type": "dispatched", "actor": "operator", "reason": None,
         "from_status": "sealed", "to_status": "launching"},
    )
    assert core.resolve("core", order_id) == "failed"

    cancelled_id, _ = _sealed(core)
    assert core.cancel_order("operator", cancelled_id) == "cancelled"
    assert core.get_order("core", order_id)["status"] == "failed"
    assert [e["type"] for e in core.get_events("core", cancelled_id)][-1] == "cancelled"
    assert order_id in [o["order_id"] for o in core.list_orders("core")]

    # marker clearing goes through clear_marker: the order is cancelled while the launch is in
    # flight and the runner then fails, so only the marker is left to clear
    store = guard._store
    failing_id, failing_hash = _sealed(core)

    def cancel_then_fail(oid, description):
        cancelled = store.read_order(oid)
        seed_commit(
            store, oid, {**cancelled, "status": "cancelled"},
            {"type": "cancelled", "actor": "core", "from_status": "launching",
             "to_status": "cancelled"},
        )
        raise RuntimeError("runner down")

    core._runners["stub"].launch = cancel_then_fail
    with pytest.raises(FactoryError) as unknown:
        core.dispatch("operator", failing_id, {"request_hash": failing_hash, "source": "operator_signal"})
    assert unknown.value.code == "LAUNCH_OUTCOME_UNKNOWN"
    assert "clear_marker" in {name for name, _, _ in guard.calls}
    assert store.read_order(failing_id)["launch_attempt"] is None


def test_file_store_and_recovery_code_removed():
    # FR-003, FR-015: the file store, reconcile, last_commit and the recovered event are gone.
    from pathlib import Path

    root = Path(__file__).resolve().parents[2]
    assert not (root / "src" / "software_factory" / "store.py").exists()
    forbidden_in_src = ("reconcile", "last_commit", "recovered", "write_request", "order.lock")
    for path in (root / "src").rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        for word in forbidden_in_src:
            assert word not in text, f"{path.name} still names {word!r}"
        assert "software_factory.store" not in text and "import store" not in text, path.name
    me = Path(__file__).resolve()
    for path in (root / "tests").rglob("*.py"):
        if path == me:
            continue
        text = path.read_text(encoding="utf-8")
        assert not re.search(r"\bsoftware_factory(\.| import )store\b", text), (
            f"{path.name} names the removed file store"
        )
        assert ".reconcile(" not in text and "last_commit" not in text, path.name
        assert "write_request" not in text, path.name
