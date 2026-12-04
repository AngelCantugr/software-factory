"""Crash-and-recover journeys (spec FR-003, FR-009, FR-012): a spawned victim is killed at a named
point, then a separate, freshly spawned survivor process reopens the same file and carries on as
the operator would. The survivor is built from the files alone (``tests.support.procs_survivor``),
so nothing the setup interpreter held can help it recover; the parent only reads the files raw.

Expected values come from the FR-003 table. A kill after the runner call is the dispatch's second
commit (``commit:before`` number 2), the point where the launch is logged and the handle is not yet
stored. Each journey ends with the book audit.
"""

import itertools
import json
import os
import stat

from tests.fakes.runner import FakeRunner
from tests.journeys.test_file_inspection import FIELDS
from tests.support import raw_db
from tests.support.audit import assert_clean, audit_book
from tests.support.journey import Journey
from tests.support.procs_kill import kill_and_join
from tests.support.procs_survivor import run_survivor

GRACE_SECONDS = 60
LOOKUP_MARKER = "LOOKUP-KILL-SECRET-5e8a"
# Dispatch kill points that leave `launching`: (point, nth, launches so far).
LAUNCHING_KILLS = (("commit:after", 1, 0), ("commit:before", 2, 1))
_RUNS = itertools.count(1)


def _setup(tmp_path, name, *, sealed):
    """A closed journey with one draft or sealed order, ready for a victim."""
    j = Journey(tmp_path / name)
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


def _survive(j, steps, *, runner=None, seconds_past_marker=None, order_id=None):
    """Run ``steps`` in a fresh survivor process and return its results (FR-003)."""
    script = {"steps": steps}
    if runner:
        script["runner"] = runner
    if seconds_past_marker is not None:
        script["clock_after_marker"] = {"order_id": order_id, "seconds": seconds_past_marker}
    return run_survivor(j.root, j.log, script, j.root.parent / f"survivor-{next(_RUNS)}")


def _state(order_id):
    return {"op": "state", "order_id": order_id}


def _step(op, order_id, request_hash=None):
    return {"op": op, "order_id": order_id, "request_hash": request_hash}


def _hash_of(j, order_id):
    return json.loads(raw_db.request_body(j.root, order_id))["request_hash"]


def _lookups(j, order_id):
    return FakeRunner(j.log).lookup_count(order_id)


def _launching_victim(tmp_path, name, point, nth):
    j, order_id, request_hash = _setup(tmp_path, name, sealed=True)
    _kill(j, "dispatch", point, nth, order_id, request_hash)
    return j, order_id


def test_dispatch_killed_before_commit(tmp_path):
    j, order_id, request_hash = _setup(tmp_path, "t", sealed=True)
    _kill(j, "dispatch", "commit:before", 1, order_id, request_hash)

    assert raw_db.order_rows(j.root, order_id)["approvals"] == [], (
        "FR-003: no approval was recorded"
    )
    assert j.launches(order_id) == 0, "FR-003: no launch happened before the commit"
    before, outcome, after = _survive(
        j, [_state(order_id), _step("dispatch", order_id, request_hash), _state(order_id)]
    )

    assert before["status"] == "sealed", (
        "FR-003: dispatch killed before the commit leaves the order sealed"
    )
    assert outcome == "running", "FR-003: the survivor's dispatch succeeds"
    assert j.launches(order_id) == 1, "FR-003/SC-002: exactly one launch in total"
    assert after["types"] == [
        "created",
        "sealed",
        "dispatched",
        "launched",
    ], "FR-003: the crash leaves the book in the table's end state"
    assert_clean(j.root, j.log)


def test_dispatch_killed_after_commit(tmp_path):
    j, order_id = _launching_victim(tmp_path, "t", "commit:after", 1)

    (state,) = _survive(j, [_state(order_id)])

    assert state["status"] == "launching", (
        "FR-003: committed before the runner call, so launching"
    )
    assert state["types"] == ["created", "sealed", "dispatched"], (
        "FR-003: one dispatched event"
    )
    assert j.launches(order_id) == 0, "FR-003/SC-002: the runner was never called"
    assert_clean(j.root, j.log)


def test_dispatch_killed_after_runner_call(tmp_path):
    j, order_id = _launching_victim(tmp_path, "t", "commit:before", 2)

    (state,) = _survive(j, [_state(order_id)])

    assert state["status"] == "launching", (
        "FR-003: the handle was never stored, so launching"
    )
    assert state["types"] == ["created", "sealed", "dispatched"], (
        "FR-003: one dispatched event"
    )
    assert j.launches(order_id) == 1, "FR-003/SC-002: the runner was called once"
    assert_clean(j.root, j.log)


def test_seal_killed_before_commit(tmp_path):
    j, order_id, _ = _setup(tmp_path, "t", sealed=False)
    _kill(j, "seal", "commit:before", 1, order_id)

    state, request_hash = _survive(j, [_state(order_id), _step("seal", order_id)])

    assert state["status"] == "draft", (
        "FR-003: seal killed before the commit leaves a draft"
    )
    assert state["types"] == ["created"], "FR-003: no sealed event"
    assert j.launches(order_id) == 0, (
        "FR-003: the crash leaves the book in the table's end state"
    )

    (outcome,) = _survive(j, [_step("dispatch", order_id, request_hash)])
    assert outcome == "running", "FR-003: the survivor seals, then dispatches"
    assert j.launches(order_id) == 1, (
        "FR-003: the crash leaves the book in the table's end state"
    )
    assert_clean(j.root, j.log)


def test_seal_killed_after_commit(tmp_path):
    j, order_id, _ = _setup(tmp_path, "t", sealed=False)
    _kill(j, "seal", "commit:after", 1, order_id)

    (state,) = _survive(j, [_state(order_id)])
    assert state["status"] == "sealed", (
        "FR-003: seal killed after the commit is sealed"
    )
    assert state["types"] == ["created", "sealed"], (
        "FR-003: exactly one sealed event"
    )
    assert j.launches(order_id) == 0, (
        "FR-003: the crash leaves the book in the table's end state"
    )

    (outcome,) = _survive(j, [_step("dispatch", order_id, _hash_of(j, order_id))])
    assert outcome == "running", "FR-003: the survivor dispatches"
    assert j.launches(order_id) == 1, (
        "FR-003: the crash leaves the book in the table's end state"
    )
    assert_clean(j.root, j.log)


def test_cancel_killed_before_commit(tmp_path):
    j, order_id, _ = _setup(tmp_path, "t", sealed=True)
    _kill(j, "cancel", "commit:before", 1, order_id)

    before, outcome, after = _survive(
        j, [_state(order_id), _step("cancel", order_id), _state(order_id)]
    )

    assert before["status"] == "sealed", (
        "FR-003: cancel killed before the commit is still sealed"
    )
    assert j.launches(order_id) == 0, (
        "FR-003: the crash leaves the book in the table's end state"
    )
    assert outcome == "cancelled", "FR-003: the survivor cancels"
    assert after["types"] == ["created", "sealed", "cancelled"], (
        "FR-003: the crash leaves the book in the table's end state"
    )
    assert_clean(j.root, j.log)


def test_cancel_killed_after_commit(tmp_path):
    j, order_id, request_hash = _setup(tmp_path, "t", sealed=True)
    _kill(j, "cancel", "commit:after", 1, order_id)

    state, refusal = _survive(
        j, [_state(order_id), _step("dispatch", order_id, request_hash)]
    )

    assert state["status"] == "cancelled", (
        "FR-003: cancel killed after the commit is cancelled"
    )
    assert state["types"] == ["created", "sealed", "cancelled"], (
        "FR-003: one cancelled event"
    )
    assert refusal == "ORDER_CANCELLED", (
        f"FR-003: the survivor's dispatch must get ORDER_CANCELLED, got {refusal!r}"
    )
    assert j.launches(order_id) == 0, "FR-003: a cancelled order is never launched"
    assert_clean(j.root, j.log)


def _resolve(j, order_id, **options):
    """Resolve past the grace (or ``seconds_past_marker``) in a fresh survivor; return (result, state)."""
    seconds = options.pop("seconds_past_marker", GRACE_SECONDS + 1)
    return _survive(
        j,
        [_step("resolve", order_id), _state(order_id)],
        seconds_past_marker=seconds,
        order_id=order_id,
        **options,
    )


def test_resolve_found_after_kill(tmp_path):
    for point, nth, launches in LAUNCHING_KILLS:
        j, order_id = _launching_victim(tmp_path, f"{point}-{nth}", point, nth)
        outcome, state = _resolve(j, order_id, runner={"lookup_returns": "handle-found"})
        assert outcome == "running", f"FR-003: lookup found a handle ({point} #{nth})"
        assert state["status"] == "running", (
            "FR-003: the crash leaves the book in the table's end state"
        )
        assert j.launches(order_id) == launches, "FR-003/SC-002: resolve never launches"
        assert state["types"] == [
            "created",
            "sealed",
            "dispatched",
            "launched",
        ], "FR-003: the crash leaves the book in the table's end state"
        assert_clean(j.root, j.log)


def test_resolve_not_found_after_kill(tmp_path):
    for point, nth, launches in LAUNCHING_KILLS:
        j, order_id = _launching_victim(tmp_path, f"{point}-{nth}", point, nth)
        outcome, state = _resolve(j, order_id)
        assert outcome == "failed", f"FR-003: lookup found nothing ({point} #{nth})"
        assert (state["status"], state["reason"]) == ("failed", "LAUNCH_NOT_FOUND"), (
            "FR-003: the crash leaves the book in the table's end state"
        )
        assert state["types"] == [
            "created",
            "sealed",
            "dispatched",
            "failed",
        ], "FR-003: the crash leaves the book in the table's end state"
        assert j.launches(order_id) == launches, "FR-003/SC-002: resolve never launches"
        assert_clean(j.root, j.log)


def test_resolve_lookup_error_after_kill(tmp_path):
    for point, nth, launches in LAUNCHING_KILLS:
        j, order_id = _launching_victim(tmp_path, f"{point}-{nth}", point, nth)
        outcome, state = _resolve(j, order_id, runner={"raise_on_lookup": LOOKUP_MARKER})
        assert outcome == "launching", "FR-003: a lookup error leaves launching"
        assert state["types"] == [
            "created",
            "sealed",
            "dispatched",
            "resolution_inconclusive",
        ], "FR-003: the crash leaves the book in the table's end state"
        j.assert_no_marker(LOOKUP_MARKER)
        assert LOOKUP_MARKER not in repr(audit_book(j.root, j.log)), (
            "FR-012: the audit never echoes runner text"
        )
        assert LOOKUP_MARKER not in repr(state), (
            "FR-003: the crash leaves the book in the table's end state"
        )
        assert LOOKUP_MARKER not in raw_db.database_text(j.root), (
            "FR-003: the crash leaves the book in the table's end state"
        )

        outcome, state = _resolve(j, order_id, runner={"lookup_returns": "handle-later"})
        assert outcome == "running", "FR-003: a later resolve still finishes it"
        assert state["types"][-1] == "launched", (
            "FR-003: the crash leaves the book in the table's end state"
        )
        assert j.launches(order_id) == launches, "FR-003/SC-002: resolve never launches"
        j.assert_no_marker(LOOKUP_MARKER)
        assert_clean(j.root, j.log)


def test_resolve_within_grace_is_inconclusive(tmp_path):
    for point, nth, launches in LAUNCHING_KILLS:
        j, order_id = _launching_victim(tmp_path, f"{point}-{nth}", point, nth)
        outcome, state = _resolve(
            j,
            order_id,
            runner={"lookup_returns": "handle-found"},
            seconds_past_marker=5,
        )
        assert outcome == "launching", (
            f"FR-003: 5 s past the marker is inside the grace ({point} #{nth})"
        )
        assert state["types"] == [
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

        counts = [len(raw_db.snapshot(j.root)["events"])]
        for _ in range(2):  # each reopen is a fresh survivor process
            _survive(j, [_state(order_id)])
            counts.append(len(raw_db.snapshot(j.root)["events"]))
        assert len(set(counts)) == 1, (
            f"FR-009: reopening after the kill ({name}) changed the event count: {counts}"
        )
        assert_clean(j.root, j.log)
