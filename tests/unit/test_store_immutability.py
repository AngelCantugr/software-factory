"""What the schema itself refuses (FR-004, FR-005, FR-006, FR-013, FR-019, SC-003)."""

import sqlite3
from contextlib import contextmanager

import pytest

from software_factory.errors import FactoryError, ReasonCode
from software_factory.sqlite_store import SqliteStore
from tests.support.raw_db import raw, try_replace
from tests.support.records import HASH, NOW, ORDER_A, dispatch, event, record, seal


@pytest.fixture
def store(store_root):
    with SqliteStore(store_root) as opened:
        yield opened


def refused_by_store(code, call):
    with pytest.raises(FactoryError) as caught:
        call()
    assert caught.value.code == code


def test_second_approval_or_attempt_refused(store, store_root):
    seal(store)
    dispatch(store)
    order = store.read_order(ORDER_A)

    other_approval = {"source": "operator_signal", "request_hash": "sha256:" + "cd" * 32, "at": NOW}
    refused_by_store(
        ReasonCode.ALREADY_DISPATCHED,
        lambda: store.commit(ORDER_A, {**order, "approval": other_approval}, event("dispatched", "sealed", "launching"), order["version"]),
    )
    other_marker = {**order["launch_attempt"], "process_token": "second"}
    refused_by_store(
        ReasonCode.ALREADY_DISPATCHED,
        lambda: store.commit(ORDER_A, {**order, "launch_attempt": other_marker}, event("dispatched", "sealed", "launching"), order["version"]),
    )
    assert store.read_order(ORDER_A) == order
    with raw(store_root) as conn:
        # The same refusal comes from the schema when a raw writer tries a second row.
        with pytest.raises(sqlite3.IntegrityError, match="ALREADY_DISPATCHED"):
            conn.execute("INSERT INTO approvals VALUES (?, 's', ?, ?)", (ORDER_A, HASH, NOW))
        with pytest.raises(sqlite3.IntegrityError, match="ALREADY_DISPATCHED"):
            conn.execute("INSERT INTO attempts VALUES (?, ?, NULL)", (ORDER_A, NOW))


def test_response_replaced_only_by_late_handle(store, store_root):
    seal(store)
    dispatch(store)
    order = store.read_order(ORDER_A)
    running = store.commit(
        ORDER_A,
        {**order, "status": "running", "launch_attempt": None, "response": {"handle": "first", "launched_at": NOW}},
        event("launched", "launching", "running"), order["version"],
    )
    replacement = {"handle": "second", "launched_at": NOW}
    refused_by_store(
        ReasonCode.STORE_IMMUTABLE,
        lambda: store.commit(ORDER_A, {**running, "response": replacement}, event("launched", "running", "running"), running["version"]),
    )
    assert store.read_order(ORDER_A)["response"]["handle"] == "first"

    late = store.commit(
        ORDER_A, {**running, "response": replacement}, event("late_handle", "running", "running", actor="core"), running["version"]
    )
    assert late["response"]["handle"] == "second"
    with raw(store_root) as conn:
        extra = conn.execute("SELECT extra FROM events WHERE type='late_handle'").fetchone()[0]
    assert '"earlier_handle": "first"' in extra


def test_event_update_and_delete_refused(store, store_root):
    seal(store)
    before = store.read_events(ORDER_A)
    with raw(store_root) as conn:
        with pytest.raises(sqlite3.IntegrityError, match="STORE_IMMUTABLE"):
            conn.execute("UPDATE events SET type='x' WHERE order_id=?", (ORDER_A,))
        with pytest.raises(sqlite3.IntegrityError, match="STORE_IMMUTABLE"):
            conn.execute("DELETE FROM events WHERE order_id=?", (ORDER_A,))
        with pytest.raises(sqlite3.IntegrityError, match="STORE_IMMUTABLE"):
            conn.execute("DELETE FROM orders WHERE order_id=?", (ORDER_A,))
    assert store.read_events(ORDER_A) == before


def test_replace_route_closed(store, store_root):
    seal(store)
    dispatch(store)
    before = (store.read_events(ORDER_A), store.read_request(ORDER_A), store.read_order(ORDER_A))
    with raw(store_root) as conn:
        for table, values in (
            ("events", {"order_id": ORDER_A, "seq": 1, "version": 1, "type": "x", "actor": "a", "at": NOW}),
            ("requests", {"order_id": ORDER_A, "body": "{}"}),
            ("approvals", {"order_id": ORDER_A, "source": "s", "request_hash": "h", "at": NOW}),
            ("attempts", {"order_id": ORDER_A, "consumed_at": NOW}),
            ("orders", {"order_id": ORDER_A, "status": "draft", "version": 1, "created_at": NOW, "created_ts": 0, "updated_at": NOW}),
        ):
            with pytest.raises(sqlite3.IntegrityError, match="STORE_IMMUTABLE|ALREADY_DISPATCHED"):
                try_replace(conn, table, **values)
    assert (store.read_events(ORDER_A), store.read_request(ORDER_A), store.read_order(ORDER_A)) == before


def test_sealed_request_is_write_once(store, store_root):
    store.create_order(record(), event())
    draft = store.read_order(ORDER_A)
    # A draft's request may be overwritten, by a seal that is then redone.
    with raw(store_root) as conn:
        conn.execute("INSERT INTO requests VALUES (?, '{\"stale\": true}')", (ORDER_A,))
    sealed = store.commit(
        ORDER_A, {**draft, "status": "sealed", "draft": None}, event("sealed", "draft", "sealed"), 1,
        request={"order_id": ORDER_A, "request_hash": HASH},
    )
    assert sealed["status"] == "sealed"
    assert store.read_request(ORDER_A) == {"order_id": ORDER_A, "request_hash": HASH}

    refused_by_store(
        ReasonCode.STORE_IMMUTABLE,
        lambda: store.commit(ORDER_A, {**sealed, "reason": "x"}, event("cancelled", "sealed", "sealed"), sealed["version"], request={"other": 1}),
    )
    with raw(store_root) as conn:
        with pytest.raises(sqlite3.IntegrityError, match="STORE_IMMUTABLE"):
            conn.execute("UPDATE requests SET body='{}' WHERE order_id=?", (ORDER_A,))
        with pytest.raises(sqlite3.IntegrityError, match="STORE_IMMUTABLE"):
            conn.execute("DELETE FROM requests WHERE order_id=?", (ORDER_A,))
    assert store.read_request(ORDER_A) == {"order_id": ORDER_A, "request_hash": HASH}
    assert store.read_order(ORDER_A)["version"] == sealed["version"], "the refused commit changed nothing"


@pytest.mark.parametrize("body", ["{not json", "[1, 2]", '"text"', "null", ""])
def test_read_request_tampered_body_refused(store, store_root, body):
    from tests.support.raw_db import set_request_body

    seal(store)
    set_request_body(store_root, ORDER_A, body)
    refused_by_store(ReasonCode.HASH_MISMATCH, lambda: store.read_request(ORDER_A))


def test_sealed_request_survives_status_regression(store, store_root):
    seal(store)
    sealed = store.read_order(ORDER_A)
    with raw(store_root) as conn:
        with pytest.raises(sqlite3.IntegrityError, match="STORE_IMMUTABLE"):
            conn.execute("UPDATE orders SET status='draft', version=version+1 WHERE order_id=?", (ORDER_A,))
    refused_by_store(
        ReasonCode.STORE_IMMUTABLE,
        lambda: store.commit(ORDER_A, {**sealed, "status": "draft"}, event("draft_updated", "sealed", "draft"), sealed["version"]),
    )
    assert store.read_order(ORDER_A) == sealed


def test_a_dispatched_event_consumes_approval_and_attempt_once(store):
    seal(store)
    sealed = store.read_order(ORDER_A)
    dispatched = event("dispatched", "sealed", "launching", request_hash=HASH, approval_source="operator_signal")
    refused_by_store(  # no approval and no marker: nothing would be consumed
        ReasonCode.STORE_IMMUTABLE,
        lambda: store.commit(ORDER_A, {**sealed, "status": "launching"}, dispatched, sealed["version"]),
    )
    refused_by_store(ReasonCode.STORE_IMMUTABLE, lambda: store.append_event(ORDER_A, dispatched, sealed["version"]))
    launching = dispatch(store)
    refused_by_store(  # a second dispatched event, even with the same rows
        ReasonCode.ALREADY_DISPATCHED,
        lambda: store.commit(ORDER_A, {**launching, "launch_attempt": None}, dispatched, launching["version"]),
    )
    assert [e["type"] for e in store.read_events(ORDER_A)].count("dispatched") == 1


GOOD_SHA = "ab" * 32


def artefact(**overrides):
    row = {
        "order_id": ORDER_A, "seq": 1, "kind": "transcript", "rel_path": "transcripts/main.jsonl",
        "sha256": GOOD_SHA, "bytes": 10, "saved_at": NOW,
    }
    return {**row, **overrides}


def insert_artefact(conn, verb="INSERT", suffix="", **overrides):
    row = artefact(**overrides)
    columns = ", ".join(row)
    marks = ", ".join("?" for _ in row)
    conn.execute(f"{verb} INTO artefacts ({columns}) VALUES ({marks}) {suffix}", tuple(row.values()))


def stored_artefacts(conn):
    return conn.execute("SELECT * FROM artefacts ORDER BY order_id, seq").fetchall()


@contextmanager
def stored_row(store, store_root):
    """A store holding one order and one saved transcript row, and a raw connection to it."""
    store.create_order(record(), event())
    with raw(store_root) as conn:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        assert "artefacts" in tables, "schema version 3 must have the artefacts table (FR-019)"
        insert_artefact(conn)
        yield conn


@pytest.mark.parametrize(
    "attempt",
    [
        pytest.param(lambda c: c.execute("UPDATE artefacts SET bytes = 11 WHERE seq = 1"), id="update"),
        pytest.param(lambda c: c.execute("UPDATE artefacts SET sha256 = ? WHERE seq = 1", ("cd" * 32,)), id="update-hash"),
        pytest.param(lambda c: c.execute("DELETE FROM artefacts WHERE seq = 1"), id="delete"),
        pytest.param(lambda c: insert_artefact(c, rel_path="transcripts/other.jsonl"), id="insert-reusing-seq"),
        pytest.param(
            lambda c: insert_artefact(c, "INSERT OR REPLACE", rel_path="transcripts/other.jsonl"),
            id="replace-reusing-seq",
        ),
    ],
)
def test_artefact_rows_are_write_once(store, store_root, attempt):
    """A saved transcript row can be neither changed, removed nor replaced (FR-013, FR-019)."""
    with stored_row(store, store_root) as stored:
        before = stored_artefacts(stored)
        assert len(before) == 1, "precondition: one stored artefact"
        with pytest.raises(sqlite3.IntegrityError, match="STORE_IMMUTABLE"):
            attempt(stored)
        assert stored_artefacts(stored) == before, "the stored artefact row must be untouched"


def test_artefact_saved_once_each_keeps_first_row(store, store_root):
    """The same file saved again (a new seq, same kind and path) is ignored, not stored twice (FR-013)."""
    with stored_row(store, store_root) as stored:
        before = stored_artefacts(stored)
        insert_artefact(
            stored, suffix="ON CONFLICT(order_id, kind, rel_path) DO NOTHING", seq=2, sha256="cd" * 32
        )
        assert stored_artefacts(stored) == before, "a conflicting insert must leave exactly the first row"
        insert_artefact(stored, seq=2, rel_path="transcripts/sub/agent-1.jsonl")
        assert [row[1] for row in stored_artefacts(stored)] == [1, 2], "a different file takes the next seq"


@pytest.mark.parametrize(
    ("override", "why"),
    [
        ({"kind": "settings"}, "kind other than transcript"),
        ({"rel_path": "/etc/passwd"}, "absolute rel_path"),
        ({"rel_path": "../escape.jsonl"}, "leading .. segment"),
        ({"rel_path": "transcripts/../../escape.jsonl"}, "embedded .. segment"),
        ({"rel_path": "a" * 201}, "rel_path of 201 bytes"),
        ({"rel_path": "\u00e9" * 101}, "rel_path of 202 bytes in 101 characters"),
        ({"sha256": "g" * 64}, "non-hex sha256"),
        ({"sha256": "AB" * 32}, "upper-case sha256"),
        ({"sha256": "ab" * 31}, "short sha256"),
        ({"sha256": "ab" * 33}, "long sha256"),
        ({"sha256": "sha256:" + GOOD_SHA}, "prefixed sha256"),
        ({"bytes": -1}, "negative byte size"),
    ],
)
def test_artefact_checks_refuse_bad_rows(store, store_root, override, why):
    """The CHECKs of data-model.md refuse a malformed artefact row (FR-013, FR-019)."""
    with stored_row(store, store_root) as stored:
        before = stored_artefacts(stored)
        with pytest.raises(sqlite3.IntegrityError, match="CHECK constraint failed"):
            insert_artefact(stored, seq=2, **override)
        assert stored_artefacts(stored) == before, f"a row with {why} must not be stored"


@pytest.mark.parametrize(
    "override",
    [{"rel_path": "a" * 200}, {"rel_path": "\u00e9" * 100}, {"rel_path": "transcripts/empty.jsonl", "bytes": 0}],
)
def test_artefact_checks_admit_boundary_rows(store, store_root, override):
    """The limits are inclusive: 200 bytes of path and a zero-byte file are stored (FR-013, FR-019)."""
    with stored_row(store, store_root) as stored:
        insert_artefact(stored, seq=2, **override)
        assert len(stored_artefacts(stored)) == 2
