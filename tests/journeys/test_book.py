"""The book journey: six orders across three repos, the store reopened before every operation.

Spec FR-001, FR-002 (the book and its audit), FR-009 (reopening appends nothing), FR-011 (real clock
and ids; same sequences twice), FR-012 (a runner's error text is never stored). Expected values
come from the spec text; the fixture is built only through the public core and the Journey harness.
"""

import json
import re
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from software_factory.errors import FactoryError
from tests.support import raw_db
from tests.support.audit import assert_clean, audit_book
from tests.support.journey import Journey

FIXED_STAMP = datetime(2026, 1, 1, 12, 0, 0, tzinfo=UTC)
LAUNCH_MARKER = "LAUNCH-RUNNER-SECRET-7d21"
LOOKUP_MARKER = "LOOKUP-RUNNER-SECRET-3b94"

FIELDS = {
    "intent": "Add a health endpoint",
    "brief": "Implement GET /health returning 200.",
    "repo": "repo-a",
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

# Per order: repo, final status (FR-001), and the event types the book leaves behind.
EXPECTED_STATUSES = ["draft", "cancelled", "cancelled", "running", "running", "failed"]
EXPECTED_EVENT_TYPES = [
    ["created", "draft_updated"],
    ["created", "sealed", "cancelled"],
    ["created", "sealed", "dispatched", "launched", "cancelled", "usage_missing", "released"],
    ["created", "sealed", "dispatch_refused", "dispatched", "launched"],
    ["created", "sealed", "dispatched", "launch_outcome_unknown", "launched"],
    ["created", "sealed", "dispatched", "launch_outcome_unknown", "failed"],
]
EXPECTED_REPO_COUNTS = {"repo-a": 3, "repo-b": 2, "repo-c": 1}
EXPECTED_STATUS_COUNTS = {"draft": 1, "cancelled": 2, "running": 2, "failed": 1}


def _fields(repo):
    return {**FIELDS, "repo": repo}


def _reopen(j, book):
    """Close and reopen the store; the total event count must not move across the reopen (FR-009)."""
    before = j.events_total()
    core = j.core()
    after = j.events_total()
    assert after == before, f"FR-009: reopening the store changed the event count from {before} to {after}"
    book.reopens += 1
    return core


def _seal(j, book, fields):
    """Create then seal one order, reopening the store before each of the two operations (FR-001)."""
    core = _reopen(j, book)
    order_id = core.create_order("operator", fields)
    core = _reopen(j, book)
    return order_id, core.seal_order("operator", order_id)


def run_book(j, *, lookup_marker=False):
    """Run the six-order book on ``j``; return what the journey needs to assert on."""
    runner = j._runner
    book = SimpleNamespace(ids=[], refusal=None, unknown=[], resolved=[], reopens=0)
    book.reopen = lambda: _reopen(j, book)

    core = _reopen(j, book)
    o1 = core.create_order("operator", _fields("repo-a"))  # O1: updated, then stays a draft
    book.ids.append(o1)
    core = _reopen(j, book)
    core.update_draft("operator", o1, {"conventions": "tabs"})
    book.o1_conventions = _reopen(j, book)._store.read_order(o1)["draft"]["conventions"]

    _reopen(j, book)
    o2, _ = _seal(j, book, _fields("repo-a"))  # O2: sealed, then cancelled
    book.ids.append(o2)
    core = _reopen(j, book)
    core.cancel_order("operator", o2)

    _reopen(j, book)
    o3, hash3 = _seal(j, book, _fields("repo-a"))  # O3: running, then cancelled
    book.ids.append(o3)
    _reopen(j, book)
    assert j.dispatch(o3, hash3) == "running", "FR-001: O3 must reach running"
    core = _reopen(j, book)
    core.cancel_order("operator", o3)

    _reopen(j, book)
    o4, hash4 = _seal(j, book, _fields("repo-b"))  # O4: refused without approval, then dispatched
    book.ids.append(o4)
    _reopen(j, book)
    book.refusal = j.dispatch(o4, None)
    _reopen(j, book)
    assert j.dispatch(o4, hash4) == "running", "FR-001: O4 must reach running once approved"

    _reopen(j, book)
    o5, hash5 = _seal(j, book, _fields("repo-b"))  # O5 and O6: the launch raises an error carrying the marker
    book.ids.append(o5)
    _reopen(j, book)
    o6, hash6 = _seal(j, book, _fields("repo-c"))
    book.ids.append(o6)
    runner.raise_on_launch(RuntimeError(LAUNCH_MARKER))
    for order_id, request_hash in ((o5, hash5), (o6, hash6)):
        _reopen(j, book)
        book.unknown.append(j.dispatch(order_id, request_hash))
    runner.raise_on_launch(None)

    if lookup_marker:  # the first lookup for O5 fails with an error carrying the marker
        runner.raise_on_lookup(RuntimeError(LOOKUP_MARKER))
        core = _reopen(j, book)
        book.resolved.append(core.resolve("core", o5))
        runner.raise_on_lookup(None)
    runner.lookup_returns("handle-o5")  # O5: the runner finds the launch
    core = _reopen(j, book)
    book.resolved.append(core.resolve("core", o5))
    runner.lookup_returns(None)  # O6: the runner finds nothing
    core = _reopen(j, book)
    book.resolved.append(core.resolve("core", o6))

    return book


def _event_types(book, order_id):
    return [event["type"] for event in book.reopen().get_events("operator", order_id)]


def _statuses(book):
    return [book.reopen().get_order("operator", order_id)["status"] for order_id in book.ids]


def test_six_order_book(tmp_path):
    j = Journey(tmp_path)
    book = run_book(j)

    assert _statuses(book) == EXPECTED_STATUSES, "FR-001: the six orders end draft, cancelled, cancelled, running, running, failed"
    assert isinstance(book.refusal, FactoryError) and book.refusal.code == "APPROVAL_REQUIRED", (
        f"FR-001: O4's dispatch without an approval must be refused APPROVAL_REQUIRED, got {book.refusal!r}"
    )
    refused = [e for e in book.reopen().get_events("operator", book.ids[3]) if e["type"] == "dispatch_refused"]
    assert len(refused) == 1, f"FR-001: O4 must carry exactly one dispatch_refused event, found {len(refused)}"
    assert refused[0]["reason"] == "APPROVAL_REQUIRED", "FR-001: the dispatch_refused event must carry APPROVAL_REQUIRED"
    for index in (4, 5):
        refusal = book.unknown[index - 4]
        assert isinstance(refusal, FactoryError) and refusal.code == "LAUNCH_OUTCOME_UNKNOWN", (
            f"FR-001: O{index + 1}'s raising launch must be refused LAUNCH_OUTCOME_UNKNOWN, got {refusal!r}"
        )
    assert book.resolved == ["running", "failed"], f"FR-001: resolve must find a handle (running) then nothing (failed), got {book.resolved}"
    failed_events = [e for e in book.reopen().get_events("operator", book.ids[5]) if e["type"] == "failed"]
    assert [e["reason"] for e in failed_events] == ["LAUNCH_NOT_FOUND"], (
        "FR-001: O6 must fail with LAUNCH_NOT_FOUND"
    )
    for index, order_id in enumerate(book.ids):
        assert _event_types(book, order_id) == EXPECTED_EVENT_TYPES[index], (
            f"FR-001: O{index + 1} event types are {_event_types(book, order_id)}, expected {EXPECTED_EVENT_TYPES[index]} "
            "(O3's released: 005 FR-012, FR-013)"
        )

    for repo, count in EXPECTED_REPO_COUNTS.items():
        listed = book.reopen().list_orders("operator", repo=repo)
        assert len(listed) == count, f"FR-001: repo {repo} lists {len(listed)} orders, expected {count}"
        assert {row["repo"] for row in listed} == {repo}, f"FR-001: listing repo {repo} returned another repo's order"
    for status, count in EXPECTED_STATUS_COUNTS.items():
        listed = book.reopen().list_orders("operator", status=status)
        assert len(listed) == count, f"FR-001: status {status} lists {len(listed)} orders, expected {count}"
        assert {row["status"] for row in listed} == {status}, f"FR-001: listing status {status} returned another status"
    assert len(book.reopen().list_orders("operator")) == 6, "FR-001: an unfiltered listing holds all six orders"

    assert book.o1_conventions == "tabs", (
        f"FR-001: O1's draft update must survive a store reopen, got {book.o1_conventions!r}"
    )
    assert j.launches(book.ids[0]) == 0, "FR-001: the draft O1 was never launched"
    assert j.launches(book.ids[3]) == 1, "FR-001: O4 launched exactly once"
    j.close()
    assert_clean(j.root, j.log)  # FR-002


def test_runner_marker_never_stored(tmp_path):
    j = Journey(tmp_path)
    book = run_book(j, lookup_marker=True)
    assert book.resolved == ["launching", "running", "failed"], (
        f"FR-012: an erroring lookup leaves launching, a later one finishes it; got {book.resolved}"
    )
    for marker in (LAUNCH_MARKER, LOOKUP_MARKER):
        j.assert_no_marker(marker)  # FR-012: every events column, extra included, and the raw text
        for order_id in book.ids:
            dumped = json.dumps(book.reopen().get_events("operator", order_id), default=str)
            assert marker not in dumped, f"FR-012: marker {marker} found in the events of {order_id}"
            summary = json.dumps(book.reopen().get_order("operator", order_id), default=str)
            assert marker not in summary, f"FR-012: marker {marker} found in the summary of {order_id}"
        assert marker not in raw_db.database_text(j.root), "FR-012: marker found in the stored database text"
        assert marker not in repr(audit_book(j.root, j.log)), "FR-012: marker found in the audit output"
        for refusal in book.unknown:
            assert marker not in str(refusal), "FR-012: marker found in the refusal text"
            assert refusal.__cause__ is None and refusal.__context__ is None, (
                "FR-012: the runner's exception must not be chained to the refusal"
            )
    j.close()
    assert_clean(j.root, j.log)


def test_refusals_inside_the_book(tmp_path):
    j = Journey(tmp_path)
    core = j.core()
    draft = core.create_order("operator", _fields("repo-a"))
    sealed, _ = j.seal(_fields("repo-a"))

    core = j.core()
    with pytest.raises(FactoryError) as bad_filter:
        core.list_orders("operator", status="not-a-status")
    assert bad_filter.value.code == "INVALID_FILTER", (
        f"FR-001: an unknown status filter must be INVALID_FILTER, got {bad_filter.value.code}"
    )
    assert core.list_orders("operator", repo="repo-empty") == [], "FR-001: a repo with no orders lists empty"
    assert len(core.list_orders("operator")) == 2, "FR-001: the failed filter and the empty listing changed nothing"

    def tables_without_events():
        return {name: rows for name, rows in raw_db.snapshot(j.root).items() if name != "events"}

    for order_id, expected_code, request_hash in ((draft, "NOT_SEALED", None), (sealed, "APPROVAL_REQUIRED", None)):
        core = j.core()
        before_tables = tables_without_events()
        before_request = raw_db.request_body(j.root, order_id)
        before_events = core.get_events("operator", order_id)
        refusal = j.dispatch(order_id, request_hash)
        assert isinstance(refusal, FactoryError) and refusal.code == expected_code, (
            f"FR-001: the refused dispatch must carry {expected_code}, got {refusal!r}"
        )
        core = j.core()
        assert tables_without_events() == before_tables, (
            f"FR-001: a refused dispatch ({expected_code}) must leave the order and its rows byte-identical"
        )
        assert raw_db.request_body(j.root, order_id) == before_request, (
            f"FR-001: a refused dispatch ({expected_code}) must leave the request byte-identical"
        )
        after_events = core.get_events("operator", order_id)
        assert after_events[: len(before_events)] == before_events, "FR-001: a refusal must not rewrite earlier events"
        assert [e["type"] for e in after_events[len(before_events) :]] == ["dispatch_refused"], (
            "FR-001: a refusal appends exactly one dispatch_refused event"
        )
    assert j.launches(draft) == 0 and j.launches(sealed) == 0, "FR-001: a refused dispatch never launches"
    j.close()
    assert_clean(j.root, j.log)


def test_reopen_never_appends_an_event(tmp_path):
    j = Journey(tmp_path)
    book = run_book(j)  # every reopen inside the book asserts before == after
    assert book.reopens >= 16, f"FR-009: the book must reopen the store before every operation, saw {book.reopens}"
    total = j.events_total()
    for _ in range(3):
        j.core()
        assert j.events_total() == total, "FR-009: a further reopen of the finished book appended an event"
    assert total == sum(len(types) for types in EXPECTED_EVENT_TYPES), (
        f"FR-009: the book holds {total} events, exactly those the operations wrote "
        "(O3's released: 005 FR-012, FR-013)"
    )
    j.close()
    assert_clean(j.root, j.log)


def test_book_with_real_clock_and_ids(tmp_path):
    j = Journey(tmp_path, real=True)
    book = run_book(j)
    assert _statuses(book) == EXPECTED_STATUSES, "FR-011: the book passes with the real clock and ids"
    assert len(set(book.ids)) == 6, "FR-011: the real id source gives six different ids"
    assert all(re.fullmatch(r"ord_[0-9a-f]{16}", i) for i in book.ids), f"FR-011: ord_ + 16 hex expected, got {book.ids}"
    assert not any(i.endswith("0000000000000001") for i in book.ids), "FR-011: the real id source is not the counting one"
    now = datetime.now(UTC)
    stamps = [
        datetime.fromisoformat(event["at"])
        for order_id in book.ids
        for event in book.reopen().get_events("operator", order_id)
    ]
    assert stamps, "FR-011: the real-clock book must have events to inspect"
    assert not any(stamp == FIXED_STAMP for stamp in stamps), (
        "FR-011: an event carries the fixed-clock instant, so the real clock was not in use"
    )
    assert all(abs((now - stamp).total_seconds()) < 300 for stamp in stamps), (
        f"FR-011: event timestamps must be within 300 s of now ({now.isoformat()}), got {min(stamps).isoformat()}.."
    )
    j.close()
    assert_clean(j.root, j.log)


def test_two_runs_give_same_sequences(tmp_path):
    outcomes = []
    for name in ("first", "second"):
        j = Journey(tmp_path / name)
        assert j.events_total() == 0, f"SC-005: the {name} run must start on an empty store"
        book = run_book(j)
        outcomes.append(
            (_statuses(book), [_event_types(book, order_id) for order_id in book.ids])
        )
        j.close()
        assert_clean(j.root, j.log)
    assert outcomes[0] == outcomes[1], f"FR-011, SC-005: two runs on two empty stores differ: {outcomes}"
    assert outcomes[0][0] == EXPECTED_STATUSES, "FR-011: both runs end in the book's statuses"
