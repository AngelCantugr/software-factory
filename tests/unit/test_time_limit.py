"""The sealed time limit, `launch_description.time_limit_seconds` (005 FR-008)."""

import pytest

from software_factory.core import OrderCore
from software_factory.errors import FactoryError, ReasonCode
from software_factory.sqlite_store import SqliteStore as Store

LAUNCH = {"model": "model-x", "args": ["--fast"]}
FIELDS = {
    "intent": "Add a health endpoint",
    "brief": "Implement GET /health returning 200.",
    "repo": "example/service",
    "base_sha": "b" * 40,
    "runner_id": "stub",
    "launch_description": LAUNCH,
    "deliverable_predicate": {"branch": "factory/x", "min_commits_past_base": 1},
}
LIMIT_FIELD = "launch_description.time_limit_seconds"


def _seal(root, runner, clock, launch_description):
    """Seal one order in its own store. The id is constant, so two stores differ only by draft."""
    core = OrderCore(root, {"stub": runner}, clock=clock, ids=lambda: "00000000000000aa")
    order_id = core.create_order("model", {**FIELDS, "launch_description": launch_description})
    returned = core.seal_order("operator", order_id)
    return returned, Store(root).read_request(order_id)


def test_default_limit_is_sealed_and_hashed(tmp_path, stub_runner, fixed_clock):
    unnamed_hash, unnamed = _seal(tmp_path / "unnamed", stub_runner, fixed_clock, LAUNCH)

    sealed_limit = unnamed["launch_description"].get("time_limit_seconds")
    assert sealed_limit == 21600, (
        f"a draft that names no limit must be sealed with 21600 (FR-008), got {sealed_limit!r}"
    )

    named_hash, _ = _seal(
        tmp_path / "named", stub_runner, fixed_clock, {**LAUNCH, "time_limit_seconds": 21600}
    )
    assert unnamed_hash == unnamed["request_hash"] == named_hash, (
        "the request hash must cover the defaulted limit: it must equal the hash of the same "
        "order whose draft names 21600 (FR-008)"
    )

    other_hash, _ = _seal(
        tmp_path / "other", stub_runner, fixed_clock, {**LAUNCH, "time_limit_seconds": 21601}
    )
    assert other_hash != unnamed_hash, "changing the limit must change the request hash (FR-008)"


@pytest.mark.parametrize(
    ("limit", "allowed"),
    [
        (0, False),
        (-1, False),
        (86401, False),
        (1.5, False),
        ("60", False),
        (True, False),
        (None, False),
        (1, True),
        (86400, True),
    ],
)
def test_limit_bounds_and_types(store_root, stub_runner, fixed_clock, fixed_ids, limit, allowed):
    core = OrderCore(store_root, {"stub": stub_runner}, clock=fixed_clock, ids=fixed_ids)
    launch = {**LAUNCH, "time_limit_seconds": limit}
    order_id = core.create_order("model", {**FIELDS, "launch_description": launch})
    store = Store(store_root)

    try:
        core.seal_order("operator", order_id)
    except FactoryError as err:
        refusal = err
    else:
        refusal = None

    if allowed:
        assert refusal is None, f"a limit of {limit!r} must seal (FR-008), got {refusal!r}"
        sealed = store.read_request(order_id)["launch_description"]
        assert sealed == launch, f"a limit of {limit!r} must be sealed unchanged, got {sealed!r}"
        return

    assert refusal is not None, (
        f"a limit of {limit!r} must be refused at seal with INVALID_FIELD (FR-008), "
        "but the order was sealed"
    )
    assert refusal.code is ReasonCode.INVALID_FIELD, (
        f"a limit of {limit!r} must be INVALID_FIELD (FR-008), got {refusal.code}"
    )
    assert refusal.field == LIMIT_FIELD, (
        f"the refusal must name {LIMIT_FIELD!r}, got {refusal.field!r}"
    )
    status = store.read_order(order_id)["status"]
    assert status == "draft", f"a refused order must stay draft, got {status!r}"
