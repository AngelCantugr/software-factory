"""Crash-and-recover journeys (spec FR-003, FR-009, FR-012): a spawned victim is killed at a named
point, then a survivor reopens the same file and carries on as the operator would.

Expected values come from the FR-003 table. A kill after the runner call is the dispatch's second
commit (``commit:before`` number 2), the point where the launch is logged and the handle is not yet
stored. Each journey ends with the book audit.
"""

import json
import os
import stat
from datetime import datetime, timedelta

from software_factory.core import OrderCore
from tests.fakes.runner import FakeRunner
from tests.journeys.test_file_inspection import FIELDS
from tests.support import raw_db
from tests.support.audit import assert_clean, audit_book
from tests.support.journey import Journey
from tests.support.procs_kill import kill_and_join

GRACE_SECONDS = 60
LOOKUP_MARKER = "LOOKUP-KILL-SECRET-5e8a"
# Dispatch kill points that leave `launching`: (point, nth, launches so far).
LAUNCHING_KILLS = (("commit:after", 1, 0), ("commit:before", 2, 1))


def _setup(tmp_path, name, *, sealed, runner_options=None):
    """A closed journey with one draft or sealed order, ready for a victim."""
    j = Journey(tmp_path / name, runner_options=runner_options)
    if sealed:
        order_id, request_hash = j.seal(FIELDS)
    else:
        order_id, request_hash = j.core().create_order("operator", FIELDS), None
    j.close()
    return j, order_id, request_hash


def _kill(j, operation, point, nth, order_id, request_hash=None):
    kill_and_join(
        j.root,
        j.log,
        operation,
        point,
        nth,
        {"order_id": order_id, "request_hash": request_hash},
    )


def _types(core, order_id):
    return [event["type"] for event in core.get_events("operator", order_id)]


def _status(core, order_id):
    return core.get_order("operator", order_id)["status"]


def _hash_of(j, order_id):
    return json.loads(raw_db.request_body(j.root, order_id))["request_hash"]


def _lookups(j, order_id):
    return FakeRunner(j.log).lookup_count(order_id)


def _clock_past_marker(j, order_id, seconds):
    """A survivor clock fixed ``seconds`` past the victim's in-flight marker."""
    marker = j.core()._store.read_order(order_id)["launch_attempt"]
    assert marker is not None, (
        "FR-003: the killed dispatch must have left its in-flight marker"
    )
    at = datetime.fromisoformat(marker["started_at"]) + timedelta(seconds=seconds)
    return lambda: at


def _launching_victim(tmp_path, name, point, nth, *, runner_options=None):
    j, order_id, request_hash = _setup(
        tmp_path, name, sealed=True, runner_options=runner_options
    )
    _kill(j, "dispatch", point, nth, order_id, request_hash)
    return j, order_id


def test_dispatch_killed_before_commit(tmp_path):
    j, order_id, request_hash = _setup(tmp_path, "t", sealed=True)
    _kill(j, "dispatch", "commit:before", 1, order_id, request_hash)

    core = j.core()
    assert _status(core, order_id) == "sealed", (
        "FR-003: dispatch killed before the commit leaves the order sealed"
    )
    assert raw_db.order_rows(j.root, order_id)["approvals"] == [], (
        "FR-003: no approval was recorded"
    )
    assert j.launches(order_id) == 0, "FR-003: no launch happened before the commit"

    assert j.dispatch(order_id, request_hash) == "running", (
        "FR-003: the survivor's dispatch succeeds"
    )
    assert j.launches(order_id) == 1, "FR-003/SC-002: exactly one launch in total"
    assert _types(j.core(), order_id) == [
        "created",
        "sealed",
        "dispatched",
        "launched",
    ], "FR-003: the crash leaves the book in the table's end state"
    j.close()
    assert_clean(j.root, j.log)


def test_dispatch_killed_after_commit(tmp_path):
    j, order_id = _launching_victim(tmp_path, "t", "commit:after", 1)

    core = j.core()
    assert _status(core, order_id) == "launching", (
        "FR-003: committed before the runner call, so launching"
    )
    assert _types(core, order_id) == ["created", "sealed", "dispatched"], (
        "FR-003: one dispatched event"
    )
    assert j.launches(order_id) == 0, "FR-003/SC-002: the runner was never called"
    j.close()
    assert_clean(j.root, j.log)


def test_dispatch_killed_after_runner_call(tmp_path):
    j, order_id = _launching_victim(tmp_path, "t", "commit:before", 2)

    core = j.core()
    assert _status(core, order_id) == "launching", (
        "FR-003: the handle was never stored, so launching"
    )
    assert _types(core, order_id) == ["created", "sealed", "dispatched"], (
        "FR-003: one dispatched event"
    )
    assert j.launches(order_id) == 1, "FR-003/SC-002: the runner was called once"
    j.close()
    assert_clean(j.root, j.log)


def test_seal_killed_before_commit(tmp_path):
    j, order_id, _ = _setup(tmp_path, "t", sealed=False)
    _kill(j, "seal", "commit:before", 1, order_id)

    core = j.core()
    assert _status(core, order_id) == "draft", (
        "FR-003: seal killed before the commit leaves a draft"
    )
    assert _types(core, order_id) == ["created"], "FR-003: no sealed event"
    assert j.launches(order_id) == 0, (
        "FR-003: the crash leaves the book in the table's end state"
    )

    request_hash = core.seal_order("operator", order_id)
    assert j.dispatch(order_id, request_hash) == "running", (
        "FR-003: the survivor seals, then dispatches"
    )
    assert j.launches(order_id) == 1, (
        "FR-003: the crash leaves the book in the table's end state"
    )
    j.close()
    assert_clean(j.root, j.log)


def test_seal_killed_after_commit(tmp_path):
    j, order_id, _ = _setup(tmp_path, "t", sealed=False)
    _kill(j, "seal", "commit:after", 1, order_id)

    core = j.core()
    assert _status(core, order_id) == "sealed", (
        "FR-003: seal killed after the commit is sealed"
    )
    assert _types(core, order_id) == ["created", "sealed"], (
        "FR-003: exactly one sealed event"
    )
    assert j.launches(order_id) == 0, (
        "FR-003: the crash leaves the book in the table's end state"
    )

    assert j.dispatch(order_id, _hash_of(j, order_id)) == "running", (
        "FR-003: the survivor dispatches"
    )
    assert j.launches(order_id) == 1, (
        "FR-003: the crash leaves the book in the table's end state"
    )
    j.close()
    assert_clean(j.root, j.log)


def test_cancel_killed_before_commit(tmp_path):
    j, order_id, _ = _setup(tmp_path, "t", sealed=True)
    _kill(j, "cancel", "commit:before", 1, order_id)

    core = j.core()
    assert _status(core, order_id) == "sealed", (
        "FR-003: cancel killed before the commit is still sealed"
    )
    assert j.launches(order_id) == 0, (
        "FR-003: the crash leaves the book in the table's end state"
    )
    assert core.cancel_order("operator", order_id) == "cancelled", (
        "FR-003: the survivor cancels"
    )
    assert _types(core, order_id) == ["created", "sealed", "cancelled"], (
        "FR-003: the crash leaves the book in the table's end state"
    )
    j.close()
    assert_clean(j.root, j.log)


def test_cancel_killed_after_commit(tmp_path):
    j, order_id, request_hash = _setup(tmp_path, "t", sealed=True)
    _kill(j, "cancel", "commit:after", 1, order_id)

    core = j.core()
    assert _status(core, order_id) == "cancelled", (
        "FR-003: cancel killed after the commit is cancelled"
    )
    assert _types(core, order_id) == ["created", "sealed", "cancelled"], (
        "FR-003: one cancelled event"
    )

    refusal = j.dispatch(order_id, request_hash)
    assert getattr(refusal, "code", None) == "ORDER_CANCELLED", (
        f"FR-003: the survivor's dispatch must get ORDER_CANCELLED, got {refusal!r}"
    )
    assert j.launches(order_id) == 0, "FR-003: a cancelled order is never launched"
    j.close()
    assert_clean(j.root, j.log)


def test_resolve_found_after_kill(tmp_path):
    for point, nth, launches in LAUNCHING_KILLS:
        j, order_id = _launching_victim(
            tmp_path,
            f"{point}-{nth}",
            point,
            nth,
            runner_options={"lookup_returns": "handle-found"},
        )
        core = j.core(_clock_past_marker(j, order_id, GRACE_SECONDS + 1))
        assert core.resolve("core", order_id) == "running", (
            f"FR-003: lookup found a handle ({point} #{nth})"
        )
        assert _status(core, order_id) == "running", (
            "FR-003: the crash leaves the book in the table's end state"
        )
        assert j.launches(order_id) == launches, "FR-003/SC-002: resolve never launches"
        assert _types(core, order_id) == [
            "created",
            "sealed",
            "dispatched",
            "launched",
        ], "FR-003: the crash leaves the book in the table's end state"
        j.close()
        assert_clean(j.root, j.log)


def test_resolve_not_found_after_kill(tmp_path):
    for point, nth, launches in LAUNCHING_KILLS:
        j, order_id = _launching_victim(tmp_path, f"{point}-{nth}", point, nth)
        core = j.core(_clock_past_marker(j, order_id, GRACE_SECONDS + 1))
        assert core.resolve("core", order_id) == "failed", (
            f"FR-003: lookup found nothing ({point} #{nth})"
        )
        order = core.get_order("operator", order_id)
        assert (order["status"], order["reason"]) == ("failed", "LAUNCH_NOT_FOUND"), (
            "FR-003: the crash leaves the book in the table's end state"
        )
        assert _types(core, order_id) == [
            "created",
            "sealed",
            "dispatched",
            "failed",
        ], "FR-003: the crash leaves the book in the table's end state"
        assert j.launches(order_id) == launches, "FR-003/SC-002: resolve never launches"
        j.close()
        assert_clean(j.root, j.log)


def test_resolve_lookup_error_after_kill(tmp_path):
    for point, nth, launches in LAUNCHING_KILLS:
        j, order_id = _launching_victim(
            tmp_path,
            f"{point}-{nth}",
            point,
            nth,
            runner_options={"raise_on_lookup": RuntimeError(LOOKUP_MARKER)},
        )
        clock = _clock_past_marker(j, order_id, GRACE_SECONDS + 1)
        core = j.core(clock)
        assert core.resolve("core", order_id) == "launching", (
            "FR-003: a lookup error leaves launching"
        )
        assert _types(core, order_id) == [
            "created",
            "sealed",
            "dispatched",
            "resolution_inconclusive",
        ], "FR-003: the crash leaves the book in the table's end state"
        j.assert_no_marker(LOOKUP_MARKER)
        assert LOOKUP_MARKER not in repr(audit_book(j.root, j.log)), (
            "FR-012: the audit never echoes runner text"
        )
        assert LOOKUP_MARKER not in repr(core.get_events("operator", order_id)), (
            "FR-003: the crash leaves the book in the table's end state"
        )
        assert LOOKUP_MARKER not in raw_db.database_text(j.root), (
            "FR-003: the crash leaves the book in the table's end state"
        )
        j.close()

        finder = FakeRunner(j.log)
        finder.lookup_returns("handle-later")
        later = OrderCore(j.root, {"stub": finder}, clock=clock)
        try:
            assert later.resolve("core", order_id) == "running", (
                "FR-003: a later resolve still finishes it"
            )
            assert _types(later, order_id)[-1] == "launched", (
                "FR-003: the crash leaves the book in the table's end state"
            )
        finally:
            later._store.close()
        assert j.launches(order_id) == launches, "FR-003/SC-002: resolve never launches"
        j.assert_no_marker(LOOKUP_MARKER)
        assert_clean(j.root, j.log)


def test_resolve_within_grace_is_inconclusive(tmp_path):
    for point, nth, launches in LAUNCHING_KILLS:
        j, order_id = _launching_victim(
            tmp_path,
            f"{point}-{nth}",
            point,
            nth,
            runner_options={"lookup_returns": "handle-found"},
        )
        core = j.core(_clock_past_marker(j, order_id, 5))
        assert core.resolve("core", order_id) == "launching", (
            f"FR-003: 5 s past the marker is inside the grace ({point} #{nth})"
        )
        assert _types(core, order_id) == [
            "created",
            "sealed",
            "dispatched",
            "resolution_inconclusive",
        ], "FR-003: exactly one resolution_inconclusive event"
        assert _lookups(j, order_id) == 0, (
            "FR-003: a launch inside the grace is never looked up"
        )
        assert j.launches(order_id) == launches, (
            "FR-003: the crash leaves the book in the table's end state"
        )
        j.close()
        assert_clean(j.root, j.log)


def test_resolve_refused_when_not_launching(tmp_path):
    j = Journey(tmp_path)
    core = j.core()
    draft_id = core.create_order("operator", FIELDS)
    sealed_id, _ = j.seal(FIELDS)
    running_id, running_hash = j.seal(FIELDS)
    assert j.dispatch(running_id, running_hash) == "running", (
        "FR-003: the journey needs a running order"
    )

    for label, order_id in (
        ("draft", draft_id),
        ("sealed", sealed_id),
        ("running", running_id),
    ):
        before = raw_db.snapshot(j.root)
        refusal = None
        try:
            j.core().resolve("core", order_id)
        except Exception as error:  # noqa: BLE001 - the code is asserted below
            refusal = error
        assert getattr(refusal, "code", None) == "INVALID_TRANSITION", (
            f"FR-003: resolve on a {label} order must be INVALID_TRANSITION, got {refusal!r}"
        )
        assert raw_db.snapshot(j.root) == before, (
            f"FR-003: the refused resolve on a {label} order wrote nothing"
        )
        assert _lookups(j, order_id) == 0, "FR-003: a refused resolve makes no lookup"
    j.close()
    assert_clean(j.root, j.log)


KILL_ROWS = (
    ("dispatch before", "dispatch", "commit:before", 1, True),
    ("dispatch after", "dispatch", "commit:after", 1, True),
    ("dispatch runner", "dispatch", "commit:before", 2, True),
    ("seal before", "seal", "commit:before", 1, False),
    ("seal after", "seal", "commit:after", 1, False),
    ("cancel before", "cancel", "commit:before", 1, True),
    ("cancel after", "cancel", "commit:after", 1, True),
)


def test_modes_and_event_count_after_each_kill(tmp_path):
    for name, operation, point, nth, sealed in KILL_ROWS:
        j, order_id, request_hash = _setup(
            tmp_path, name.replace(" ", "-"), sealed=sealed
        )
        _kill(j, operation, point, nth, order_id, request_hash)

        for side in ("factory.db-wal", "factory.db-shm"):
            path = j.root / side
            if path.exists():
                mode = stat.S_IMODE(os.lstat(path).st_mode)
                assert mode == 0o600, (
                    f"FR-006/FR-009: {side} after the kill ({name}) is {mode:o}, expected 600"
                )

        before = len(raw_db.snapshot(j.root)["events"])
        j.core()
        after = j.events_total()
        j.core()
        again = j.events_total()
        assert before == after == again, (
            f"FR-009: reopening after the kill ({name}) changed the event count: {before}, {after}, {again}"
        )
        j.close()
        assert_clean(j.root, j.log)
