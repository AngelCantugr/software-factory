"""Sealing a draft: request.json, target branch, request hash, sealed event, actor check
(FR-003, FR-020). Expected values are written out from the spec, not computed by the core."""


import pytest

from software_factory.core import OrderCore
from software_factory.errors import FactoryError, ReasonCode
from software_factory.hashing import request_hash
from software_factory.sqlite_store import SqliteStore as Store
from tests.support import raw_db
from tests.support.raw_db import snapshot as raw_snapshot
from tests.support.seed import seed_commit, seed_order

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
    """Every row of every table (what the file tree used to be)."""
    return raw_snapshot(root)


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
    request = store.read_request(order_id)
    sealed_launch = {**FIELDS["launch_description"], "time_limit_seconds": 21600}
    for name, value in {**FIELDS, "launch_description": sealed_launch}.items():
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


# --- Seal field checks (FR-002, FR-016) -------------------------------------------------

def _draft(core, **overrides):
    """A draft from FIELDS with overrides applied; an override of None removes the field."""
    fields = {k: v for k, v in {**FIELDS, **overrides}.items() if v is not None}
    first = {k: fields.pop(k) for k in ("intent", "brief", "repo") if k in fields}
    order_id = core.create_order("model", first)
    if fields:
        core.update_draft("model", order_id, fields)
    return order_id


def _refused(core, store_root, order_id, expected_code, field=None):
    """Seal must raise FactoryError with expected_code and leave the store byte-identical."""
    before = snapshot(store_root)
    try:
        core.seal_order("operator", order_id)
    except FactoryError as err:
        assert err.code is expected_code, f"expected {expected_code}, got {err.code}"
        if field is not None:
            assert err.field == field, f"error must name field {field!r}, got {err.field!r}"
        assert snapshot(store_root) == before, "a refused seal must change nothing in the store"
        return err
    pytest.fail(f"seal_order must refuse with {expected_code}, but it sealed the order")


def _without_model():
    return {"args": ["--fast"]}


@pytest.mark.parametrize(
    "field",
    [
        "intent",
        "brief",
        "repo",
        "base_sha",
        "runner_id",
        "launch_description",
        "launch_description.model",
        "deliverable_predicate",
    ],
)
def test_missing_field_refused(core_factory, store_root, field):
    core = core_factory()
    if field == "launch_description.model":
        order_id = _draft(core, launch_description=_without_model())
    else:
        order_id = _draft(core, **{field: None})
    store = Store(store_root)
    events_before = store.read_events(order_id)

    # FR-002: MISSING_FIELD naming the missing field, order left draft, nothing written
    err = _refused(core, store_root, order_id, ReasonCode.MISSING_FIELD, field)

    assert store.read_order(order_id)["status"] == "draft", (
        f"order missing {field} must stay draft (FR-002)"
    )
    assert store.read_events(order_id) == events_before, "refusal must append no event"
    assert raw_db.request_body(store_root, order_id) is None, (
        "a refused seal must not write request.json"
    )
    assert err.field == field


@pytest.mark.parametrize(
    "bad_sha", ["b" * 39, "b" * 41, "g" * 40, "b" * 39 + "z", "sha:" + "b" * 36]
)
def test_bad_base_sha_refused(core_factory, store_root, bad_sha):
    core = core_factory()
    order_id = _draft(core, base_sha=bad_sha)

    # FR-002: a base SHA that is not 40 hexadecimal characters is INVALID_FIELD naming base_sha
    _refused(core, store_root, order_id, ReasonCode.INVALID_FIELD, "base_sha")
    assert Store(store_root).read_order(order_id)["status"] == "draft"


def test_unknown_runner_refused(core_factory, store_root):
    core = core_factory()
    order_id = _draft(core, runner_id="nonexistent")

    # FR-002 / data-model: runner_id outside the core's runner mapping is UNKNOWN_RUNNER
    _refused(core, store_root, order_id, ReasonCode.UNKNOWN_RUNNER)
    assert Store(store_root).read_order(order_id)["status"] == "draft"


def _secret():
    return "ghp_" + "a" * 36


def _scanned_cases():
    s = _secret()
    vp = {**FIELDS["deliverable_predicate"]}
    return {
        "brief": ({"brief": f"line one\n{s}\nline three"}, "brief:2"),
        "intent": ({"intent": f"ok\nok\n{s}"}, "intent:3"),
        "repo": ({"repo": f"https://x:{s}@example.com/r"}, "repo:1"),
        "conventions": ({"conventions": f"a\nb\nc\nd\n{s}"}, "conventions:5"),
        "memory": ({"memories": ["fine", f"x\n{s}"]}, "memories[1]:2"),
        "launch_args": (
            {"launch_description": {"model": "model-x", "args": {"env": {"TOKEN": s}}}},
            "launch_description.args.env.TOKEN:1",
        ),
        "verify_cmd": (
            {"deliverable_predicate": {**vp, "verify": [{"cmd": f"curl {s}", "expect": "0"}]}},
            "deliverable_predicate.verify[0].cmd:1",
        ),
    }


@pytest.mark.parametrize("name", list(_scanned_cases()))
def test_secret_in_any_scanned_field_refused(core_factory, store_root, name):
    overrides, location = _scanned_cases()[name]
    core = core_factory()
    order_id = _draft(core, **overrides)

    # FR-016: SECRET_IN_BRIEF naming path and line, never the value
    err = _refused(core, store_root, order_id, ReasonCode.SECRET_IN_BRIEF)
    assert err.location == location, f"location must be {location!r}, got {err.location!r}"
    assert _secret() not in str(err) and _secret() not in repr(err), (
        "the secret value must never appear in the error text"
    )
    assert Store(store_root).read_order(order_id)["status"] == "draft"


def test_seal_check_order(core_factory, store_root):
    s = _secret()
    bad_sha = "z" * 40
    # Each case stacks conditions; the earliest in MISSING_FIELD, INVALID_FIELD, UNKNOWN_RUNNER,
    # SECRET_IN_BRIEF order must be the one reported (data-model "Seal check order", FR-002).
    cases = [
        ({"intent": None, "base_sha": bad_sha, "runner_id": "nope", "brief": s},
         ReasonCode.MISSING_FIELD, "intent"),
        ({"base_sha": bad_sha, "runner_id": "nope", "brief": s},
         ReasonCode.INVALID_FIELD, "base_sha"),
        ({"base_sha": bad_sha, "brief": s}, ReasonCode.INVALID_FIELD, "base_sha"),
        ({"runner_id": "nope", "brief": s}, ReasonCode.UNKNOWN_RUNNER, None),
        ({"brief": s}, ReasonCode.SECRET_IN_BRIEF, None),
    ]
    for overrides, code, field in cases:
        core = core_factory()
        order_id = _draft(core, **overrides)
        err = _refused(core, store_root, order_id, code, field)
        assert s not in str(err) and s not in repr(err)


def _unsealable_cases():
    vp = FIELDS["deliverable_predicate"]
    return {
        "float_in_launch_args": (
            {"launch_description": {"model": "model-x", "args": {"temperature": 0.5}}},
            ReasonCode.INVALID_FIELD,
            "launch_description.args.temperature",
        ),
        "float_min_commits": (
            {"deliverable_predicate": {**vp, "min_commits_past_base": 1.5}},
            ReasonCode.INVALID_FIELD,
            "deliverable_predicate.min_commits_past_base",
        ),
        # A non-string dict key cannot reach seal through the public API: the store's JSON
        # write turns {1: "x"} into {"1": "x"} before seal reads it, so it is not testable here.
        "runner_id_int": ({"runner_id": 5}, ReasonCode.UNKNOWN_RUNNER, "runner_id"),
        "runner_id_unhashable_list": ({"runner_id": [1]}, ReasonCode.UNKNOWN_RUNNER, "runner_id"),
    }


@pytest.mark.parametrize("name", list(_unsealable_cases()))
def test_seal_refuses_unsealable_values_and_non_string_runner(core_factory, store_root, name):
    overrides, code, field = _unsealable_cases()[name]
    core = core_factory()
    order_id = _draft(core, **overrides)

    # FR-002: floats / non-string keys are INVALID_FIELD naming the path; a non-string
    # runner_id is UNKNOWN_RUNNER (never a crash); every refusal writes nothing
    err = _refused(core, store_root, order_id, code, field)
    assert err.code is code, f"case {name}: expected {code}, got {err.code}"
    assert Store(store_root).read_order(order_id)["status"] == "draft", (
        f"case {name}: a refused seal must leave the order draft"
    )


# --- Seal state check precedes field checks (FR-011, FR-002) ----------------------------

NON_DRAFT_STATUSES = [
    s for s in ("sealed", "launching", "running", "delivered", "partial",
                "failed", "cancelled", "landed", "closed")
]


def _seal_outcome(core, actor, order_id):
    """Run seal_order; return the FactoryError it raised. Anything else is a test failure."""
    try:
        core.seal_order(actor, order_id)
    except FactoryError as err:
        return err
    except Exception as exc:  # noqa: BLE001 - turned into a descriptive failure
        pytest.fail(
            f"seal_order must refuse with a FactoryError, but raised "
            f"{type(exc).__name__}: {exc} (state check must run before reading the draft)"
        )
    pytest.fail("seal_order must refuse a non-draft order, but it returned normally")


def _non_draft_order(store_root, status, draft):
    store = Store(store_root, ids=lambda: "00000000000000bb")
    order_id = seed_order(
        store,
        {
            "order_id": "ord_00000000000000bb",
            "status": "draft",
            "repo": FIELDS["repo"],
            "draft": dict(FIELDS),
            "approval": None,
        },
        {"type": "created", "actor": "model", "from_status": None, "to_status": "draft"},
    )
    record = store.read_order(order_id)
    record["status"] = status
    record["draft"] = draft
    seed_commit(
        store,
        order_id,
        record,
        {"type": "sealed", "actor": "model", "reason": None,
         "from_status": "draft", "to_status": status},
    )
    return order_id


@pytest.mark.parametrize("status", NON_DRAFT_STATUSES)
@pytest.mark.parametrize("draft_kind", ["none", "empty", "missing_intent", "complete"])
def test_seal_non_draft_refused_before_field_checks(
    core_factory, store_root, status, draft_kind
):
    draft = {
        "none": None,
        "empty": {},
        "missing_intent": {k: v for k, v in FIELDS.items() if k != "intent"},
        "complete": dict(FIELDS),
    }[draft_kind]
    core = core_factory()
    order_id = _non_draft_order(store_root, status, draft)
    before = snapshot(store_root)

    # FR-011: only draft -> sealed exists; sealing from any other status is INVALID_TRANSITION,
    # even when the fields would also be MISSING_FIELD (state check runs first).
    err = _seal_outcome(core, "operator", order_id)
    assert err.code is ReasonCode.INVALID_TRANSITION, (
        f"sealing a {status} order (draft={draft_kind}) must be INVALID_TRANSITION "
        f"before any field check (FR-011), got {err.code}"
    )
    assert snapshot(store_root) == before, "a refused seal must change nothing in the store"
    assert Store(store_root).read_order(order_id)["status"] == status


def test_seal_actor_and_not_found_precede_transition_check(core_factory, store_root):
    core = core_factory()
    order_id = _non_draft_order(store_root, "sealed", None)
    before = snapshot(store_root)

    # data-model seal check order: INVALID_ACTOR, ORDER_NOT_FOUND, then INVALID_TRANSITION
    err = _seal_outcome(core, "admin", order_id)
    assert err.code is ReasonCode.INVALID_ACTOR, (
        f"a bad actor on a non-draft order must be INVALID_ACTOR first, got {err.code}"
    )
    err = _seal_outcome(core, "operator", "ord_ffffffffffffffff")
    assert err.code is ReasonCode.ORDER_NOT_FOUND, (
        f"an unknown order id must be ORDER_NOT_FOUND, got {err.code}"
    )
    err = _seal_outcome(core, "admin", "ord_ffffffffffffffff")
    assert err.code is ReasonCode.INVALID_ACTOR, "actor is checked before the order is looked up"
    assert snapshot(store_root) == before


# --- Wrong-typed required fields (FR-002; types from data-model.md) ----------------------
# The type contract is plan-sourced: data-model.md "Sealed request" gives string for intent,
# brief, repo, base_sha; object for launch_description (model: non-empty string) and
# deliverable_predicate. FR-002 itself only names the INVALID_FIELD refusal for base_sha.
# runner_id is left out: a non-string runner_id is pinned as UNKNOWN_RUNNER above.

_WRONG_TYPED = {
    "intent_bool": ({"intent": True}, "intent"),
    "intent_number": ({"intent": 5}, "intent"),
    "intent_list": ({"intent": ["Add a health endpoint"]}, "intent"),
    "brief_bool": ({"brief": True}, "brief"),
    "brief_number": ({"brief": 5}, "brief"),
    "brief_list": ({"brief": ["Implement GET /health"]}, "brief"),
    "repo_bool": ({"repo": True}, "repo"),
    "repo_number": ({"repo": 5}, "repo"),
    "repo_list": ({"repo": ["example/service"]}, "repo"),
    "base_sha_bool": ({"base_sha": True}, "base_sha"),
    "base_sha_number": ({"base_sha": 5}, "base_sha"),
    "base_sha_list": ({"base_sha": ["b" * 40]}, "base_sha"),
    "model_bool": (
        {"launch_description": {"model": True, "args": ["--fast"]}},
        "launch_description.model",
    ),
    "model_number": (
        {"launch_description": {"model": 5, "args": ["--fast"]}},
        "launch_description.model",
    ),
    "model_list": (
        {"launch_description": {"model": ["model-x"], "args": ["--fast"]}},
        "launch_description.model",
    ),
    "predicate_bool": ({"deliverable_predicate": True}, "deliverable_predicate"),
    "predicate_number": ({"deliverable_predicate": 5}, "deliverable_predicate"),
    "predicate_string": ({"deliverable_predicate": "branch factory/x"}, "deliverable_predicate"),
    "predicate_list": ({"deliverable_predicate": ["branch"]}, "deliverable_predicate"),
}


@pytest.mark.parametrize("name", list(_WRONG_TYPED))
def test_seal_rejects_wrong_typed_required_fields(core_factory, store_root, name):
    overrides, field = _WRONG_TYPED[name]
    core = core_factory()
    order_id = _draft(core, **overrides)
    store = Store(store_root)
    events_before = store.read_events(order_id)

    # FR-002: a required field of the wrong type is INVALID_FIELD naming that field
    _refused(core, store_root, order_id, ReasonCode.INVALID_FIELD, field)

    assert store.read_order(order_id)["status"] == "draft", (
        f"case {name}: a refused seal must leave the order draft (FR-002)"
    )
    assert store.read_events(order_id) == events_before, "refusal must append no event"
    assert raw_db.request_body(store_root, order_id) is None, (
        f"case {name}: a refused seal must not write request.json"
    )


def test_seal_still_accepts_correctly_typed_draft(core_factory, store_root):
    core = core_factory()
    order_id = _draft(core)

    # FR-002: the type checks refuse only wrong types; a valid draft still seals
    core.seal_order("operator", order_id)

    assert Store(store_root).read_order(order_id)["status"] == "sealed"


# --- Sealing fills the predicate branch (FR-003) ------------------------------------------
# FR-003 says the deliverable predicate is the branch, at least one commit past base, and the
# verify commands. Filling a missing branch from target_branch (factory/<order id>) is
# plan-sourced, not FR-003 text: specs/006-verification-results/spec.md lines 218-221 (a
# missing `branch` is `invalid_predicate`), core.py seal setting target_branch =
# factory/<order id> before request_hash, and tasks.md T193/T194.

def _branchless_predicate():
    return {k: v for k, v in FIELDS["deliverable_predicate"].items() if k != "branch"}


def test_seal_fills_the_predicate_branch(core_factory, store_root):
    core = core_factory()
    order_id = _draft(core, deliverable_predicate=_branchless_predicate())
    core.seal_order("operator", order_id)

    request = Store(store_root).read_request(order_id)
    expected_branch = f"factory/{order_id}"

    # FR-003: a branchless predicate gets the target branch as its branch
    assert request["target_branch"] == expected_branch
    assert request["deliverable_predicate"].get("branch") == expected_branch, (
        "sealing a draft whose predicate has no branch must set predicate branch to "
        f"factory/<order id> = {expected_branch!r} (FR-003); "
        f"got predicate {request['deliverable_predicate']!r}"
    )
    # the rest of the predicate is untouched
    assert {k: v for k, v in request["deliverable_predicate"].items() if k != "branch"} == (
        _branchless_predicate()
    ), "filling the branch must not alter the other predicate parts (FR-003)"

    # Plan-sourced (see section comment): the filled branch is hashed with the request
    stored_hash = request["request_hash"]
    assert stored_hash == request_hash(request)
    other = {**request, "deliverable_predicate": {**request["deliverable_predicate"],
                                                  "branch": "factory/other"}}
    # Guards request_hash's coverage of the predicate branch, not seal itself.
    assert request_hash(other) != stored_hash, (
        "the predicate branch must be covered by request_hash (FR-003)"
    )


def test_seal_keeps_a_named_predicate_branch(core_factory, store_root):
    core = core_factory()
    order_id = _draft(core)  # FIELDS predicate names branch "factory/x"
    core.seal_order("operator", order_id)

    request = Store(store_root).read_request(order_id)

    # FR-003: a predicate that already names a branch keeps it unchanged
    assert request["deliverable_predicate"]["branch"] == "factory/x", (
        "sealing must not overwrite a branch the draft predicate already names (FR-003)"
    )
    assert request["deliverable_predicate"] == FIELDS["deliverable_predicate"]
    assert request["target_branch"] == f"factory/{order_id}"


def test_seal_keeps_a_named_launch_branch_and_hashes_the_filled_one(core_factory, store_root):
    # FR-003 (A-002): seal fills args.branch only when the draft names none, before the request hash.
    core = core_factory()
    store = Store(store_root)

    named = _draft(core, launch_description={"model": "model-x", "args": {"brief": "b", "branch": "factory/named"}})
    core.seal_order("operator", named)
    assert store.read_request(named)["launch_description"]["args"] == {"brief": "b", "branch": "factory/named"}, (
        "FR-003: a branch the draft names must be kept"
    )

    filled = _draft(core, launch_description={"model": "model-x", "args": {"brief": "b"}})
    returned = core.seal_order("operator", filled)
    request = store.read_request(filled)
    assert request["launch_description"]["args"] == {"brief": "b", "branch": f"factory/{filled}"}
    assert returned == request["request_hash"] == request_hash(request), (
        "FR-003: the stored hash must cover the filled launch branch"
    )
