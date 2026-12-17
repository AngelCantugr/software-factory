"""Dispatch refusal checks, in the FR-019 order, with the audit event of FR-012/SC-004.

Expected values are written out from the spec and the contract (core-api.md, research R8), never
computed by the core. Sealed orders come from the public create/update/seal path; consumed and
cancelled states are seeded with ``Store.commit`` (PR 4 intro).
"""


import pytest

from software_factory.core import OrderCore
from software_factory.errors import FactoryError
from software_factory.sqlite_store import SqliteStore as Store
from tests.fakes.runner import FakeRunner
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
UNKNOWN_ID = "ord_00000000000000ff"
OTHER_HASH = "sha256:" + "0" * 64


@pytest.fixture
def runner(tmp_path):
    return FakeRunner(tmp_path / "runner-calls.jsonl")


@pytest.fixture
def core(store_root, runner, fixed_clock, fixed_ids):
    return OrderCore(store_root, {"stub": runner}, clock=fixed_clock, ids=fixed_ids)


@pytest.fixture
def store(store_root, core):
    return Store(store_root)


def make_draft(core):
    return core.create_order("model", dict(FIELDS))


def make_sealed(core):
    order_id = make_draft(core)
    return order_id, core.seal_order("operator", order_id)


def seed(store, order_id, status):
    record = store.read_order(order_id)
    record["status"] = status
    seed_commit(
        store,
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


def refusal(core, *args):
    try:
        core.dispatch(*args)
    except FactoryError as err:
        return err
    pytest.fail(f"dispatch{args[:1] + args[2:]!r} must be refused with a FactoryError, but returned")


def file_bytes(store_root, order_id, name):
    """The order's stored state: its sealed request body, or every other row it owns."""
    if name == "request.json":
        return raw_db.request_body(store_root, order_id)
    rows = raw_db.order_rows(store_root, order_id)
    return repr({t: r for t, r in rows.items() if t != "events"})


def tree(store_root):
    """Every row of every table (the whole store's content)."""
    return raw_db.snapshot(store_root)


def only_new_event(store, order_id, before):
    new = store.read_events(order_id)[len(before):]
    assert len(new) == 1, f"a refused dispatch must append exactly one event, got {new!r}"
    return new[0]


@pytest.mark.parametrize(
    "bad_id",
    [UNKNOWN_ID, "ord_ZZZZZZZZZZZZZZZZ", "../etc", "", "ord_1", "x" * 300, None, 42],
)
def test_unknown_order_writes_nothing(core, store_root, runner, bad_id):
    make_sealed(core)  # the store exists and holds one real order
    before = tree(store_root)

    err = refusal(core, "operator", bad_id, {"request_hash": OTHER_HASH, "source": "operator_signal"})

    assert err.code == "ORDER_NOT_FOUND", (
        f"dispatch of unknown/malformed id {bad_id!r} must be ORDER_NOT_FOUND (FR-019), "
        f"got {err.code!r}"
    )
    assert tree(store_root) == before, (
        "ORDER_NOT_FOUND must write nothing, not even an event (FR-012)"
    )


@pytest.mark.parametrize("bad_actor", ["model", "core", "admin", "", None])
def test_non_operator_dispatch_audited(core, store, store_root, runner, bad_actor):
    order_id, sealed_hash = make_sealed(core)
    order_before = file_bytes(store_root, order_id, "order.json")
    request_before = file_bytes(store_root, order_id, "request.json")
    events_before = store.read_events(order_id)

    err = refusal(core, bad_actor, order_id, {"request_hash": sealed_hash, "source": "operator_signal"})

    assert err.code == "INVALID_ACTOR", (
        f"dispatch by actor {bad_actor!r} must be INVALID_ACTOR (FR-020), got {err.code!r}"
    )
    assert runner.launch_count(order_id) == 0, "a refused dispatch must launch nothing"
    event = only_new_event(store, order_id, events_before)
    assert event["type"] == "dispatch_refused"
    assert event["actor"] == "core", "dispatch_refused events carry actor core (FR-020)"
    assert event["reason"] == "INVALID_ACTOR"
    assert event["order_id"] == order_id
    assert file_bytes(store_root, order_id, "order.json") == order_before, (
        "an actor refusal must not change order.json, so no approval is recorded (FR-009)"
    )
    assert file_bytes(store_root, order_id, "request.json") == request_before
    assert store.read_order(order_id)["approval"] is None


def test_non_operator_dispatch_on_unknown_id_checks_actor_first(core, store_root, runner):
    make_sealed(core)
    before = tree(store_root)

    err = refusal(core, "model", UNKNOWN_ID, {"request_hash": OTHER_HASH, "source": "operator_signal"})

    assert err.code == "INVALID_ACTOR", (
        f"actor is checked before the order lookup, so model on an unknown id gets "
        f"INVALID_ACTOR, got {err.code!r} (FR-020)"
    )
    assert tree(store_root) == before, "an unknown id must write nothing, even for a bad actor"


def test_cancelled_order_refused(core, store, store_root, runner):
    order_id, sealed_hash = make_sealed(core)
    seed(store, order_id, "cancelled")

    err = refusal(core, "operator", order_id, {"request_hash": sealed_hash, "source": "operator_signal"})

    assert err.code == "ORDER_CANCELLED", (
        f"dispatch of a cancelled order must be ORDER_CANCELLED (FR-017), got {err.code!r}"
    )
    assert runner.launch_count(order_id) == 0
    assert store.read_order(order_id)["status"] == "cancelled"
    assert store.read_order(order_id)["approval"] is None


@pytest.mark.parametrize("approval", [None, "with-hash"])
def test_draft_refused_not_sealed(core, store, store_root, runner, approval):
    order_id = make_draft(core)
    signal = None if approval is None else {"request_hash": OTHER_HASH, "source": "operator_signal"}

    err = refusal(core, "operator", order_id, signal)

    assert err.code == "NOT_SEALED", (
        f"dispatch of a draft (approval {signal!r}) must be NOT_SEALED (FR-019), got {err.code!r}"
    )
    assert runner.launch_count(order_id) == 0
    assert store.read_order(order_id)["status"] == "draft"


@pytest.mark.parametrize("status", ["launching", "running", "failed"])
def test_consumed_attempt_refused(core, store, store_root, runner, status):
    order_id, sealed_hash = make_sealed(core)
    seed(store, order_id, status)
    launches_before = runner.launch_count(order_id)

    err = refusal(core, "operator", order_id, {"request_hash": sealed_hash, "source": "operator_signal"})

    assert err.code == "ALREADY_DISPATCHED", (
        f"dispatch of an order in {status} must be ALREADY_DISPATCHED, never NOT_SEALED "
        f"(FR-008, FR-019), got {err.code!r}"
    )
    assert runner.launch_count(order_id) == launches_before == 0, (
        "a consumed attempt must not reach the runner again (FR-008)"
    )
    assert store.read_order(order_id)["status"] == status


def test_unregistered_runner_refused_before_commit(
    core, store, store_root, runner, fixed_clock, fixed_ids
):
    order_id, sealed_hash = make_sealed(core)
    order_before = file_bytes(store_root, order_id, "order.json")
    events_before = store.read_events(order_id)
    # The same store, but the runner "stub" is no longer registered.
    bare = OrderCore(store_root, {}, clock=fixed_clock, ids=fixed_ids)

    err = refusal(bare, "operator", order_id, {"request_hash": sealed_hash, "source": "operator_signal"})

    assert err.code == "UNKNOWN_RUNNER", (
        f"a sealed order whose runner_id is unregistered must be UNKNOWN_RUNNER (FR-019), "
        f"got {err.code!r}"
    )
    assert file_bytes(store_root, order_id, "order.json") == order_before, (
        "UNKNOWN_RUNNER is raised before any commit, so order.json is untouched"
    )
    record = store.read_order(order_id)
    assert record["status"] == "sealed"
    assert record["approval"] is None, "no approval may be consumed on UNKNOWN_RUNNER"
    new_types = [e["type"] for e in store.read_events(order_id)[len(events_before):]]
    assert new_types == ["dispatch_refused"], (
        f"only the audit event may be appended, got {new_types!r}"
    )
    assert runner.launch_count(order_id) == 0


@pytest.mark.parametrize(
    "approval",
    [
        None,
        {},
        {"request_hash": "", "source": "operator_signal"},
        {"request_hash": None, "source": "operator_signal"},
        {"request_hash": 12345, "source": "operator_signal"},
        {"request_hash": ["x"], "source": "operator_signal"},
        {"hash": "anything"},
        "not-a-dict",
        ["request_hash"],
        {"request_hash": OTHER_HASH, "source": "operator_signal"},
    ],
    ids=[
        "none", "empty", "empty-hash", "null-hash", "int-hash", "list-hash", "wrong-key",
        "string", "list", "different-hash",
    ],
)
def test_each_bad_approval_signal_refused(core, store, store_root, runner, approval):
    order_id, _sealed_hash = make_sealed(core)
    order_before = file_bytes(store_root, order_id, "order.json")
    events_before = store.read_events(order_id)

    err = refusal(core, "operator", order_id, approval)

    assert err.code == "APPROVAL_REQUIRED", (
        f"approval signal {approval!r} must be refused with APPROVAL_REQUIRED (FR-005), "
        f"got {err.code!r}"
    )
    assert runner.launch_count(order_id) == 0
    assert store.read_order(order_id)["approval"] is None, "no approval may be recorded"
    assert file_bytes(store_root, order_id, "order.json") == order_before
    new_types = [e["type"] for e in store.read_events(order_id)[len(events_before):]]
    assert new_types == ["dispatch_refused"], (
        f"a refused approval records only the audit event, got {new_types!r}"
    )


@pytest.mark.parametrize(
    ("setup", "approval_kind", "code", "status"),
    [
        ("cancelled", "valid", "ORDER_CANCELLED", "cancelled"),
        ("draft", "valid", "NOT_SEALED", "draft"),
        ("running", "valid", "ALREADY_DISPATCHED", "running"),
        ("sealed", "missing", "APPROVAL_REQUIRED", "sealed"),
        ("sealed", "different", "APPROVAL_REQUIRED", "sealed"),
    ],
)
def test_refused_dispatch_event_and_unchanged_state(
    core, store, store_root, runner, setup, approval_kind, code, status
):
    if setup == "draft":
        order_id, sealed_hash = make_draft(core), OTHER_HASH
    else:
        order_id, sealed_hash = make_sealed(core)
        if setup != "sealed":
            seed(store, order_id, setup)
    approval = {
        "valid": {"request_hash": sealed_hash, "source": "operator_signal"},
        "missing": None,
        "different": {"request_hash": OTHER_HASH, "source": "operator_signal"},
    }[approval_kind]
    request_before = file_bytes(store_root, order_id, "request.json")
    order_before = file_bytes(store_root, order_id, "order.json")
    events_before = store.read_events(order_id)

    err = refusal(core, "operator", order_id, approval)

    assert err.code == code, f"expected {code}, got {err.code!r}"
    event = only_new_event(store, order_id, events_before)
    assert event["type"] == "dispatch_refused", "one dispatch_refused event per refusal (FR-012)"
    assert event["actor"] == "core", "dispatch_refused events carry actor core (FR-020)"
    assert event["reason"] == code
    assert event["order_id"] == order_id
    assert event["seq"] == len(events_before) + 1
    assert file_bytes(store_root, order_id, "request.json") == request_before, (
        "a refusal must leave request.json byte-identical (SC-004)"
    )
    assert file_bytes(store_root, order_id, "order.json") == order_before, (
        "a refusal must leave order.json byte-identical (SC-004)"
    )
    assert store.read_order(order_id)["status"] == status
    assert runner.launch_count(order_id) == 0


def tamper_request(store_root, order_id):
    """Change request.json after sealing, so its recomputed hash no longer matches request_hash."""
    raw_db.edit_sealed_request(store_root, order_id, lambda r: {**r, "intent": "A different intent"})


@pytest.mark.parametrize(
    ("setup", "tampered", "approval_kind", "code"),
    [
        ("cancelled", True, "valid", "ORDER_CANCELLED"),
        ("draft", False, "missing", "NOT_SEALED"),
        ("launching", True, "valid", "ALREADY_DISPATCHED"),
        ("running", True, "valid", "ALREADY_DISPATCHED"),
        ("failed", True, "valid", "ALREADY_DISPATCHED"),
        ("sealed", True, "missing", "HASH_MISMATCH"),
    ],
    ids=[
        "cancelled-and-wrong-hash", "draft-and-no-approval", "launching-and-wrong-hash",
        "running-and-wrong-hash", "failed-and-wrong-hash", "wrong-hash-and-no-approval",
    ],
)
def test_refusal_precedence_combinations(
    core, store, store_root, runner, setup, tampered, approval_kind, code
):
    if setup == "draft":
        order_id, sealed_hash = make_draft(core), OTHER_HASH
    else:
        order_id, sealed_hash = make_sealed(core)
        if setup != "sealed":
            seed(store, order_id, setup)
    if tampered:
        tamper_request(store_root, order_id)
    approval = {"valid": {"request_hash": sealed_hash, "source": "operator_signal"}, "missing": None}[approval_kind]

    err = refusal(core, "operator", order_id, approval)

    assert err.code == code, (
        f"with both conditions holding ({setup}, tampered={tampered}, approval={approval_kind}) "
        f"the earlier FR-019 check must win: expected {code}, got {err.code!r}"
    )
    assert runner.launch_count(order_id) == 0


def test_refusal_precedence_actor_before_unknown_id(core, store_root, runner):
    make_sealed(core)
    before = tree(store_root)

    err = refusal(core, "model", UNKNOWN_ID, {"request_hash": OTHER_HASH, "source": "operator_signal"})

    assert err.code == "INVALID_ACTOR", (
        f"actor is checked before the order lookup, got {err.code!r} (FR-019, FR-020)"
    )
    assert tree(store_root) == before, "an unknown id must write no event"


def _request_with(store_root, order_id, mutate):
    def change(request):
        mutate(request)
        return request

    raw_db.edit_sealed_request(store_root, order_id, change)


def _corrupt_unreadable(store_root, order_id):
    raw_db.set_request_body(store_root, order_id, "\ufffd\x00{not json")


def _corrupt_list(store_root, order_id):
    raw_db.set_request_body(store_root, order_id, "[1, 2, 3]")


def _corrupt_nan(store_root, order_id):
    _request_with(store_root, order_id, lambda r: r.update(conventions=float("nan")))


def _corrupt_infinity(store_root, order_id):
    _request_with(store_root, order_id, lambda r: r.update(conventions=float("inf")))


def _corrupt_runner_id_list(store_root, order_id):
    _request_with(store_root, order_id, lambda r: r.update(runner_id=["stub"]))


@pytest.mark.parametrize(
    ("corrupt", "code"),
    [
        (_corrupt_unreadable, "HASH_MISMATCH"),
        (_corrupt_list, "HASH_MISMATCH"),
        (_corrupt_nan, "HASH_MISMATCH"),
        (_corrupt_infinity, "HASH_MISMATCH"),
        (_corrupt_runner_id_list, "UNKNOWN_RUNNER"),
    ],
    ids=["unreadable", "not-an-object", "nan", "infinity", "non-string-runner-id"],
)
def test_corrupt_stored_request_refused_and_audited(
    core, store, store_root, runner, corrupt, code
):
    order_id, sealed_hash = make_sealed(core)
    corrupt(store_root, order_id)
    order_before = file_bytes(store_root, order_id, "order.json")
    events_before = store.read_events(order_id)

    err = refusal(core, "operator", order_id, {"request_hash": sealed_hash, "source": "operator_signal"})

    assert err.code == code, (
        f"a corrupt stored request must be refused with {code} (FR-019 order), got {err.code!r}"
    )
    event = only_new_event(store, order_id, events_before)
    assert event["type"] == "dispatch_refused"
    assert event["actor"] == "core"
    assert event["reason"] == code
    assert file_bytes(store_root, order_id, "order.json") == order_before
    assert runner.launch_count(order_id) == 0


def test_refusal_event_records_version_and_time(core, store, store_root, runner, fixed_clock):
    order_id, _sealed_hash = make_sealed(core)
    version = store.read_order(order_id)["version"]
    assert version == 2, "test setup: create (1) then seal (2) leaves a sealed order at version 2"
    events_before = store.read_events(order_id)
    fixed_clock.now = fixed_clock.now.replace(hour=15, minute=30)

    err = refusal(core, "operator", order_id, None)

    assert err.code == "APPROVAL_REQUIRED"
    event = only_new_event(store, order_id, events_before)
    assert event["type"] == "dispatch_refused"
    assert event["version"] == 2, (
        f"a refusal event records the order's current version (data-model), got {event['version']!r}"
    )
    assert event["at"] == "2026-01-01T15:30:00+00:00", (
        f"the refusal event time comes from the injected clock, got {event['at']!r}"
    )
