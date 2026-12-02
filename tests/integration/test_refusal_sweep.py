"""Refusal sweep (SC-004, FR-017, FR-019): every refusal of core-api.md leaves state unchanged.

The case table is written out from the contract's refusal table, never computed by the core. Every
seeded state is already reconciled (last event version equals order.json version), so no recovered
event can appear in a refused call's event log.
"""

import json
from dataclasses import dataclass
from typing import Any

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
UNKNOWN_ID = "ord_00000000000000ff"
OTHER_HASH = "sha256:" + "0" * 64
SECRET = "ghp_" + "a" * 36
EVENTS = "events.jsonl"


@dataclass
class Env:
    core: OrderCore
    bare: OrderCore  # same store, no runner registered
    store: Store
    store_root: Any
    runner: FakeRunner


@pytest.fixture
def env(store_root, tmp_path, fixed_clock, fixed_ids):
    runner = FakeRunner(tmp_path / "runner-calls.jsonl")
    core = OrderCore(store_root, {"stub": runner}, clock=fixed_clock, ids=fixed_ids)
    bare = OrderCore(store_root, {}, clock=fixed_clock, ids=fixed_ids)
    return Env(core, bare, Store(store_root), store_root, runner)


def tree(store_root):
    return {
        str(p.relative_to(store_root)): p.read_bytes()
        for p in sorted(store_root.rglob("*"))
        if p.is_file()
    }


# -- seeding (small copies of the helpers in test_dispatch_checks.py / test_seal.py) -------------


def draft(env, **overrides):
    return env.core.create_order("model", {**FIELDS, **overrides})


def sealed(env):
    order_id = draft(env)
    return order_id, env.core.seal_order("operator", order_id)


def seed(env, order_id, status):
    record = env.store.read_order(order_id)
    record["status"] = status
    env.store.commit(
        order_id,
        record,
        {
            "type": status,
            "actor": "core",
            "reason": None,
            "from_status": "sealed",
            "to_status": status,
        },
    )
    env.store.reconcile(order_id)  # the seeded state carries its event, as a completed commit does


def tamper_request(env, order_id):
    path = env.store_root / order_id / "request.json"
    request = json.loads(path.read_bytes())
    request["intent"] = "A different intent"
    path.write_bytes(json.dumps(request, sort_keys=True).encode())


# -- setups: each returns the order id the call targets (or None / the unknown id) ---------------


def none(env):
    return None


def unknown(env):
    sealed(env)  # a populated store, so a stray write would show up
    return UNKNOWN_ID


def a_draft(env):
    return draft(env)


def a_sealed(env):
    return sealed(env)[0]


def a_cancelled(env):
    order_id, _ = sealed(env)
    seed(env, order_id, "cancelled")
    return order_id


def a_status(status):
    def setup(env):
        order_id, _ = sealed(env)
        seed(env, order_id, status)
        return order_id

    return setup


def a_tampered(env):
    order_id, _ = sealed(env)
    tamper_request(env, order_id)
    return order_id


def sealed_hash(env, order_id):
    return json.loads((env.store_root / order_id / "request.json").read_bytes())["request_hash"]


def approve(env, order_id):
    return {"request_hash": sealed_hash(env, order_id)}


# (id, setup, call(env, order_id), code, audited): audited means one dispatch_refused event.
CASES = []


def case(case_id, setup, call, code, audited=False):
    CASES.append(pytest.param(setup, call, code, audited, id=case_id))


# ORDER_NOT_FOUND for every operation that takes an order id, each with its allowed actor.
case("not_found-update_draft", unknown, lambda e, i: e.core.update_draft("model", i, {}),
     "ORDER_NOT_FOUND")
case("not_found-seal_order", unknown, lambda e, i: e.core.seal_order("model", i), "ORDER_NOT_FOUND")
case("not_found-dispatch", unknown,
     lambda e, i: e.core.dispatch("operator", i, {"request_hash": OTHER_HASH}), "ORDER_NOT_FOUND")
case("not_found-resolve", unknown, lambda e, i: e.core.resolve("core", i), "ORDER_NOT_FOUND")
case("not_found-cancel_order", unknown, lambda e, i: e.core.cancel_order("model", i),
     "ORDER_NOT_FOUND")
case("not_found-get_order", unknown, lambda e, i: e.core.get_order("model", i), "ORDER_NOT_FOUND")
case("not_found-get_events", unknown, lambda e, i: e.core.get_events("model", i),
     "ORDER_NOT_FOUND")

# INVALID_ACTOR for every operation, on an existing order where the operation takes one.
case("actor-create_order", none, lambda e, i: e.core.create_order("core", dict(FIELDS)),
     "INVALID_ACTOR")
case("actor-update_draft", a_draft, lambda e, i: e.core.update_draft("core", i, {}),
     "INVALID_ACTOR")
case("actor-seal_order", a_draft, lambda e, i: e.core.seal_order("core", i), "INVALID_ACTOR")
case("actor-dispatch", a_sealed,
     lambda e, i: e.core.dispatch("model", i, approve(e, i)), "INVALID_ACTOR", audited=True)
case("actor-resolve", a_status("launching"), lambda e, i: e.core.resolve("operator", i),
     "INVALID_ACTOR")
case("actor-cancel_order", a_sealed, lambda e, i: e.core.cancel_order("core", i), "INVALID_ACTOR")
case("actor-get_order", a_sealed, lambda e, i: e.core.get_order("stranger", i), "INVALID_ACTOR")
case("actor-get_events", a_sealed, lambda e, i: e.core.get_events(None, i), "INVALID_ACTOR")
case("actor-list_orders", a_sealed, lambda e, i: e.core.list_orders("Model"), "INVALID_ACTOR")

case("order_sealed", a_sealed, lambda e, i: e.core.update_draft("model", i, {"intent": "x"}),
     "ORDER_SEALED")


def draft_missing_intent(env):
    return draft(env, intent="")


case("missing_field", draft_missing_intent, lambda e, i: e.core.seal_order("operator", i),
     "MISSING_FIELD")


def draft_bad_sha(env):
    return draft(env, base_sha="z" * 40)


case("invalid_field-seal", draft_bad_sha, lambda e, i: e.core.seal_order("operator", i),
     "INVALID_FIELD")
case("invalid_field-update_draft", a_draft,
     lambda e, i: e.core.update_draft("model", i, {"approval": {"request_hash": OTHER_HASH}}),
     "INVALID_FIELD")
case("invalid_field-create_order", none,
     lambda e, i: e.core.create_order("model", {**FIELDS, "nonsense": 1}), "INVALID_FIELD")


def draft_unknown_runner(env):
    return draft(env, runner_id="nope")


case("unknown_runner-seal", draft_unknown_runner, lambda e, i: e.core.seal_order("operator", i),
     "UNKNOWN_RUNNER")
case("unknown_runner-dispatch", a_sealed,
     lambda e, i: e.bare.dispatch("operator", i, approve(e, i)), "UNKNOWN_RUNNER", audited=True)


def draft_secret(env):
    return draft(env, brief=f"line one\n{SECRET}\nline three")


case("secret_in_brief", draft_secret, lambda e, i: e.core.seal_order("operator", i),
     "SECRET_IN_BRIEF")
case("order_cancelled", a_cancelled,
     lambda e, i: e.core.dispatch("operator", i, approve(e, i)), "ORDER_CANCELLED", audited=True)
case("not_sealed", a_draft,
     lambda e, i: e.core.dispatch("operator", i, {"request_hash": OTHER_HASH}), "NOT_SEALED",
     audited=True)
for _status in ("launching", "running", "failed"):
    case(f"already_dispatched-{_status}", a_status(_status),
         lambda e, i: e.core.dispatch("operator", i, approve(e, i)), "ALREADY_DISPATCHED",
         audited=True)
case("hash_mismatch", a_tampered,
     lambda e, i: e.core.dispatch("operator", i, {"request_hash": OTHER_HASH}), "HASH_MISMATCH",
     audited=True)
case("approval_required-none", a_sealed, lambda e, i: e.core.dispatch("operator", i, None),
     "APPROVAL_REQUIRED", audited=True)
case("approval_required-wrong_hash", a_sealed,
     lambda e, i: e.core.dispatch("operator", i, {"request_hash": OTHER_HASH}),
     "APPROVAL_REQUIRED", audited=True)

case("invalid_transition-seal", a_sealed, lambda e, i: e.core.seal_order("operator", i),
     "INVALID_TRANSITION")
case("invalid_transition-resolve", a_sealed, lambda e, i: e.core.resolve("core", i),
     "INVALID_TRANSITION")
case("invalid_transition-cancel", a_draft, lambda e, i: e.core.cancel_order("model", i),
     "INVALID_TRANSITION")

case("invalid_filter", a_sealed, lambda e, i: e.core.list_orders("model", status="bogus"),
     "INVALID_FILTER")


@pytest.mark.parametrize(("setup", "call", "code", "audited"), CASES)
def test_every_refusal_leaves_state_unchanged(env, setup, call, code, audited):
    # SC-004: the named code, byte-identical request.json and order.json, and an event log that
    # grows by one dispatch_refused event only for a dispatch refusal of an existing order.
    order_id = setup(env)
    existing = order_id is not None and order_id != UNKNOWN_ID
    before = tree(env.store_root)
    events_before = env.store.read_events(order_id) if existing else None
    if existing:
        assert events_before[-1]["version"] == env.store.read_order(order_id)["version"], (
            "the seeded state must already be reconciled"
        )

    with pytest.raises(FactoryError) as caught:
        call(env, order_id)
    assert str(caught.value.code) == code

    after = tree(env.store_root)
    if not existing:
        assert after == before, "a refusal with no order to audit writes nothing"
        return
    for name in ("request.json", "order.json"):
        path = f"{order_id}/{name}"
        assert after.get(path) == before.get(path), f"{name} must be byte-identical"
    others = {k: v for k, v in before.items() if k != f"{order_id}/{EVENTS}"}
    assert {k: v for k, v in after.items() if k != f"{order_id}/{EVENTS}"} == others, (
        "no other file may change or appear"
    )
    new = env.store.read_events(order_id)[len(events_before):]
    if audited:
        assert [(e["type"], e["actor"], e["reason"]) for e in new] == [
            ("dispatch_refused", "core", code)
        ]
    else:
        assert new == [], "only a dispatch refusal of an existing order appends an event"
    assert env.runner.launch_count(order_id) == 0


def test_dispatch_after_cancel(env):
    # FR-017, FR-019: dispatch after cancel_order raises ORDER_CANCELLED, end to end.
    order_id, approved_hash = sealed(env)
    assert env.core.cancel_order("operator", order_id) == "cancelled"
    order_before = (env.store_root / order_id / "order.json").read_bytes()

    with pytest.raises(FactoryError) as caught:
        env.core.dispatch("operator", order_id, {"request_hash": approved_hash})

    assert str(caught.value.code) == "ORDER_CANCELLED"
    assert (env.store_root / order_id / "order.json").read_bytes() == order_before
    assert env.core.get_order("operator", order_id)["status"] == "cancelled"
    assert env.runner.launch_count(order_id) == 0, "a cancelled order is never launched"
    events = env.core.get_events("operator", order_id)
    assert [e["type"] for e in events] == ["created", "sealed", "cancelled", "dispatch_refused"]
    assert events[-1]["reason"] == "ORDER_CANCELLED"
