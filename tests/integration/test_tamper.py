"""Tamper detection at dispatch: the request hash is recomputed from the stored sealed fields
(FR-006, US1). Expected values are written out from the spec."""

import pytest

from software_factory.core import OrderCore
from software_factory.errors import FactoryError
from software_factory.sqlite_store import SqliteStore as Store
from tests.fakes.runner import FakeRunner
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


def test_tampered_model_refused(store_root, tmp_path, fixed_clock, fixed_ids):
    runner = FakeRunner(tmp_path / "runner-calls.jsonl")
    core = OrderCore(store_root, {"stub": runner}, clock=fixed_clock, ids=fixed_ids)
    order_id = core.create_order("model", dict(FIELDS))
    sealed_hash = core.seal_order("operator", order_id)
    store = Store(store_root)

    # Alter only the stored model, leaving the recorded request_hash untouched.
    assert store.read_request(order_id)["launch_description"]["model"] == "model-x"

    def change(request):
        request["launch_description"]["model"] = "model-y"
        return request

    raw_db.edit_sealed_request(store_root, order_id, change)
    assert store.read_request(order_id)["request_hash"] == sealed_hash

    with pytest.raises(FactoryError) as info:
        core.dispatch("operator", order_id, {"request_hash": sealed_hash, "source": "operator_signal"})

    assert info.value.code == "HASH_MISMATCH", (
        f"dispatch with the original hash after the stored model changed must be "
        f"HASH_MISMATCH (FR-006), got {info.value.code!r}"
    )
    assert runner.launch_count(order_id) == 0, "a tampered order must launch nothing"
    record = store.read_order(order_id)
    assert record["status"] == "sealed", "status must still be sealed after the refusal"
    assert record["approval"] is None


def _edit(field, request):
    """Change one sealed field in a stored request, in place."""
    if field == "launch_description.model":
        request["launch_description"]["model"] = "model-y"
    elif field == "memories":
        request["memories"] = ["injected"]
    elif field == "deliverable_predicate":
        request["deliverable_predicate"]["min_commits_past_base"] = 99
    elif field == "launch_description":
        request["launch_description"]["args"] = ["--other"]
    else:
        request[field] = f"{request[field]}-changed"
    return request


@pytest.mark.parametrize(
    "field", [*FIELDS, "order_id", "target_branch", "launch_description.model"]
)
def test_tampered_sealed_field_refused(store_root, tmp_path, fixed_clock, fixed_ids, field):
    # FR-005, SC-004: an out-of-band edit of any one sealed field refuses dispatch with
    # HASH_MISMATCH, launches nothing and appends exactly one dispatch_refused event.
    runner = FakeRunner(tmp_path / "runner-calls.jsonl")
    # a second registered runner, so an edited runner_id still names a known one (FR-019 order)
    core = OrderCore(
        store_root,
        {"stub": runner, "stub-changed": runner},
        clock=fixed_clock,
        ids=fixed_ids,
    )
    order_id = core.create_order("model", dict(FIELDS))
    sealed_hash = core.seal_order("operator", order_id)
    store = Store(store_root)
    events_before = store.read_events(order_id)

    raw_db.edit_sealed_request(store_root, order_id, lambda r: _edit(field, r))

    with pytest.raises(FactoryError) as info:
        core.dispatch("operator", order_id, {"request_hash": sealed_hash, "source": "operator_signal"})

    assert info.value.code == "HASH_MISMATCH", f"editing {field} must refuse with HASH_MISMATCH"
    assert runner.launch_count(order_id) == 0
    new = store.read_events(order_id)[len(events_before):]
    assert [(e["type"], e["reason"]) for e in new] == [("dispatch_refused", "HASH_MISMATCH")]
    record = store.read_order(order_id)
    assert record["status"] == "sealed" and record["approval"] is None
