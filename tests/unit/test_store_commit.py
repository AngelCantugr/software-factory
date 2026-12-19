"""SqliteStore orders, events and commits (FR-001, FR-002, FR-004, FR-006, FR-007, FR-008, FR-017)."""

import json

import pytest

from software_factory.errors import FactoryError, IdCollision, ReasonCode, StoreConflict
from software_factory.sqlite_store import SqliteStore
from tests.support.raw_db import raw
from tests.support.records import (
    HASH,
    MARKER,
    NOW,
    ORDER_A,
    ORDER_B,
    dispatch,
    event,
    record,
    seal,
)

UNKNOWN = "ord_00000000000000ff"


@pytest.fixture
def store(store_root):
    with SqliteStore(store_root) as opened:
        yield opened


def counts(store_root):
    with raw(store_root) as conn:
        return {
            t: conn.execute(f"SELECT count(*) FROM {t}").fetchone()[0]
            for t in ("orders", "requests", "approvals", "attempts", "responses", "events")
        }


def test_create_and_read_round_trip(store):
    created = store.create_order(record(), event())

    assert created == ORDER_A
    order = store.read_order(ORDER_A)
    assert order == {
        "order_id": ORDER_A, "repo": "repo-a", "status": "draft", "version": 1,
        "created_at": NOW, "updated_at": NOW, "draft": {"intent": "x"}, "approval": None,
        "launch_attempt": None, "response": None, "reason": None,
    }
    assert store.read_events(ORDER_A) == [
        {"order_id": ORDER_A, "seq": 1, "version": 1, "type": "created", "actor": "operator",
         "reason": None, "from_status": None, "to_status": "draft", "at": NOW}
    ]


def test_duplicate_order_id_refused(store, store_root):
    store.create_order(record(), event())
    before = store.read_order(ORDER_A)
    with pytest.raises(IdCollision):
        store.create_order(record(repo="other"), event())
    assert store.read_order(ORDER_A) == before
    assert counts(store_root)["events"] == 1


def test_unknown_order_refused_everywhere(store, store_root):
    before = counts(store_root)
    calls = [
        lambda: store.read_order(UNKNOWN),
        lambda: store.commit(UNKNOWN, record(UNKNOWN), event("sealed"), 1),
        lambda: store.append_event(UNKNOWN, event("dispatch_refused"), 1),
        lambda: store.clear_marker(UNKNOWN, 1),
        lambda: store.read_events(UNKNOWN),
        lambda: store.read_request(UNKNOWN),
        lambda: store.read_order("not-an-id"),
    ]
    for call in calls:
        with pytest.raises(FactoryError) as caught:
            call()
        assert caught.value.code == ReasonCode.ORDER_NOT_FOUND
    assert counts(store_root) == before


def test_read_events_order_and_list_ids(store):
    store.create_order(record(ORDER_B), event())
    store.create_order(record(ORDER_A), event())
    store.commit(ORDER_A, {**store.read_order(ORDER_A), "status": "sealed"}, event("sealed", "draft", "sealed"), 1)
    store.append_event(ORDER_A, event("dispatch_refused", "sealed", "sealed"), 2)

    assert store.list_order_ids() == [ORDER_A, ORDER_B]
    assert [(e["seq"], e["type"]) for e in store.read_events(ORDER_A)] == [
        (1, "created"), (2, "sealed"), (3, "dispatch_refused")
    ]


def test_commit_writes_order_and_event_together(store, store_root):
    store.create_order(record(), event())
    written = store.commit(
        ORDER_A, {**store.read_order(ORDER_A), "status": "sealed", "draft": None},
        event("sealed", "draft", "sealed"), 1,
    )
    assert written["version"] == 2 and written["status"] == "sealed" and written["draft"] is None
    events = store.read_events(ORDER_A)
    assert [(e["seq"], e["version"], e["type"]) for e in events] == [(1, 1, "created"), (2, 2, "sealed")]
    assert "recovered" not in events[1]
    assert store.read_order(ORDER_A) == written


def test_stale_version_conflicts_and_writes_nothing(store, store_root):
    store.create_order(record(), event())
    before = counts(store_root)
    order = store.read_order(ORDER_A)
    with pytest.raises(StoreConflict) as raised:
        store.commit(ORDER_A, {**order, "status": "sealed"}, event("sealed"), 7)
    assert not isinstance(raised.value, FactoryError)
    assert counts(store_root) == before
    assert store.read_order(ORDER_A) == order


def test_append_event_is_event_only_and_version_checked(store):
    store.create_order(record(), event())
    order = store.read_order(ORDER_A)
    with pytest.raises(StoreConflict):
        store.append_event(ORDER_A, event("dispatch_refused", "draft", "draft"), 2)
    assert len(store.read_events(ORDER_A)) == 1

    stored = store.append_event(ORDER_A, event("dispatch_refused", "draft", "draft"), 1)
    assert stored["seq"] == 2 and stored["version"] == 1, "event-only: the current version"
    assert store.read_order(ORDER_A) == order, "no order field changed"


def test_clear_marker_no_event_no_version(store, store_root):
    seal(store)
    dispatch(store)
    before_events = store.read_events(ORDER_A)
    version = store.read_order(ORDER_A)["version"]
    assert store.read_order(ORDER_A)["launch_attempt"] == MARKER

    with pytest.raises(StoreConflict):
        store.clear_marker(ORDER_A, version - 1)
    assert store.read_order(ORDER_A)["launch_attempt"] == MARKER

    assert store.clear_marker(ORDER_A, version) is None
    order = store.read_order(ORDER_A)
    assert order["launch_attempt"] is None and order["version"] == version
    assert store.read_events(ORDER_A) == before_events
    assert counts(store_root)["attempts"] == 1, "the consumed attempt row stays"


def test_side_tables_map_equal_new_and_marker_rules(store, store_root):
    seal(store)
    launching = dispatch(store)
    assert launching["approval"] == {"source": "operator_signal", "request_hash": HASH, "at": NOW}
    assert launching["launch_attempt"] == MARKER

    # An equal approval and marker on a later commit is a no-op.
    order = store.read_order(ORDER_A)
    store.commit(ORDER_A, {**order, "reason": "kept"}, event("launch_outcome_unknown", "launching", "launching"), order["version"])
    assert counts(store_root)["approvals"] == 1 and counts(store_root)["attempts"] == 1

    # The marker is not written by any other event type.
    other = record(ORDER_B)
    store.create_order(other, event())
    fresh = store.read_order(ORDER_B)
    with pytest.raises(FactoryError) as caught:
        store.commit(ORDER_B, {**fresh, "launch_attempt": MARKER}, event("draft_updated", "draft", "draft"), 1)
    assert caught.value.code == ReasonCode.STORE_IMMUTABLE
    assert store.read_order(ORDER_B) == fresh

    # launching, then running (marker cleared with the commit), then cancelled.
    order = store.read_order(ORDER_A)
    running = store.commit(
        ORDER_A,
        {**order, "status": "running", "launch_attempt": None,
         "response": {"handle": "h1", "launched_at": NOW}},
        event("launched", "launching", "running"), order["version"],
    )
    assert running["launch_attempt"] is None and running["response"]["handle"] == "h1"
    cancelled = store.commit(
        ORDER_A, {**running, "status": "cancelled"}, event("cancelled", "running", "cancelled"), running["version"]
    )
    assert cancelled["approval"] == launching["approval"] and cancelled["response"] == running["response"]


def test_marker_fields_round_trip(store):
    seal(store)
    dispatch(store, marker={"pid": 1, "process_token": "t", "started_at": NOW, "pid_start": None})
    assert store.read_order(ORDER_A)["launch_attempt"] == {
        "pid": 1, "process_token": "t", "started_at": NOW, "pid_start": None
    }


# -- commit_artefacts (FR-013, FR-014, FR-015) --------------------------------------------------

from collections import namedtuple  # noqa: E402

# The shape of the runner port's SavedFile (rel_path, sha256, bytes), kept local so these tests
# need nothing from the runner module.
File = namedtuple("File", "rel_path sha256 bytes")

SHA_MAIN = "a1" * 32
SHA_SUB = "b2" * 32
SHA_CHANGED = "c3" * 32
SECRET_PATH = "/home/user/.claude/projects/SECRET-PATH-MARKER/session.jsonl"


def _events(store_root):
    """(type, reason, extra-dict) for every event, in seq order, read from the file."""
    with raw(store_root) as conn:
        rows = conn.execute("SELECT type, reason, extra FROM events ORDER BY seq").fetchall()
    return [(t, r, json.loads(x) if x else {}) for t, r, x in rows]


def _artefact_rows(store_root):
    with raw(store_root) as conn:
        return conn.execute(
            "SELECT seq, kind, rel_path, sha256, bytes FROM artefacts ORDER BY seq"
        ).fetchall()


def _sealed(store):
    assert hasattr(store, "commit_artefacts"), (
        "FR-013: SqliteStore must define commit_artefacts(order_id, files, problems, version)"
    )
    seal(store)
    return store.read_order(ORDER_A)


def test_commit_artefacts_rows_and_events(store, store_root):
    order = _sealed(store)
    before_events = _events(store_root)
    main = File("transcripts/main.jsonl", SHA_MAIN, 120)
    sub = File("transcripts/agent-1.jsonl", SHA_SUB, 45)

    store.commit_artefacts(
        ORDER_A, (main, sub), ("TRANSCRIPT_UNSAFE", "TRANSCRIPT_UNSAFE"), order["version"]
    )

    # FR-013: one write-once row per file, seq allocated by the store, sha256 and size recorded.
    rows = _artefact_rows(store_root)
    assert [(k, p, h, b) for _, k, p, h, b in rows] == [
        ("transcript", "transcripts/main.jsonl", SHA_MAIN, 120),
        ("transcript", "transcripts/agent-1.jsonl", SHA_SUB, 45),
    ], "FR-013: one artefact row per saved file, with its SHA-256 and byte size"
    seqs = [r[0] for r in rows]
    assert len(set(seqs)) == 2 and seqs == sorted(seqs), "FR-013: distinct seq values, in order"
    assert [a[:4] for a in store.read_artefacts(ORDER_A)] == [
        (seqs[0], "transcript", SHA_MAIN, 120),
        (seqs[1], "transcript", SHA_SUB, 45),
    ]

    # FR-013: one transcript_saved event per new row, naming its seq, sha256 and bytes.
    new_events = _events(store_root)[len(before_events):]
    saved = [e for e in new_events if e[0] == "transcript_saved"]
    assert [e[2] for e in saved] == [
        {"seq": seqs[0], "sha256": SHA_MAIN, "bytes": 120},
        {"seq": seqs[1], "sha256": SHA_SUB, "bytes": 45},
    ], "FR-013: transcript_saved carries extra.seq, extra.sha256, extra.bytes for each row"

    # FR-015: one usage_missing per problem, reason TRANSCRIPT_UNSAFE, a fixed index and never a path.
    missing = [e for e in new_events if e[0] == "usage_missing"]
    assert [(e[1], e[2].get("ref")) for e in missing] == [
        ("TRANSCRIPT_UNSAFE", "path-1"),
        ("TRANSCRIPT_UNSAFE", "path-2"),
    ], "FR-015: one usage_missing per unsafe path, extra.ref path-1, path-2"
    assert len(new_events) == 4, f"FR-013/FR-015: exactly 2 saved + 2 missing events, got {new_events}"

    # The order itself is untouched: same status, same fields.
    after = store.read_order(ORDER_A)
    assert after["status"] == order["status"] == "sealed", "the order's status never changes"

    # An absent session records one usage_missing with reason TRANSCRIPT_ABSENT (FR-015).
    store.commit_artefacts(ORDER_A, (), ("TRANSCRIPT_ABSENT",), after["version"])
    absent = [e for e in _events(store_root)[len(before_events) + 4:]]
    assert [(e[0], e[1]) for e in absent] == [("usage_missing", "TRANSCRIPT_ABSENT")]


def test_commit_artefacts_never_stores_a_path_in_events(store, store_root):
    order = _sealed(store)
    store.commit_artefacts(
        ORDER_A, (File("transcripts/main.jsonl", SHA_MAIN, 1),), ("TRANSCRIPT_UNSAFE",),
        order["version"],
    )
    with raw(store_root) as conn:
        blob = repr(conn.execute("SELECT * FROM events").fetchall())
    assert "/home/" not in blob and SECRET_PATH not in blob, "FR-015: no path in any event"


def test_commit_artefacts_stale_version_conflicts_and_writes_nothing(store, store_root):
    order = _sealed(store)
    before = (_events(store_root), _artefact_rows(store_root))

    with pytest.raises(StoreConflict):
        store.commit_artefacts(
            ORDER_A, (File("transcripts/main.jsonl", SHA_MAIN, 9),), ("TRANSCRIPT_ABSENT",),
            order["version"] + 5,
        )

    assert (_events(store_root), _artefact_rows(store_root)) == before, (
        "a stale version writes no row and no event"
    )
    assert store.read_order(ORDER_A) == order


def test_commit_artefacts_is_atomic(store, store_root):
    order = _sealed(store)
    before = (_events(store_root), _artefact_rows(store_root))
    good = File("transcripts/main.jsonl", SHA_MAIN, 9)
    bad = File("/absolute/escapes.jsonl", SHA_SUB, 9)  # the artefacts table refuses an absolute path

    with pytest.raises(FactoryError):
        store.commit_artefacts(ORDER_A, (good, bad), ("TRANSCRIPT_ABSENT",), order["version"])

    assert (_events(store_root), _artefact_rows(store_root)) == before, (
        "FR-013: rows and events commit together or not at all"
    )


def test_commit_artefacts_idempotent_and_refuses_hash_change(store, store_root):
    order = _sealed(store)
    main = File("transcripts/main.jsonl", SHA_MAIN, 120)
    sub = File("transcripts/agent-1.jsonl", SHA_SUB, 45)
    problems = ("TRANSCRIPT_UNSAFE",)
    store.commit_artefacts(ORDER_A, (main, sub), problems, order["version"])
    settled = (_events(store_root), _artefact_rows(store_root))

    # US3 scenario 5 / FR-013: the same files and problems again add no row and no event.
    store.commit_artefacts(
        ORDER_A, (main, sub), problems, store.read_order(ORDER_A)["version"]
    )
    assert (_events(store_root), _artefact_rows(store_root)) == settled, (
        "US3 scenario 5: committing the same files and problems twice writes nothing the second time"
    )

    # A new file beside an existing one is added once; the existing one is not duplicated.
    third = File("transcripts/agent-2.jsonl", "d4" * 32, 7)
    store.commit_artefacts(
        ORDER_A, (main, third), problems, store.read_order(ORDER_A)["version"]
    )
    assert [r[2] for r in _artefact_rows(store_root)] == [
        "transcripts/main.jsonl", "transcripts/agent-1.jsonl", "transcripts/agent-2.jsonl",
    ]
    settled = (_events(store_root), _artefact_rows(store_root))

    # FR-014: an existing rel_path with a different sha256 refuses, and writes nothing, not even
    # the genuinely new file committed in the same call.
    changed = File("transcripts/main.jsonl", SHA_CHANGED, 120)
    fresh = File("transcripts/agent-3.jsonl", "e5" * 32, 3)
    with pytest.raises(FactoryError) as refused:
        store.commit_artefacts(
            ORDER_A, (changed, fresh), ("TRANSCRIPT_ABSENT",),
            store.read_order(ORDER_A)["version"],
        )
    assert refused.value.code == ReasonCode.TRANSCRIPT_NOT_SAVED, (
        "FR-014: a changed hash for a saved path refuses with TRANSCRIPT_NOT_SAVED"
    )
    assert (_events(store_root), _artefact_rows(store_root)) == settled, (
        "FR-014: the refused call writes no row and no event"
    )


def test_commit_artefacts_events_carry_the_current_status(store, store_root):
    # Plan-sourced (data-model.md event-only list; sqlite_store `_event(type_, "core", status,
    # status, ...)`; tests/support/audit.py `_replay`): an event-only event is written with
    # from_status == to_status == the order's current status. FR-015 gives the event types.
    seal(store)
    order = dispatch(store)
    assert order["status"] == "launching"

    store.commit_artefacts(
        ORDER_A, (File("transcripts/main.jsonl", SHA_MAIN, 120),), ("TRANSCRIPT_UNSAFE",),
        order["version"],
    )
    store.commit_artefacts(ORDER_A, (), ("TRANSCRIPT_ABSENT",), order["version"])

    with raw(store_root) as conn:
        rows = conn.execute(
            "SELECT type, reason, from_status, to_status FROM events"
            " WHERE type IN ('transcript_saved', 'usage_missing') ORDER BY seq"
        ).fetchall()
    assert [(t, r) for t, r, _, _ in rows] == [
        ("transcript_saved", None),
        ("usage_missing", "TRANSCRIPT_UNSAFE"),
        ("usage_missing", "TRANSCRIPT_ABSENT"),
    ], "FR-015: one transcript_saved, then one usage_missing per problem"
    assert [(t, f, s) for t, _, f, s in rows] == [
        ("transcript_saved", "launching", "launching"),
        ("usage_missing", "launching", "launching"),
        ("usage_missing", "launching", "launching"),
    ], "event-only events carry from_status == to_status == the order's current status, not NULL"
