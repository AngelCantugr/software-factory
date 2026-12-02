"""Sealing a draft: request.json, target branch, request hash, sealed event, actor check
(FR-003, FR-020). Expected values are written out from the spec, not computed by the core."""

import json

import pytest

from software_factory.core import OrderCore
from software_factory.errors import FactoryError, ReasonCode
from software_factory.hashing import request_hash
from software_factory.store import Store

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
SEALED_FIELDS = [*FIELDS, "order_id", "target_branch", "request_hash"]


@pytest.fixture
def core_factory(store_root, stub_runner, fixed_clock, fixed_ids):
    def build():
        return OrderCore(
            store_root, {"stub": stub_runner}, clock=fixed_clock, ids=fixed_ids
        )

    return build


def snapshot(root):
    """Every file and directory under the store root, as {relative path: bytes}."""
    if not root.exists():
        return {}
    return {
        str(p.relative_to(root)): p.read_bytes()
        for p in sorted(root.rglob("*"))
        if p.is_file()
    } | {str(p.relative_to(root)) + "/": b"" for p in root.rglob("*") if p.is_dir()}


def test_seal_complete_draft(core_factory, store_root):
    core = core_factory()
    order_id = core.create_order(
        "model", {k: FIELDS[k] for k in ("intent", "brief", "repo")}
    )
    core.update_draft("operator", order_id, {k: v for k, v in FIELDS.items()
                                             if k not in ("intent", "brief", "repo")})
    store = Store(store_root)
    events_before = store.read_events(order_id)

    returned = core.seal_order("operator", order_id)

    # FR-003: status sealed
    assert store.read_order(order_id)["status"] == "sealed", (
        "sealing a complete draft must set status sealed (FR-003)"
    )

    # FR-003: request.json holds every sealed field plus target branch and hash
    request_path = store_root / order_id / "request.json"
    assert request_path.is_file(), "seal must write request.json in the order directory"
    request = json.loads(request_path.read_text())
    for name, value in FIELDS.items():
        assert request.get(name) == value, f"request.json must hold sealed field {name}"
    assert request.get("order_id") == order_id
    assert request.get("target_branch") == f"factory/{order_id}", (
        "sealing must set target_branch to factory/<order-id> (FR-003)"
    )
    assert sorted(request) == sorted(SEALED_FIELDS), (
        "request.json must hold exactly the sealed fields plus request_hash"
    )

    # FR-003: hash is sha256:<hex> over every sealed field except itself
    stored_hash = request.get("request_hash")
    assert isinstance(stored_hash, str) and stored_hash.startswith("sha256:"), (
        f"request_hash must be sha256:<hex>, got {stored_hash!r}"
    )
    assert stored_hash == request_hash(request), (
        "request_hash must equal the hash over request.json's own fields (FR-003)"
    )
    assert returned == stored_hash, (
        f"seal_order must return the stored request_hash, got {returned!r}"
    )

    # FR-003: changing a sealed field changes the hash
    assert request_hash({**request, "intent": "other"}) != stored_hash

    # FR-020: exactly one new sealed event with the caller's actor
    new_events = store.read_events(order_id)[len(events_before):]
    assert len(new_events) == 1, f"seal must append exactly one event, got {new_events!r}"
    event = new_events[0]
    assert event["type"] == "sealed"
    assert event["actor"] == "operator", "sealed event actor must be the caller's"
    assert event["from_status"] == "draft"
    assert event["to_status"] == "sealed"


@pytest.mark.parametrize("bad", [None, "", "admin", "core"])
def test_seal_checks_actor(core_factory, store_root, bad):
    core = core_factory()
    order_id = core.create_order("model", dict(FIELDS))
    before = snapshot(store_root)

    # FR-020: seal actor must be model or operator, else INVALID_ACTOR, nothing written
    try:
        core.seal_order(bad, order_id)
    except FactoryError as err:
        code = err.code
    else:
        pytest.fail(f"seal_order by {bad!r} must be refused with INVALID_ACTOR (FR-020)")
    assert code is ReasonCode.INVALID_ACTOR, (
        f"seal_order by {bad!r} must be INVALID_ACTOR, got {code}"
    )
    assert snapshot(store_root) == before, f"seal_order by {bad!r} must write nothing"
