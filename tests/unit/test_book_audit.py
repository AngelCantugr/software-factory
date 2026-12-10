"""The book audit (tests/support/audit.py) flags exactly what FR-007 says, and nothing else.

Each check has one test that plants exactly its violation (through the raw_db idioms: drop the
trigger, tamper, restore) and expects exactly that violation back; a clean book passes. Expected
values come from the spec text, never from the audit. Violations are ``(order_id | None, check)``.
"""

import io
import json
import os
from types import SimpleNamespace

import pytest

from software_factory.errors import FactoryError
from software_factory.sqlite_store import SqliteStore
from tests.support import raw_db
from tests.support.audit import CHECKS, assert_clean, audit_book
from tests.support.journey import Journey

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
MARKER = "RUNNER-SECRET-MARKER-91c4"


def _seal(book, name, **overrides):
    order_id, request_hash = book.j.seal({**FIELDS, **overrides})
    setattr(book, name, order_id)
    book.hashes[name] = request_hash
    return order_id, request_hash


def make_book(tmp_path, marker=None):
    j = Journey(tmp_path)
    core = j.core()
    book = SimpleNamespace(j=j, hashes={})

    book.draft = core.create_order("operator", FIELDS)
    core.update_draft("operator", book.draft, {"conventions": "tabs"})

    _seal(book, "refused")
    refusal = j.dispatch(book.refused, "0" * 64)  # a wrong hash: refused, with an audit event
    assert isinstance(refusal, FactoryError), "setup: the wrong-hash dispatch must be refused"

    _seal(book, "run_a")
    assert j.dispatch(book.run_a, book.hashes["run_a"]) == "running", "setup: run_a must be running"
    _seal(book, "run_b")
    assert j.dispatch(book.run_b, book.hashes["run_b"]) == "running", "setup: run_b must be running"

    _seal(book, "cancelled")
    core.cancel_order("operator", book.cancelled)

    j._runner.raise_on_launch(RuntimeError(marker or "boom"))
    _seal(book, "launching")
    unknown = j.dispatch(book.launching, book.hashes["launching"])
    assert isinstance(unknown, FactoryError), "setup: the raising launch must end as an unknown outcome"

    j.close()
    assert sum(1 for _ in _orders(j.root)) == 6, "setup: the book must hold six orders"
    return book


def _orders(root):
    with raw_db.raw(root) as conn:
        return conn.execute("SELECT order_id, status FROM orders ORDER BY order_id").fetchall()


def _status(root, order_id):
    return dict(_orders(root))[order_id]


def _tamper_status(root, order_id, status):
    with raw_db.raw(root) as conn:
        sql = raw_db.drop_trigger(conn, "orders_verdict_needs_verification")
        conn.execute("UPDATE orders SET status=?, version=version+1 WHERE order_id=?", (status, order_id))
        conn.execute(sql)


def _append_log(log, **record):
    with open(log, "a", encoding="utf-8") as handle:
        handle.write(json.dumps(record) + "\n")


def _audit(book):
    return sorted(audit_book(book.j.root, book.j.log), key=lambda v: (v[0] or "", v[1]))


def _expect(*violations):
    return sorted(violations, key=lambda v: (v[0] or "", v[1]))


def test_clean_book_has_no_violations(tmp_path):
    book = make_book(tmp_path)

    assert _status(book.j.root, book.launching) == "launching", "setup: one order must end launching"
    assert _audit(book) == [], "FR-007/FR-002: a clean six-order book must audit with no violations"


def test_missing_runner_log_is_the_only_violation(tmp_path):
    book = make_book(tmp_path)
    # Plant a real violation as well: no other check may run when the log is missing.
    _tamper_status(book.j.root, book.run_a, "delivered")
    os.remove(book.j.log)

    assert _audit(book) == [(None, "runner_log")], (
        "FR-007: a missing runner log must yield exactly [(None, 'runner_log')] and run no other check"
    )


def test_status_must_equal_last_event_to_status(tmp_path):
    book = make_book(tmp_path)
    _tamper_status(book.j.root, book.run_a, "delivered")  # last event says running

    expected = _expect((book.run_a, "status_last_event"), (book.run_a, "delivered_without_clean_verification"))
    assert _audit(book) == expected, (
        "FR-007: an order whose status differs from its last event's to-status must be flagged status_last_event"
    )


def test_replay_flags_event_outside_lifecycle_table(tmp_path):
    book = make_book(tmp_path)
    # sealed -> sealed is not a row of the lifecycle table and 'launched' is not an event-only type;
    # the status stays sealed, so status_last_event stays quiet.
    raw_db.plant_event(
        book.j.root, book.refused, type="launched", from_status="sealed", to_status="sealed"
    )

    assert _audit(book) == [(book.refused, "replay")], (
        "FR-007: an event that is not a lifecycle-table row and not an event-only type must be flagged replay"
    )


def test_replay_allows_event_only_types(tmp_path):
    book = make_book(tmp_path)
    root = book.j.root
    raw_db.plant_event(root, book.draft, type="draft_updated", from_status="draft", to_status="draft")
    for kind in ("dispatch_refused", "launch_outcome_unknown", "resolution_inconclusive", "late_handle"):
        raw_db.plant_event(root, book.run_a, type=kind, from_status="running", to_status="running")

    assert _status(root, book.launching) == "launching", "setup: launching is an end state in this book"
    assert _audit(book) == [], (
        "FR-007: created first, the five event-only types (status kept) and launching as an end state "
        "must not be flagged"
    )


def test_launches_flagged(tmp_path):
    book = make_book(tmp_path)
    log = book.j.log
    _append_log(log, order_id=book.run_a, method="launch")  # a second launch for a dispatched order
    _append_log(log, order_id=book.draft, method="launch")  # a launch with no dispatched event
    _append_log(log, order_id=book.refused, method="lookup")  # a lookup is not a launch

    assert _audit(book) == _expect((book.run_a, "launches"), (book.draft, "launches")), (
        "FR-007/SC-002: more than one launch, or a launch for an order without a dispatched event, "
        "must be flagged launches (and a lookup must not)"
    )


def test_dispatched_count_flagged(tmp_path):
    book = make_book(tmp_path)
    # A second dispatched event for the launching order, with the sealed hash so the approval still matches.
    raw_db.plant_event(
        book.j.root,
        book.launching,
        type="dispatched",
        from_status="sealed",
        to_status="launching",
        request_hash=book.hashes["launching"],
        approval_source="operator_signal",
    )

    result = _audit(book)

    assert (book.launching, "dispatched_count") in result, (
        "FR-007: more than one dispatched event for an order must be flagged dispatched_count"
    )
    assert result == _expect(
        (book.launching, "dispatched_count"),
        (book.launching, "repeated_dispatches"),
        (book.launching, "replay"),
    ), (
        "FR-007: the planted repeat is also reported by the store's repeated_dispatches, and, since it starts "
        "from sealed after the order had already reached launching, as a replay break; nothing else"
    )


def test_approval_match_flagged(tmp_path):
    book = make_book(tmp_path)
    raw_db.delete_approval(book.j.root, book.run_a)  # dispatched with no approval
    raw_db.set_approval_hash(book.j.root, book.run_b, "f" * 64)  # approval hash differs from the sealed hash

    assert _audit(book) == _expect(
        (book.run_a, "approval_match"),
        (book.run_a, "unapproved_dispatches"),
        (book.run_b, "approval_match"),
        (book.run_b, "unapproved_dispatches"),
    ), (
        "FR-007/SC-002: a dispatched event with no approval, or an approval hash differing from the "
        "sealed hash, must be flagged approval_match, reported separately from unapproved_dispatches"
    )


def test_response_event_flagged(tmp_path):
    book = make_book(tmp_path)
    with raw_db.raw(book.j.root) as conn:  # a replaced handle whose late_handle event is missing
        conn.execute(
            "UPDATE responses SET launched_at=? WHERE order_id=?",
            ("2026-01-01T12:00:05+00:00", book.run_a),
        )

    assert _audit(book) == [(book.run_a, "response_event")], (
        "FR-007: a response with no launched or late_handle event of the same timestamp "
        "must be flagged response_event"
    )


def test_store_question_checks_flagged(tmp_path, monkeypatch):
    real_count = SqliteStore.count_by_status

    def wrong_count(self):
        counts = dict(real_count(self))
        counts["running"] += 1
        return counts

    count_book = make_book(tmp_path / "count")
    with monkeypatch.context() as patch:
        patch.setattr(SqliteStore, "count_by_status", wrong_count)
        count_result = _audit(count_book)
    assert [check for _, check in count_result] == ["count_by_status"], (
        "FR-007: count_by_status differing from a manual count over list_orders must be flagged "
        "count_by_status and nothing else"
    )

    unapproved_book = make_book(tmp_path / "unapproved")
    raw_db.delete_approval(unapproved_book.j.root, unapproved_book.run_a)
    unapproved = _audit(unapproved_book)
    assert (unapproved_book.run_a, "unapproved_dispatches") in unapproved, (
        "FR-007: a planted unapproved dispatch must be flagged unapproved_dispatches"
    )

    repeated_book = make_book(tmp_path / "repeated")
    raw_db.plant_event(
        repeated_book.j.root,
        repeated_book.launching,
        type="dispatched",
        from_status="sealed",
        to_status="launching",
        request_hash=repeated_book.hashes["launching"],
        approval_source="operator_signal",
    )
    repeated = _audit(repeated_book)
    assert (repeated_book.launching, "repeated_dispatches") in repeated, (
        "FR-007: a planted repeated dispatch must be flagged repeated_dispatches"
    )


def test_export_equal_flagged(tmp_path, monkeypatch):
    real_export = SqliteStore.export_events

    def changed_field(lines):
        lines[0] = lines[0].replace('"actor": "operator"', '"actor": "core"')
        return lines

    def swapped_order(lines):
        return [lines[1], lines[0], *lines[2:]]

    def dropped_line(lines):
        return lines[:-1]

    for name, damage in (("field", changed_field), ("order", swapped_order), ("dropped", dropped_line)):
        book = make_book(tmp_path / name)

        def damaged_export(self, stream, order_id=None, damage=damage):
            buffer = io.StringIO()
            real_export(self, buffer, order_id)
            stream.write("".join(damage(buffer.getvalue().splitlines(keepends=True))))

        with monkeypatch.context() as patch:
            patch.setattr(SqliteStore, "export_events", damaged_export)
            result = _audit(book)
        assert result and {check for _, check in result} == {"export_equal"}, (
            f"FR-007: an export differing from the per-order events ({name}) must be flagged "
            "export_equal and nothing else"
        )


def test_assert_clean_passes_and_raises(tmp_path):
    book = make_book(tmp_path)
    root, log = book.j.root, book.j.log

    assert_clean(root, log)  # a clean book: no exception (FR-002)

    _tamper_status(root, book.run_a, "delivered")
    _append_log(log, order_id=book.draft, method="launch")
    with pytest.raises(Exception) as raised:
        assert_clean(root, log)
    message = str(raised.value)
    for needle in (book.run_a, "status_last_event", book.draft, "launches"):
        assert needle in message, f"FR-002/FR-007: the failure must list every violation; {needle!r} is missing"

    os.remove(log)
    with pytest.raises(Exception) as missing:
        assert_clean(root, log)
    assert "runner_log" in str(missing.value), "FR-007: a missing runner log must fail assert_clean as runner_log"


def test_audit_output_has_no_runner_text(tmp_path):
    book = make_book(tmp_path, marker=MARKER)
    root, log = book.j.root, book.j.log
    _tamper_status(root, book.run_a, "delivered")
    # A log line that carries runner text: the audit may count it but must never echo it.
    _append_log(log, order_id=book.run_b, method="launch", text=MARKER)

    expected = _expect(
        (book.run_a, "status_last_event"),
        (book.run_a, "delivered_without_clean_verification"),
        (book.run_b, "launches"),
    )
    violations = _audit(book)
    assert violations == expected, "FR-007: the planted violations must be reported by order id and check name"
    assert MARKER not in repr(violations), "FR-012: runner text must never appear in the violation list"

    with pytest.raises(Exception) as raised:
        assert_clean(root, log)
    message = str(raised.value)
    assert book.run_a in message and book.run_b in message, "FR-007: the message names the order ids"
    assert "status_last_event" in message and "launches" in message, "FR-007: the message names the checks"
    assert MARKER not in message, "FR-012: runner text must never appear in the assert_clean message"


def _delete_events(root, order_id, *, where="1=1"):
    """Remove an order's events the way an outsider could: drop the trigger, delete, put it back."""
    with raw_db.raw(root) as conn:
        sql = raw_db.drop_trigger(conn, "events_no_delete")
        conn.execute(f"DELETE FROM events WHERE order_id=? AND {where}", (order_id,))
        conn.execute(sql)


def test_replay_flags_history_not_started_by_created(tmp_path):
    book = make_book(tmp_path)
    root = book.j.root
    _delete_events(root, book.refused)
    # Status stays sealed, so only the replay rule can object: the first event is not 'created'
    # and is not a lifecycle-table row either.
    raw_db.plant_event(root, book.refused, type="launched", from_status="sealed", to_status="sealed")

    assert _audit(book) == [(book.refused, "replay")], (
        "FR-007: the created event starts the history; a first event that is not 'created' must be flagged replay"
    )


def test_replay_flags_first_event_that_is_a_table_row_but_not_created(tmp_path):
    book = make_book(tmp_path)
    root = book.j.root
    _delete_events(root, book.refused, where="type='created'")  # history now opens with sealed (draft -> sealed)

    assert (book.refused, "replay") in _audit(book), (
        "FR-007: the created event starts the history; a history opening with a lifecycle-table row "
        "such as sealed must still be flagged replay"
    )


def test_replay_reports_an_order_and_check_once(tmp_path):
    book = make_book(tmp_path)
    for _ in range(2):  # two bad events on one order
        raw_db.plant_event(
            book.j.root, book.refused, type="launched", from_status="sealed", to_status="sealed"
        )

    assert _audit(book) == [(book.refused, "replay")], (
        "FR-007: each violation is reported with its order id and check name; an order with two bad "
        "events is one (order id, 'replay') violation, not two"
    )


def test_response_matching_a_late_handle_event_is_clean(tmp_path):
    book = make_book(tmp_path)
    stamp = "2026-01-01T12:00:09+00:00"
    with raw_db.raw(book.j.root) as conn:  # a replacement handle, recorded by a late_handle event only
        conn.execute("UPDATE responses SET launched_at=? WHERE order_id=?", (stamp, book.run_a))
    raw_db.plant_event(
        book.j.root, book.run_a, type="late_handle", from_status="running", to_status="running", at=stamp
    )

    assert _audit(book) == [], (
        "FR-007: a response whose timestamp matches a late_handle event (no launched event of that "
        "timestamp) has its event and must not be flagged response_event"
    )


def test_order_with_no_events_is_flagged_status_last_event(tmp_path):
    book = make_book(tmp_path)
    _delete_events(book.j.root, book.refused)  # a sealed order with no last event at all

    assert (book.refused, "status_last_event") in _audit(book), (
        "FR-007: an order's status must equal the to-status of its last event; an order with no "
        "events has none, so it must be flagged status_last_event"
    )


def _plant_bad(root, order_id, count):
    for _ in range(count):
        raw_db.plant_event(root, order_id, type="launched", from_status="sealed", to_status="sealed")


def test_replay_flags_illegal_event_right_after_created(tmp_path):
    book = make_book(tmp_path)
    root = book.j.root
    _delete_events(root, book.refused, where="seq > 1")  # only the created event is left
    _plant_bad(root, book.refused, 1)  # the second event is illegal; the status stays sealed

    assert _audit(book) == [(book.refused, "replay")], (
        "FR-007: every event after created must be a lifecycle-table row or an event-only type; "
        "an illegal second event must be flagged replay"
    )


def test_replay_reports_once_when_first_event_and_later_events_are_bad(tmp_path):
    book = make_book(tmp_path)
    root = book.j.root
    _delete_events(root, book.refused)
    _plant_bad(root, book.refused, 3)  # first event is not created, and two later events are illegal too

    assert _audit(book) == [(book.refused, "replay")], (
        "FR-007: an order with a non-created first event and further bad events is one "
        "(order id, 'replay') violation, not several"
    )


def test_replay_flags_event_only_row_that_changes_status(tmp_path):
    book = make_book(tmp_path)
    # run_a stays running by its last event, so status_last_event is quiet; the row itself moves status.
    raw_db.plant_event(
        book.j.root, book.run_a, type="resolution_inconclusive", from_status="sealed", to_status="running"
    )

    assert _audit(book) == [(book.run_a, "replay")], (
        "FR-007: an event-only row must keep the status, so one with different from and to statuses is flagged replay"
    )


def test_replay_flags_draft_updated_outside_draft(tmp_path):
    book = make_book(tmp_path)
    raw_db.plant_event(
        book.j.root, book.run_a, type="draft_updated", from_status="running", to_status="running"
    )

    assert _audit(book) == [(book.run_a, "replay")], (
        "FR-007: draft_updated keeps the status and belongs to draft, so one on a running order is flagged replay"
    )


def test_dispatched_order_without_request_row_is_a_violation_not_a_crash(tmp_path):
    book = make_book(tmp_path)
    with raw_db.raw(book.j.root) as conn:
        sql = raw_db.drop_trigger(conn, "requests_no_delete")
        conn.execute("DELETE FROM requests WHERE order_id=?", (book.run_a,))
        conn.execute(sql)

    assert (book.run_a, "approval_match") in _audit(book), (
        "FR-007: a dispatched order whose sealed request row is missing must be flagged approval_match"
    )


def test_replay_flags_a_missing_middle_event(tmp_path):
    book = make_book(tmp_path)
    with raw_db.raw(book.j.root) as conn:
        sql = raw_db.drop_trigger(conn, "events_no_delete")
        conn.execute("DELETE FROM events WHERE order_id=? AND type='sealed'", (book.run_a,))
        conn.execute(sql)

    assert _audit(book) == [(book.run_a, "replay")], (
        "FR-007: each event must start from the status the previous one reached, so a history with its "
        "sealed event removed (created, then dispatched) must be flagged replay"
    )


# 005 data-model: these record what happened to a run; none of them is a lifecycle transition.
RUN_EVENT_TYPES = ("run_finished", "released", "stop_unconfirmed", "teardown_incomplete")


def test_run_events_do_not_move_status(tmp_path):
    book = make_book(tmp_path / "kept")
    root = book.j.root
    for kind in ("run_finished", "teardown_incomplete", "released"):
        raw_db.plant_event(root, book.run_a, type=kind, from_status="running", to_status="running")
    for kind in ("stop_unconfirmed", "teardown_incomplete", "released"):
        raw_db.plant_event(root, book.cancelled, type=kind, from_status="cancelled", to_status="cancelled")

    assert _audit(book) == [], (
        "FR-015: run_finished, released, stop_unconfirmed and teardown_incomplete leave the status "
        "unchanged (the transition table is unchanged), so the audit must accept them"
    )

    results, expected = {}, {}
    for kind in RUN_EVENT_TYPES:
        moved = make_book(tmp_path / kind)
        # running -> failed is a legal lifecycle row and the stored status agrees with it, so the
        # only thing wrong with this history is that this event type moved the status.
        raw_db.plant_event(moved.j.root, moved.run_a, type=kind, from_status="running", to_status="failed")
        _tamper_status(moved.j.root, moved.run_a, "failed")
        results[kind] = _audit(moved)
        expected[kind] = [(moved.run_a, "replay")]

    assert results == expected, (
        "FR-015: each of run_finished, released, stop_unconfirmed and teardown_incomplete that changes "
        "the status must be flagged replay, even along a legal lifecycle row"
    )


def test_audit_flags_delivered_without_verification(tmp_path):
    book = make_book(tmp_path)
    root = book.j.root
    # run_a: delivered with a history that agrees, so only the missing verification is wrong.
    raw_db.plant_event(root, book.run_a, type="verified", from_status="running", to_status="delivered")
    _tamper_status(root, book.run_a, "delivered")
    # run_b: a verification recorded against a hash other than the sealed request's.
    with raw_db.raw(root) as conn:
        conn.execute(
            "INSERT INTO verifications (order_id, request_hash, outcome, started_at, finished_at)"
            " VALUES (?, ?, 'partial', ?, ?)",
            (book.run_b, "f" * 64, "2026-01-01T12:00:00+00:00", "2026-01-01T12:00:01+00:00"),
        )

    assert _audit(book) == _expect(
        (book.run_a, "delivered_without_clean_verification"),
        (book.run_b, "verification_hash_mismatches"),
    ), (
        "SC-009: the audit must report a delivered order with no verification as "
        "delivered_without_clean_verification, and a verification carrying a hash other than the "
        "sealed request's as verification_hash_mismatches, and nothing else"
    )
    assert {"delivered_without_clean_verification", "verification_hash_mismatches"} <= set(CHECKS), (
        "SC-009: both new audit questions must be listed in CHECKS"
    )
