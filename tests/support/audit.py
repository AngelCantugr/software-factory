"""The book audit: every check FR-007 names, run over a store and its runner log.

Used only by tests (contracts/harness-api.md). A violation is ``(order_id | None, check)`` and
carries nothing else, so neither the list nor the ``assert_clean`` message can echo runner text
(FR-012). The store's own questions go through ``SqliteStore``; the rest through a plain
connection (research R5).
"""

import io
import json
import sqlite3
from collections import Counter

from software_factory.lifecycle import TRANSITIONS
from software_factory.sqlite_store import SqliteStore

Violation = tuple  # (order_id | None, check)

CHECKS = (
    "status_last_event",
    "replay",
    "launches",
    "dispatched_count",
    "approval_match",
    "response_event",
    "count_by_status",
    "unapproved_dispatches",
    "repeated_dispatches",
    "delivered_without_clean_verification",
    "verification_hash_mismatches",
    "export_equal",
    "runner_log",
)

# Events that keep the status rather than move it; every other event must be a lifecycle row.
_EVENT_ONLY = frozenset(
    {
        "draft_updated",
        "dispatch_refused",
        "launch_outcome_unknown",
        "resolution_inconclusive",
        "late_handle",
        "run_finished",
        "released",
        "stop_unconfirmed",
        "teardown_incomplete",
        "usage_missing",
        "transcript_saved",
    }
)


def _events_by_order(conn):
    events = {
        order_id: [] for (order_id,) in conn.execute("SELECT order_id FROM orders")
    }
    for row in conn.execute(
        "SELECT order_id, type, from_status, to_status, at, request_hash FROM events ORDER BY order_id, seq"
    ):
        events[row[0]].append(row[1:])
    return events


def _status_last_event(conn, events):
    for order_id, status in conn.execute("SELECT order_id, status FROM orders"):
        last = events[order_id][-1][2] if events[order_id] else None
        if status != last:
            yield order_id, "status_last_event"


def _replay(events):
    for order_id, history in events.items():
        if history and history[0][0] != "created":
            yield order_id, "replay"
            continue
        reached = history[0][2] if history else None
        for kind, source, target, _, _ in history[1:]:
            if kind in _EVENT_ONLY:
                bad = source != target or (kind == "draft_updated" and source != "draft")
            else:
                bad = target not in TRANSITIONS.get(source, ())
            if bad or source != reached:
                yield order_id, "replay"
                break
            reached = target


def _launches(log, events):
    launched = Counter()
    with open(log, encoding="utf-8") as handle:
        for line in handle:
            record = json.loads(line)
            if record["method"] == "launch":
                launched[record["order_id"]] += 1
    for order_id, count in launched.items():
        dispatched = sum(
            1 for event in events.get(order_id, ()) if event[0] == "dispatched"
        )
        if count > 1 or dispatched == 0:
            yield order_id, "launches"


def _dispatched(events):
    return {
        order_id: [e for e in history if e[0] == "dispatched"]
        for order_id, history in events.items()
    }


def _dispatched_count(events):
    for order_id, dispatched in _dispatched(events).items():
        if len(dispatched) > 1:
            yield order_id, "dispatched_count"


def _approval_match(conn, events):
    approvals = dict(conn.execute("SELECT order_id, request_hash FROM approvals"))
    for order_id, dispatched in _dispatched(events).items():
        if not dispatched:
            continue
        row = conn.execute(
            "SELECT body FROM requests WHERE order_id=?", (order_id,)
        ).fetchone()
        if row is None or approvals.get(order_id) != json.loads(row[0]).get("request_hash"):
            yield order_id, "approval_match"


def _response_event(conn, events):
    for order_id, launched_at in conn.execute(
        "SELECT order_id, launched_at FROM responses"
    ):
        stamps = {e[3] for e in events[order_id] if e[0] in ("launched", "late_handle")}
        if launched_at not in stamps:
            yield order_id, "response_event"


def _store_checks(store):
    manual = Counter(
        store.read_order(order_id)["status"] for order_id in store.list_order_ids()
    )
    counts = {
        status: total for status, total in store.count_by_status().items() if total
    }
    if counts != dict(manual):
        yield None, "count_by_status"
    for order_id in store.unapproved_dispatches():
        yield order_id, "unapproved_dispatches"
    for order_id in store.repeated_dispatches():
        yield order_id, "repeated_dispatches"
    for order_id in store.delivered_without_clean_verification():
        yield order_id, "delivered_without_clean_verification"
    for order_id in store.verification_hash_mismatches():
        yield order_id, "verification_hash_mismatches"


def _export_equal(store):
    exported = io.StringIO()
    store.export_events(exported)
    expected = [
        event
        for order_id in store.list_order_ids()
        for event in store.read_events(order_id)
    ]
    if [json.loads(line) for line in exported.getvalue().splitlines()] != expected:
        yield None, "export_equal"


def audit_book(root, log):
    """Every violation in the book at ``root`` against the runner log ``log``."""
    if not log.exists():
        return [(None, "runner_log")]
    conn = sqlite3.connect(str(root / "factory.db"))
    try:
        events = _events_by_order(conn)
        found = [
            *_status_last_event(conn, events),
            *_replay(events),
            *_launches(log, events),
            *_dispatched_count(events),
            *_approval_match(conn, events),
            *_response_event(conn, events),
        ]
    finally:
        conn.close()
    with SqliteStore(root) as store:
        found += [*_store_checks(store), *_export_equal(store)]
    return found


def assert_clean(root, log):
    """Raise, listing every violation by order id and check name; return quietly on a clean book."""
    violations = audit_book(root, log)
    if violations:
        listing = "\n".join(
            f"  {order_id or '-'}: {check}" for order_id, check in violations
        )
        raise AssertionError(
            f"FR-007: the book audit found {len(violations)} violation(s):\n{listing}"
        )
