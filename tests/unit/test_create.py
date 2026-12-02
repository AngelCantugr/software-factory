"""Draft creation and update: fields, events, actors, sealed refusal (FR-001, FR-004, FR-009,
FR-012, FR-020). Expected values are written out from the spec, not computed by the core."""

import re
from datetime import UTC, datetime

import pytest

from software_factory.core import OrderCore
from software_factory.errors import FactoryError, ReasonCode
from software_factory.store import Store
from tests.support.seed import seed_commit, seed_order

FIELDS = {
    "intent": "Add a health endpoint",
    "brief": "Implement GET /health returning 200.",
    "repo": "example/service",
    "base_sha": "a" * 40,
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
    "memories": ["prefer small commits"],
    "conventions": "use ruff",
}
FIRST_ID = "ord_0000000000000001"  # FixedIds yields 1, 2, ... as 16 hex chars
NOW = datetime(2026, 1, 1, 12, 0, 0, tzinfo=UTC)


@pytest.fixture
def core_factory(store_root, stub_runner, fixed_clock, fixed_ids):
    def build():
        return OrderCore(
            store_root, {"stub": stub_runner}, clock=fixed_clock, ids=fixed_ids
        )

    return build


def call(fn, *args):
    try:
        return fn(*args)
    except FactoryError:
        raise
    except Exception as exc:  # noqa: BLE001
        pytest.fail(f"{getattr(fn, '__name__', fn)}{args!r} must work, got {exc!r}")


def create(core, actor="model"):
    order_id = call(core.create_order, actor, dict(FIELDS))
    assert isinstance(order_id, str) and re.fullmatch(r"ord_[0-9a-f]{16}", order_id), (
        f"create_order must return an order id ord_<16 hex> (FR-001), got {order_id!r}"
    )
    return order_id


def refusal(fn, *args, expect: ReasonCode | None = None) -> FactoryError:
    try:
        fn(*args)
    except FactoryError as err:
        return err
    except Exception as exc:  # noqa: BLE001
        pytest.fail(f"expected a FactoryError refusal, got {exc!r}")
    code = expect.value if expect else "a FactoryError"
    pytest.fail(
        f"{getattr(fn, '__name__', fn)}{args!r} must be refused with {code}, but it succeeded"
    )


def snapshot(root):
    """Every file under the store root, as {relative path: bytes}."""
    if not root.exists():
        return {}
    return {
        str(p.relative_to(root)): p.read_bytes()
        for p in sorted(root.rglob("*"))
        if p.is_file()
    } | {str(p.relative_to(root)) + "/": b"" for p in root.rglob("*") if p.is_dir()}


def test_create_order_draft_and_created_event(core_factory, store_root):
    core = core_factory()
    # FR-001: every FR-001 field in, unique id out, status draft
    order_id = call(core.create_order, "model", dict(FIELDS))
    assert order_id == FIRST_ID, (
        "create_order must return the id ord_<16 hex> from the id source"
    )
    assert re.fullmatch(r"ord_[0-9a-f]{16}", order_id)

    store = Store(store_root)
    order = store.read_order(order_id)
    assert order["status"] == "draft", "a new order must have status draft (FR-001)"
    assert order["order_id"] == order_id
    assert order["repo"] == FIELDS["repo"], (
        "repo is copied to the order record at creation"
    )
    assert order["draft"] == FIELDS, (
        "every supplied FR-001 field must be stored in the draft"
    )

    # FR-012 + FR-020: exactly one `created` event, actor is the caller's
    events = store.read_events(order_id)
    assert len(events) == 1, (
        f"creation must append exactly one event, got {len(events)}"
    )
    event = events[0]
    assert event["type"] == "created"
    assert event["order_id"] == order_id
    assert event["seq"] == 1
    assert event["actor"] == "model", (
        "created event actor must be the caller-declared actor"
    )
    assert event["to_status"] == "draft"
    assert datetime.fromisoformat(event["at"]) == NOW, (
        "event timestamp comes from the clock"
    )

    # FR-001: each order gets a unique id; FR-020: operator is recorded as operator
    second = call(core.create_order, "operator", dict(FIELDS))
    assert second != order_id, "each order must get a unique id (FR-001)"
    assert store.read_events(second)[0]["actor"] == "operator"
    assert store.read_events(second)[0]["type"] == "created"

    # FR-001: recalled memories and conventions may be empty
    third = call(
        core.create_order, "operator", {**FIELDS, "memories": [], "conventions": ""}
    )
    stored = store.read_order(third)["draft"]
    assert stored["memories"] == [] and stored["conventions"] == ""


@pytest.mark.parametrize(
    "bad_fields",
    [
        {"intent": "x", "colour": "red"},
        {"approval": {"source": "operator_signal", "request_hash": "sha256:00"}},
        {"request_hash": "sha256:00"},
        {"status": "sealed"},
    ],
)
def test_unknown_draft_field_refused(core_factory, store_root, bad_fields):
    core = core_factory()
    # FR-001: only the FR-001 field names; FR-009: an approval key is not a draft field
    before = snapshot(store_root)
    err = refusal(
        core.create_order, "operator", bad_fields, expect=ReasonCode.INVALID_FIELD
    )
    assert err.code is ReasonCode.INVALID_FIELD, (
        f"unknown draft field {sorted(bad_fields)} must be INVALID_FIELD, got {err.code}"
    )
    assert snapshot(store_root) == before, "a refused create must write nothing"

    # the same refusal on update, with the stored order and events unchanged
    order_id = create(core, "operator")
    before = snapshot(store_root)
    err = refusal(core.update_draft, "operator", order_id, bad_fields)
    assert err.code is ReasonCode.INVALID_FIELD
    assert snapshot(store_root) == before, (
        "a refused update must leave the order unchanged"
    )
    approval = Store(store_root).read_order(order_id).get("approval")
    assert approval is None, "no draft operation may record an approval (FR-009)"


def test_draft_operations_check_actor(core_factory, store_root):
    core = core_factory()
    # FR-020: caller actor must be model or operator; missing or other is INVALID_ACTOR
    for bad in [None, "", "admin", "core", "Operator", "MODEL"]:
        before = snapshot(store_root)
        err = refusal(
            core.create_order, bad, dict(FIELDS), expect=ReasonCode.INVALID_ACTOR
        )
        assert err.code is ReasonCode.INVALID_ACTOR, (
            f"create_order by {bad!r} must be INVALID_ACTOR, got {err.code}"
        )
        assert snapshot(store_root) == before, (
            f"create_order by {bad!r} must write nothing"
        )

    order_id = create(core)
    for bad in [None, "", "admin", "core", "Operator", "MODEL"]:
        before = snapshot(store_root)
        err = refusal(
            core.create_order, bad, dict(FIELDS), expect=ReasonCode.INVALID_ACTOR
        )
        assert err.code is ReasonCode.INVALID_ACTOR, (
            f"create_order by {bad!r} must be INVALID_ACTOR, got {err.code}"
        )
        assert snapshot(store_root) == before, (
            f"create_order by {bad!r} must write nothing"
        )

        err = refusal(core.update_draft, bad, order_id, {"intent": "changed"})
        assert err.code is ReasonCode.INVALID_ACTOR, (
            f"update_draft by {bad!r} must be INVALID_ACTOR, got {err.code}"
        )
        assert snapshot(store_root) == before, (
            f"update_draft by {bad!r} must write nothing"
        )

    # the actor is checked first: it wins over an unknown order, a bad id and an unknown field
    for target in ["ord_ffffffffffffffff", "not-an-id"]:
        err = refusal(core.update_draft, "admin", target, {"colour": "red"})
        assert err.code is ReasonCode.INVALID_ACTOR, (
            "actor is checked before anything else"
        )
    err = refusal(core.create_order, "admin", {"colour": "red"})
    assert err.code is ReasonCode.INVALID_ACTOR

    # both allowed actors are accepted by update_draft
    for actor in ("model", "operator"):
        call(core.update_draft, actor, order_id, {"intent": f"by {actor}"})
        assert (
            Store(store_root).read_order(order_id)["draft"]["intent"] == f"by {actor}"
        )


@pytest.mark.parametrize("status", ["sealed", "launching", "running", "cancelled"])
def test_update_draft_and_sealed_refused(core_factory, store_root, status):
    core = core_factory()
    # Seed a draft directly through the store so this test does not depend on create_order.
    store = Store(store_root)
    order_id = seed_order(
        store,
        {
            "order_id": "ord_00000000000000aa",
            "status": "draft",
            "repo": FIELDS["repo"],
            "draft": dict(FIELDS),
            "approval": None,
        },
        {"type": "created", "actor": "model", "from_status": None, "to_status": "draft"},
    )

    # FR-001: a draft can be updated; the updated field changes
    call(core.update_draft, "model", order_id, {"intent": "New intent", "memories": []})
    draft = store.read_order(order_id)["draft"]
    assert draft["intent"] == "New intent", (
        "update_draft must change the supplied field"
    )
    assert draft["memories"] == []
    assert store.read_order(order_id)["status"] == "draft"

    # FR-004: once the status is not draft, changing a field is ORDER_SEALED, order unchanged
    record = store.read_order(order_id)
    record["status"] = status
    seed_commit(
        store,
        order_id,
        record,
        {
            "type": "sealed",
            "actor": "model",
            "reason": None,
            "from_status": "draft",
            "to_status": status,
        },
    )
    before = snapshot(store_root)
    err = refusal(core.update_draft, "model", order_id, {"intent": "Too late"})
    assert err.code is ReasonCode.ORDER_SEALED, (
        f"update on a {status} order must be ORDER_SEALED, got {err.code}"
    )
    assert snapshot(store_root) == before, (
        "a sealed-order refusal must leave the store unchanged"
    )
    assert store.read_order(order_id)["draft"]["intent"] == "New intent"

    # sealed is checked before field names (contract check order)
    err = refusal(core.update_draft, "model", order_id, {"colour": "red"})
    assert err.code is ReasonCode.ORDER_SEALED

    # unknown id: ORDER_NOT_FOUND, nothing written
    before = snapshot(store_root)
    err = refusal(core.update_draft, "model", "ord_ffffffffffffffff", {"intent": "x"})
    assert err.code is ReasonCode.ORDER_NOT_FOUND
    assert snapshot(store_root) == before


class _Interrupted(Exception):
    """A simulated crash that is not a FactoryError."""


@pytest.mark.parametrize("failing_step", ["_publish_dir"])
def test_create_order_interrupted_is_recoverable(
    core_factory, store_root, monkeypatch, failing_step
):
    core = core_factory()

    def boom(*args, **kwargs):
        raise _Interrupted(failing_step)

    # FR-014: a store update interrupted part-way must not leave a state recovery cannot finish
    with monkeypatch.context() as patch:
        patch.setattr(Store, failing_step, boom)
        with pytest.raises(_Interrupted):
            core.create_order("operator", dict(FIELDS))

    order_dirs = (
        [p.name for p in store_root.iterdir() if p.name.startswith("ord_")]
        if store_root.exists()
        else []
    )
    assert len(order_dirs) <= 1, f"at most one order directory expected, got {order_dirs}"
    if not order_dirs:
        return  # all-or-nothing: nothing half-built is visible, which is recoverable

    order_id = order_dirs[0]
    store = Store(store_root)
    try:
        store.reconcile(order_id)
    except Exception as exc:  # noqa: BLE001
        pytest.fail(
            f"reconcile must finish an order whose create_order was interrupted at "
            f"{failing_step} (FR-014, FR-012), got {exc!r}"
        )

    # FR-012 / FR-020: exactly one created event, actor is the caller's, status draft
    events = store.read_events(order_id)
    assert len(events) == 1, (
        f"after recovery exactly one event is expected (FR-012), got {events!r}"
    )
    assert events[0]["type"] == "created"
    assert events[0]["actor"] == "operator", "created event actor must be the caller's"
    assert events[0]["to_status"] == "draft"

    # FR-014: the recovered record is complete
    order = store.read_order(order_id)
    assert order.get("order_id") == order_id, (
        "recovered order must carry an order_id equal to its directory name"
    )
    assert order.get("last_commit"), "recovered order must carry a last_commit"


def test_create_order_id_collision_redraw_and_cap(store_root, stub_runner, fixed_clock):
    # FR-012: an id colliding with an existing order is redrawn, never overwritten
    taken = "0000000000000001"

    def build(source):
        return OrderCore(
            store_root, {"stub": stub_runner}, clock=fixed_clock, ids=source
        )

    def order_dirs():
        return sorted(p.name for p in store_root.iterdir())

    assert call(build(lambda: taken).create_order, "model", dict(FIELDS)) == (
        f"ord_{taken}"
    )

    draws = iter(["0000000000000001", "0000000000000002"])
    order_id = call(build(lambda: next(draws)).create_order, "operator", dict(FIELDS))
    assert order_id == "ord_0000000000000002", "a collided id must be redrawn"
    assert order_dirs() == ["ord_0000000000000001", "ord_0000000000000002"], (
        "exactly two order directories, no .tmp-* leftover, no orphan"
    )
    store = Store(store_root)
    assert store.read_order(order_id)["order_id"] == order_id
    events = store.read_events(order_id)
    assert [e["type"] for e in events] == ["created"]
    assert events[0]["order_id"] == order_id
    assert [e["type"] for e in store.read_events("ord_0000000000000001")] == [
        "created"
    ], "the pre-existing order must not gain an event"

    # the redraw is capped at 8 draws, then refused with nothing left behind
    count = 0

    def always_taken():
        nonlocal count
        count += 1
        return taken

    before = snapshot(store_root)
    err = refusal(
        build(always_taken).create_order,
        "model",
        dict(FIELDS),
        expect=ReasonCode.UNSAFE_STORE_PATH,
    )
    assert err.code is ReasonCode.UNSAFE_STORE_PATH
    assert count == 8, f"id draws must be capped at 8, got {count}"
    assert order_dirs() == ["ord_0000000000000001", "ord_0000000000000002"]
    assert snapshot(store_root) == before, "a capped create must write nothing"


# --- Non-string keys inside draft fields (FR-001; data-model: string-keyed objects only) ------

_NON_STRING_KEY_DRAFTS = {
    "launch_args_int_key": {"launch_description": {"model": "model-x", "args": {1: "x"}}},
    "predicate_list_item_key": {
        "deliverable_predicate": {**FIELDS["deliverable_predicate"], "verify": [{1: "x"}]}
    },
}


@pytest.mark.parametrize("name", list(_NON_STRING_KEY_DRAFTS))
def test_draft_refuses_non_string_nested_keys(core_factory, store_root, name):
    bad = _NON_STRING_KEY_DRAFTS[name]
    core = core_factory()

    # FR-001: create refuses a non-string key anywhere inside a field, writing nothing
    before = snapshot(store_root)
    err = refusal(core.create_order, "model", {**FIELDS, **bad}, expect=ReasonCode.INVALID_FIELD)
    assert err.code is ReasonCode.INVALID_FIELD, (
        f"case {name}: create_order with a non-string nested key must be INVALID_FIELD, "
        f"got {err.code}"
    )
    assert snapshot(store_root) == before, f"case {name}: a refused create must write nothing"

    # the same on update: refused, order, files and events unchanged
    order_id = create(core)
    before = snapshot(store_root)
    err = refusal(core.update_draft, "model", order_id, bad)
    assert err.code is ReasonCode.INVALID_FIELD, (
        f"case {name}: update_draft with a non-string nested key must be INVALID_FIELD, "
        f"got {err.code}"
    )
    assert snapshot(store_root) == before, f"case {name}: a refused update must write nothing"
    assert Store(store_root).read_order(order_id)["draft"] == FIELDS


# --- Recovery of a draft update whose event was never appended (FR-012) -----------------------

def test_update_draft_recovers_missing_event_first(core_factory, store_root, monkeypatch):
    core = core_factory()
    order_id = create(core, "model")  # version 1, event 1 (created, actor model)
    store = Store(store_root)

    # An operator update commits (version 2) but its event append never happens.
    with monkeypatch.context() as patch:
        def boom(*args, **kwargs):
            raise _Interrupted("append_event")

        patch.setattr(Store, "append_event", boom)
        with pytest.raises(_Interrupted):
            core.update_draft("operator", order_id, {"intent": "operator change"})
    assert store.read_order(order_id)["draft"]["intent"] == "operator change", (
        "precondition: the interrupted update was committed"
    )
    assert [e["version"] for e in store.read_events(order_id)] == [1], (
        "precondition: the interrupted update's event is missing"
    )

    call(core.update_draft, "model", order_id, {"brief": "later brief"})

    # FR-012: one event per commit, so versions stay contiguous and the recovered event keeps
    # the operator who made the update, not the later caller
    events = store.read_events(order_id)
    assert [e["version"] for e in events] == [1, 2, 3], (
        f"event versions must be contiguous after recovery, got "
        f"{[e['version'] for e in events]!r} (FR-012)"
    )
    assert [e["seq"] for e in events] == [1, 2, 3]
    assert [e["type"] for e in events] == ["created", "draft_updated", "draft_updated"]
    assert [e["actor"] for e in events] == ["model", "operator", "model"], (
        "the recovered event must keep the original actor (FR-012)"
    )
    assert events[1].get("recovered") is True, "the rebuilt event is flagged recovered"
    draft = store.read_order(order_id)["draft"]
    assert (draft["intent"], draft["brief"]) == ("operator change", "later brief")


# --- Mixed integer and string keys must be refused, not crash (FR-001) ------------------------

def test_draft_refuses_mixed_key_types(core_factory, store_root):
    bad = {"launch_description": {"model": "model-x", "args": {1: "x", "a": "y"}}}
    core = core_factory()

    # FR-001: a dict mixing int and string keys is INVALID_FIELD (not a sort/compare crash)
    before = snapshot(store_root)
    err = refusal(core.create_order, "model", {**FIELDS, **bad}, expect=ReasonCode.INVALID_FIELD)
    assert err.code is ReasonCode.INVALID_FIELD, (
        f"create_order with mixed int/string keys must be INVALID_FIELD, got {err.code}"
    )
    assert snapshot(store_root) == before, "a refused create must write nothing"

    order_id = create(core)
    before = snapshot(store_root)
    err = refusal(core.update_draft, "model", order_id, bad)
    assert err.code is ReasonCode.INVALID_FIELD, (
        f"update_draft with mixed int/string keys must be INVALID_FIELD, got {err.code}"
    )
    assert snapshot(store_root) == before, "a refused update must write nothing"
    assert Store(store_root).read_order(order_id)["draft"] == FIELDS
