"""Tamper detection at dispatch: the request hash is recomputed from the stored sealed fields
(FR-006, US1). Expected values are written out from the spec."""

import json

import pytest

from software_factory.core import OrderCore
from software_factory.errors import FactoryError
from software_factory.store import Store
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


def test_tampered_model_refused(store_root, tmp_path, fixed_clock, fixed_ids):
    runner = FakeRunner(tmp_path / "runner-calls.jsonl")
    core = OrderCore(store_root, {"stub": runner}, clock=fixed_clock, ids=fixed_ids)
    order_id = core.create_order("model", dict(FIELDS))
    sealed_hash = core.seal_order("operator", order_id)
    store = Store(store_root)

    # Alter only the stored model, leaving the recorded request_hash untouched.
    request_path = store_root / order_id / "request.json"
    request = json.loads(request_path.read_text())
    assert request["launch_description"]["model"] == "model-x"
    request["launch_description"]["model"] = "model-y"
    request_path.write_text(json.dumps(request, sort_keys=True))
    assert json.loads(request_path.read_text())["request_hash"] == sealed_hash

    with pytest.raises(FactoryError) as info:
        core.dispatch("operator", order_id, {"request_hash": sealed_hash})

    assert info.value.code == "HASH_MISMATCH", (
        f"dispatch with the original hash after the stored model changed must be "
        f"HASH_MISMATCH (FR-006), got {info.value.code!r}"
    )
    assert runner.launch_count(order_id) == 0, "a tampered order must launch nothing"
    record = store.read_order(order_id)
    assert record["status"] == "sealed", "status must still be sealed after the refusal"
    assert record["approval"] is None
