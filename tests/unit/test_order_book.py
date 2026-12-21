"""Order book reads: get_order, get_events and list_orders (FR-012, FR-013, FR-015, FR-020).

Expected values are written out from the spec, the contract (core-api.md) and the data model, never
computed by the core. Key names of the order summary come from the data-model order record fields
(plan-sourced); the list entry shape is the contract's `{order_id, repo, status, updated_at}`.
"""

import pytest

from software_factory.core import OrderCore
from software_factory.errors import FactoryError, ReasonCode
from software_factory.runner import Saved
from software_factory.sqlite_store import SqliteStore as Store
from tests.support import raw_db
from tests.support.seed import seed_commit

BASE = {
    "intent": "Add a health endpoint",
    "brief": "Implement GET /health returning 200.",
    "repo": "example/a",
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
T0 = "2026-01-01T12:00:00+00:00"  # the fixed_clock start
UNKNOWN_ID = "ord_00000000000000ff"


class HandleRunner:
    """Launch returns a handle full of marker text; lookup finds nothing; stop and release work."""

    def launch(self, order_id, launch_description):
        return "handle-RUNNER-TEXT"

    def lookup(self, order_id):
        return None

    def cancel(self, order_id, handle):
        return None

    def release(self, order_id, handle, launch_description):
        return None

    def save_transcripts(self, order_id, handle, launch_description):
        return Saved((), ("TRANSCRIPT_ABSENT",))


class FailingRunner:
    """Launch raises, so the order stays launching; lookup finds nothing, so resolve fails it."""

    def launch(self, order_id, launch_description):
        raise RuntimeError("runner says: boom")

    def lookup(self, order_id):
        return None


@pytest.fixture
def core(store_root, fixed_clock, fixed_ids):
    runners = {"stub": HandleRunner()}
    return OrderCore(store_root, runners, clock=fixed_clock, ids=fixed_ids, launch_grace=0)


def make_draft(core, repo="example/a"):
    return core.create_order("model", {**BASE, "repo": repo})


def make_sealed(core, repo="example/a"):
    order_id = make_draft(core, repo)
    return order_id, core.seal_order("operator", order_id)


def make_running(core, repo="example/a"):
    order_id, sealed_hash = make_sealed(core, repo)
    assert core.dispatch("operator", order_id, {"request_hash": sealed_hash, "source": "operator_signal"}) == "running"
    return order_id


def refusal_code(call, *args):
    try:
        call(*args)
    except FactoryError as err:
        return str(err.code)
    pytest.fail(f"{call.__name__}{args!r} must be refused with a FactoryError, but returned")


def test_get_order_fixed_fields(core, fixed_clock, store_root, fixed_ids):
    # FR-015, FR-013: a sealed order reads back as exactly the fixed fields.
    order_id = make_draft(core)
    fixed_clock.advance(minutes=5)
    core.seal_order("operator", order_id)
    assert order_id == "ord_0000000000000001"
    assert core.get_order("model", order_id) == {
        "order_id": "ord_0000000000000001",
        "repo": "example/a",
        "status": "sealed",
        "created_at": T0,
        "updated_at": "2026-01-01T12:05:00+00:00",
        "reason": None,
    }, "get_order must return exactly id, repo, status, timestamps and reason"

    # A running order adds nothing runner- or approval-derived (no handle, no approval, no hash).
    running = make_running(core, repo="example/b")
    summary = core.get_order("operator", running)
    assert summary is not None and set(summary) == {
        "order_id",
        "repo",
        "status",
        "created_at",
        "updated_at",
        "reason",
    }, "a running order's summary must still hold only the fixed fields"
    assert summary["status"] == "running"
    assert "RUNNER-TEXT" not in repr(summary), "runner text must not be returned (FR-015)"

    # The reason of a failed order is the fixed code (FR-015).
    failing = OrderCore(
        store_root, {"stub": FailingRunner()}, clock=fixed_clock, ids=fixed_ids, launch_grace=0
    )
    failed_id, sealed_hash = make_sealed(failing)
    assert refusal_code(failing.dispatch, "operator", failed_id, {"request_hash": sealed_hash, "source": "operator_signal"}) == (
        "LAUNCH_OUTCOME_UNKNOWN"
    )
    assert failing.resolve("core", failed_id) == "failed"
    failed = failing.get_order("core", failed_id)
    assert failed is not None
    assert (failed["status"], failed["reason"]) == ("failed", "LAUNCH_NOT_FOUND")
    assert "boom" not in repr(failed), "runner text must not be returned (FR-015)"

    # FR-013: an unknown id is ORDER_NOT_FOUND.
    assert refusal_code(core.get_order, "model", UNKNOWN_ID) == "ORDER_NOT_FOUND"


def test_get_events_ordered_and_append_only(core):
    # FR-012: events come back in seq order and later transitions never alter earlier ones.
    order_id, sealed_hash = make_sealed(core)
    first = core.get_events("model", order_id)
    assert first is not None, "get_events must return the order's events in seq order (FR-012)"
    assert [(e["seq"], e["type"]) for e in first] == [(1, "created"), (2, "sealed")]

    core.dispatch("operator", order_id, {"request_hash": sealed_hash, "source": "operator_signal"})
    later = core.get_events("core", order_id)
    assert later is not None, "get_events must return the order's events in seq order (FR-012)"
    assert [(e["seq"], e["type"]) for e in later] == [
        (1, "created"),
        (2, "sealed"),
        (3, "dispatched"),
        (4, "launched"),
    ]
    assert later[:2] == first, "earlier events must be unchanged by later transitions"
    assert [e["actor"] for e in later] == ["model", "operator", "operator", "operator"]


def test_list_across_repos_with_filters(core, fixed_clock):
    # FR-013, US4: orders of two repos list with id, repo, status and updated_at.
    a_draft = make_draft(core, "example/a")
    fixed_clock.advance(minutes=1)
    a_running = make_running(core, "example/a")  # created and dispatched at 12:01
    fixed_clock.advance(minutes=1)
    b_running = make_running(core, "example/b")  # created and dispatched at 12:02
    assert (a_draft, a_running, b_running) == (
        "ord_0000000000000001",
        "ord_0000000000000002",
        "ord_0000000000000003",
    )
    entry_a_draft = {
        "order_id": a_draft,
        "repo": "example/a",
        "status": "draft",
        "updated_at": T0,
    }
    entry_a_running = {
        "order_id": a_running,
        "repo": "example/a",
        "status": "running",
        "updated_at": "2026-01-01T12:01:00+00:00",
    }
    entry_b_running = {
        "order_id": b_running,
        "repo": "example/b",
        "status": "running",
        "updated_at": "2026-01-01T12:02:00+00:00",
    }

    def listed(**filters):
        result = core.list_orders("operator", **filters)
        assert result is not None, f"list_orders{filters!r} must return a list"
        return sorted(result, key=lambda entry: entry["order_id"])

    assert listed() == [entry_a_draft, entry_a_running, entry_b_running]
    assert listed(status="running") == [entry_a_running, entry_b_running]
    assert listed(repo="example/a") == [entry_a_draft, entry_a_running]
    assert listed(status="running", repo="example/a") == [entry_a_running]
    assert listed(status="sealed") == []


def test_list_edge_cases(core, store_root):
    # FR-013: no orders at all, and a repo with no orders, give an empty list.
    assert core.list_orders("operator") == [], "an empty book must list as []"
    order_id = make_draft(core, "example/a")
    assert core.list_orders("operator", repo="example/none") == [], (
        "a repo with no orders must list as []"
    )

    # FR-013: an unknown status filter is INVALID_FILTER, not an empty list.
    assert refusal_code(core.list_orders, "operator", None, "bogus") == "INVALID_FILTER"
    assert refusal_code(core.list_orders, "operator", "example/a", "RUNNING") == "INVALID_FILTER"

    # Research R3 (plan-sourced): directories without order.json and .tmp-* are not listed.
    (store_root / "ord_00000000000000aa").mkdir()
    tmp_dir = store_root / ".tmp-0123456789abcdef"
    tmp_dir.mkdir()
    (tmp_dir / "order.json").write_text("{}")
    (store_root / "ord_00000000000000bb").write_text("not a directory")
    listed = core.list_orders("operator")
    assert listed is not None
    assert [entry["order_id"] for entry in listed] == [order_id], (
        "only the complete order may be listed"
    )


@pytest.mark.parametrize("bad_actor", [None, "", "stranger", "Model", 7])
def test_reads_check_actor(core, bad_actor):
    # FR-020: a missing or other actor is INVALID_ACTOR on every read, even for a real order.
    order_id = make_draft(core)
    assert refusal_code(core.get_order, bad_actor, order_id) == "INVALID_ACTOR"
    assert refusal_code(core.get_events, bad_actor, order_id) == "INVALID_ACTOR"
    assert refusal_code(core.list_orders, bad_actor) == "INVALID_ACTOR"

    # FR-020: model, operator and core are all accepted.
    for actor in ("model", "operator", "core"):
        summary = core.get_order(actor, order_id)
        assert summary is not None and summary["status"] == "draft", f"get_order as {actor}"
        events = core.get_events(actor, order_id)
        assert [e["type"] for e in events or []] == ["created"], f"get_events as {actor}"
        listing = core.list_orders(actor)
        assert [e["order_id"] for e in listing or []] == [order_id], f"list_orders as {actor}"


def store_tree(store_root):
    """Every row of every table (the store's whole content)."""
    return raw_db.snapshot(store_root)


def test_get_events_unknown_id_and_reads_never_write(core, store_root):
    # FR-012, FR-013: an unknown id is ORDER_NOT_FOUND, not an empty event list.
    assert refusal_code(core.get_events, "model", UNKNOWN_ID) == "ORDER_NOT_FOUND"
    # FR-012, FR-013: reads write nothing.
    order_id, _ = make_sealed(core)
    store = Store(store_root)
    core.cancel_order("operator", order_id)
    events_before = [e["type"] for e in store.read_events(order_id)]
    assert events_before == ["created", "sealed", "cancelled"]

    for call, args in (
        (core.get_order, ("model", order_id)),
        (core.get_events, ("model", order_id)),
        (core.list_orders, ("model",)),
    ):
        before = store_tree(store_root)
        call(*args)
        assert store_tree(store_root) == before, f"{call.__name__} must not change any file"
        assert [e["type"] for e in store.read_events(order_id)] == events_before, (
            f"{call.__name__} must not append a recovered event"
        )


def test_list_skips_only_vanished_orders(core, monkeypatch):
    # FR-013: an order whose order.json vanishes between listing and read is skipped.
    kept = make_draft(core)
    vanishing = make_draft(core)
    real_read = core._store.read_order

    def vanish(order_id):
        if order_id == vanishing:
            raise FactoryError(ReasonCode.ORDER_NOT_FOUND)
        return real_read(order_id)

    monkeypatch.setattr(core._store, "read_order", vanish)
    assert [e["order_id"] for e in core.list_orders("operator")] == [kept]

    # Any other refusal from reading an order is not swallowed.
    def corrupt(order_id):
        if order_id == vanishing:
            raise FactoryError(ReasonCode.MISSING_FIELD, field="status")
        return real_read(order_id)

    monkeypatch.setattr(core._store, "read_order", corrupt)
    assert refusal_code(core.list_orders, "operator") == "MISSING_FIELD"


def test_cancel_sealed_and_running(core):
    # FR-017, US4: cancelling a sealed or a running order gives `cancelled` and one `cancelled`
    # event whose actor is the caller's (FR-020).
    sealed_id, _ = make_sealed(core)
    assert [e["type"] for e in core.get_events("core", sealed_id)] == ["created", "sealed"]
    assert core.cancel_order("model", sealed_id) == "cancelled", "cancel of a sealed order"
    assert core.get_order("core", sealed_id)["status"] == "cancelled"
    events = core.get_events("core", sealed_id)
    assert [e["type"] for e in events] == ["created", "sealed", "cancelled"]
    assert events[-1]["actor"] == "model", "cancel's actor is the caller's (FR-020)"
    assert (events[-1]["from_status"], events[-1]["to_status"]) == ("sealed", "cancelled")

    running_id = make_running(core, repo="example/b")
    assert len(core.get_events("core", running_id)) == 4
    assert core.cancel_order("operator", running_id) == "cancelled", "cancel of a running order"
    assert core.get_order("core", running_id)["status"] == "cancelled"
    events = core.get_events("core", running_id)
    types = [e["type"] for e in events]
    assert types == [
        "created",
        "sealed",
        "dispatched",
        "launched",
        "cancelled",
        "usage_missing",
        "released",
    ], (
        "cancel of a running order records cancelled, the default usage_missing, then released, "
        f"got {types} (005 FR-012, FR-013)"
    )
    assert events[-3]["actor"] == "operator", "cancel's actor is the caller's (FR-020)"
    assert (events[-3]["from_status"], events[-3]["to_status"]) == ("running", "cancelled")


@pytest.mark.parametrize(
    "status",
    ["launching", "delivered", "partial", "failed", "landed", "closed", "cancelled"],
)
def test_cancel_other_states_and_actor_refused(core, store_root, status):
    # FR-017, FR-011: cancel from draft, launching or any terminal state is INVALID_TRANSITION
    # and appends no event.
    draft_id = make_draft(core)
    assert refusal_code(core.cancel_order, "model", draft_id) == "INVALID_TRANSITION"
    assert [e["type"] for e in core.get_events("core", draft_id)] == ["created"]
    assert core.get_order("core", draft_id)["status"] == "draft"

    order_id, _ = make_sealed(core, repo="example/b")
    store = Store(store_root)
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
    count = len(core.get_events("core", order_id))
    assert count == 3
    assert refusal_code(core.cancel_order, "operator", order_id) == "INVALID_TRANSITION"
    assert len(core.get_events("core", order_id)) == count, "a refused cancel appends no event"
    assert core.get_order("core", order_id)["status"] == status

    # FR-020: a missing or other actor (core included) is INVALID_ACTOR, on a cancellable order
    # too, with no event and no status change.
    sealed_id, _ = make_sealed(core, repo="example/c")
    for bad_actor in (None, "", "core", "stranger", "Model", 7):
        assert refusal_code(core.cancel_order, bad_actor, sealed_id) == "INVALID_ACTOR", bad_actor
    assert [e["type"] for e in core.get_events("core", sealed_id)] == ["created", "sealed"]
    assert core.get_order("core", sealed_id)["status"] == "sealed"
    # Plan-sourced (core-api.md line 20 and the cancel_order check order; research.md line 146):
    # the actor is checked before the state, so a bad actor on a draft is INVALID_ACTOR.
    assert refusal_code(core.cancel_order, "core", draft_id) == "INVALID_ACTOR"


def test_cancel_unknown_order_refused(core, store_root):
    # FR-017: cancelling an id that names no order is ORDER_NOT_FOUND and writes nothing.
    make_sealed(core)  # a populated store, so a stray write would show up in the snapshot
    before = store_tree(store_root)
    assert refusal_code(core.cancel_order, "model", UNKNOWN_ID) == "ORDER_NOT_FOUND"
    assert store_tree(store_root) == before, "a refused cancel appends no event and writes nothing"


def test_reads_are_read_only(core, store_root):
    # FR-012, FR-014: get_order, get_events and list_orders write nothing.
    store = Store(store_root)
    ahead_ids = []
    for repo in ("example/a", "example/b"):
        order_id, _ = make_sealed(core, repo=repo)
        core.cancel_order("operator", order_id)
        ahead_ids.append(order_id)
    draft_id = make_draft(core, repo="example/c")

    def state():
        return raw_db.snapshot(store_root)

    events_before = {i: [e["type"] for e in store.read_events(i)] for i in ahead_ids}
    assert all(types == ["created", "sealed", "cancelled"] for types in events_before.values())
    before = state()

    for actor in ("model", "operator", "core"):
        for order_id in (*ahead_ids, draft_id):
            core.get_order(actor, order_id)
            core.get_events(actor, order_id)
        core.list_orders(actor)
        core.list_orders(actor, repo="example/a", status="sealed")
        core.list_orders(actor, status="cancelled")

    assert state() == before, "reads must not change any stored row"
    for order_id in ahead_ids:
        assert [e["type"] for e in store.read_events(order_id)] == events_before[order_id], (
            "a read must not append a recovered event"
        )


def test_refused_cancel_appends_no_event(core, store_root):
    # FR-017: cancelling any state other than sealed/running is refused with INVALID_TRANSITION,
    # and a refusal appends no event (core-api.md).
    store = Store(store_root)
    order_id = make_draft(core)
    tree_before = store_tree(store_root)

    assert refusal_code(core.cancel_order, "operator", order_id) == str(
        ReasonCode.INVALID_TRANSITION
    ), "cancelling a draft must be refused with INVALID_TRANSITION (FR-017)"

    events = store.read_events(order_id)
    assert [e["type"] for e in events] == ["created"], (
        f"a refused cancel must append no event; got {[e['type'] for e in events]!r} (FR-017)"
    )
    assert store_tree(store_root) == tree_before, (
        "a refused cancel must leave the store unchanged (FR-017)"
    )


def require_read(core, name):
    """The core's read `name`, or an explicit failure naming the missing operation."""
    read = getattr(core, name, None)
    if read is None:
        pytest.fail(f"OrderCore must offer the public read `{name}(actor, order_id)` (FR-002)")
    return read


def test_sealed_hash_read(core, store_root):
    # FR-002, FR-004: the sealed request hash is a core read, so the CLI never touches the store.
    sealed_hash = require_read(core, "sealed_hash")

    # A sealed order returns exactly the hash seal_order returned (derived from the seal, not the read).
    order_id, expected_hash = make_sealed(core)
    assert isinstance(expected_hash, str) and len(expected_hash) > 0
    assert sealed_hash("operator", order_id) == expected_hash, (
        "sealed_hash must return the sealed request hash of a sealed order (FR-002)"
    )

    # Plan-sourced (contracts/cli.md, tasks.md T024): every other status is None, with no refusal.
    draft_id = make_draft(core, "example/a")
    assert sealed_hash("operator", draft_id) is None, "a draft order has no sealed hash: None"
    running_id = make_running(core, "example/b")
    assert sealed_hash("operator", running_id) is None, "a running order reads None, not its hash"
    store = Store(store_root)
    for status in ("launching", "delivered", "partial", "failed", "cancelled"):
        seeded_id, _ = make_sealed(core, "example/c")
        record = store.read_order(seeded_id)
        record["status"] = status
        seed_commit(
            store,
            seeded_id,
            record,
            {"type": status, "actor": "core", "reason": None, "from_status": "sealed", "to_status": status},
        )
        assert core.get_order("core", seeded_id)["status"] == status
        assert sealed_hash("operator", seeded_id) is None, (
            f"a {status} order must read None from sealed_hash, with no refusal of its own (FR-004)"
        )

    # Plan-sourced (contracts/cli.md, tasks.md T024): unknown id and actor checks.
    assert refusal_code(sealed_hash, "operator", UNKNOWN_ID) == "ORDER_NOT_FOUND"
    for bad_actor in ("core", "runner", "model", None, "stranger"):
        assert refusal_code(sealed_hash, bad_actor, order_id) == "INVALID_ACTOR", (
            f"sealed_hash is operator-only; actor {bad_actor!r} must be refused (FR-002)"
        )

    # FR-002: the read writes nothing.
    before = store_tree(store_root)
    sealed_hash("operator", order_id)
    assert store_tree(store_root) == before, "sealed_hash must not change any stored row"


def test_list_artefacts_read(core, store_root):
    # FR-002: the artefact list is a core read, so the CLI never reads the store directly.
    list_artefacts = require_read(core, "list_artefacts")

    # Plan-sourced (data-model.md artefacts table, tasks.md T026): rows seeded raw, out of seq order.
    order_id = make_draft(core)
    other_id = make_draft(core, "example/b")
    empty_id = make_draft(core, "example/c")
    rows = [
        (order_id, 3, "transcript", "s/c.jsonl", "c" * 64, 30, "2026-01-01T12:03:00+00:00"),
        (order_id, 1, "transcript", "s/a.jsonl", "a" * 64, 0, "2026-01-01T12:01:00+00:00"),
        (order_id, 2, "transcript", "s/b.jsonl", "b" * 64, 20, "2026-01-01T12:02:00+00:00"),
        (other_id, 1, "transcript", "s/z.jsonl", "d" * 64, 99, "2026-01-01T12:09:00+00:00"),
    ]
    with raw_db.raw(store_root) as conn:
        for row in rows:
            conn.execute(
                "INSERT INTO artefacts (order_id, seq, kind, rel_path, sha256, bytes, saved_at)"
                " VALUES (?,?,?,?,?,?,?)",
                row,
            )

    result = list_artefacts("operator", order_id)
    assert result == (
        (1, "transcript", "a" * 64, 0, "2026-01-01T12:01:00+00:00"),
        (2, "transcript", "b" * 64, 20, "2026-01-01T12:02:00+00:00"),
        (3, "transcript", "c" * 64, 30, "2026-01-01T12:03:00+00:00"),
    ), "list_artefacts must return (seq, kind, sha256, bytes, saved_at) tuples in seq order, this order only"
    assert "jsonl" not in repr(result), "list_artefacts must never return a path (FR-002)"

    assert list_artefacts("operator", empty_id) == (), "an order with no artefacts gives an empty tuple"

    assert refusal_code(list_artefacts, "operator", UNKNOWN_ID) == "ORDER_NOT_FOUND"
    for bad_actor in ("core", "runner", "model", None):
        assert refusal_code(list_artefacts, bad_actor, order_id) == "INVALID_ACTOR", (
            f"list_artefacts is operator-only; actor {bad_actor!r} must be refused (FR-002)"
        )

    # FR-002: the read writes nothing.
    before = store_tree(store_root)
    list_artefacts("operator", order_id)
    assert store_tree(store_root) == before, "list_artefacts must not change any stored row"
