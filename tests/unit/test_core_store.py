"""OrderCore runs on the SQLite store: one database file, options forwarded, seal in one step
(FR-001, FR-002, FR-003)."""

import pytest

from software_factory.core import OrderCore
from software_factory.errors import FactoryError, ReasonCode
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


class _Runner:
    def launch(self, order_id, launch_description):
        return "handle"

    def lookup(self, order_id):
        return None


def test_core_runs_on_sqlite_store(store_root, fixed_clock, fixed_ids):
    points = []
    core = OrderCore(
        store_root,
        {"stub": _Runner()},
        clock=fixed_clock,
        ids=fixed_ids,
        store_options={"wait_seconds": 7, "fault": points.append},
    )
    order_id = core.create_order("model", dict(FIELDS))

    assert (store_root / "factory.db").is_file(), "the store is one database file (FR-001)"
    assert not [p for p in store_root.iterdir() if p.name.startswith("ord_")], (
        "no per-order directory is created (FR-001)"
    )
    assert points == [
        "init:before",
        "init:after",
        "create_order:before",
        "create_order:after",
    ], (
        f"the fault option reaches the store, got {points!r}"
    )

    points.clear()
    sealed_hash = core.seal_order("operator", order_id)

    assert points == ["commit:before", "commit:after"], (
        f"seal is one store step, request included (FR-003), got {points!r}"
    )
    assert raw_db.request_body(store_root, order_id) is not None
    assert core.get_order("operator", order_id)["status"] == "sealed"
    assert sealed_hash.startswith("sha256:")


def test_wait_seconds_option_is_validated_by_the_store(store_root):
    with pytest.raises(FactoryError) as caught:
        OrderCore(store_root, {}, store_options={"wait_seconds": 0})
    assert caught.value.code == ReasonCode.INVALID_FIELD
