"""The kill targets of the crash-and-recover journeys (spec FR-003, research R2).

Contract pinned here (tests/support/procs_kill.py):

* ``run_to_kill(root, log, operation, point, nth, args)`` is a top-level spawn-child target. It opens
  an ``OrderCore`` on ``root`` (fake runner logging to ``log``) with a store ``fault`` hook that
  counts calls per point name and ends the process with ``os._exit(77)`` at the ``nth`` call of
  ``point`` (``commit:before`` or ``commit:after``). ``operation`` is ``seal``, ``cancel`` or
  ``dispatch``; ``args`` is a dict with ``order_id`` (and ``request_hash`` for dispatch).
* ``kill_and_join(root, log, operation, point, nth, args, survivor=None)`` spawns that victim, joins
  it, raises ``AssertionError`` unless its exit code is 77, then calls ``survivor()`` (if any) and
  returns the exit code. A failed check means ``survivor`` is never called.
"""

import multiprocessing

from tests.support.journey import Journey
from tests.support.procs_kill import kill_and_join, run_to_kill
from tests.unit.test_core_store import FIELDS

CRASH = 77
SPAWN = multiprocessing.get_context("spawn")


def _draft(tmp_path):
    journey = Journey(tmp_path)
    order_id = journey.core().create_order("operator", dict(FIELDS))
    journey.close()
    return journey, order_id


def _sealed(tmp_path):
    journey = Journey(tmp_path)
    order_id, request_hash = journey.seal(dict(FIELDS))
    journey.close()
    return journey, order_id, request_hash


def _run_victim(journey, operation, point, nth, args):
    proc = SPAWN.Process(
        target=run_to_kill, args=(journey.root, journey.log, operation, point, nth, args)
    )
    proc.start()
    proc.join(60)
    if proc.is_alive():
        proc.kill()
        proc.join()
    return proc.exitcode


def _state(journey, order_id):
    """(status, total events) read through a fresh core, as a survivor would."""
    status = journey.core()._store.read_order(order_id)["status"]
    total = journey.events_total()
    journey.close()
    return status, total


def test_victim_exits_77_at_named_point(tmp_path):
    # Seal killed before the commit: exit 77, nothing written (FR-003 row "seal, before the commit").
    journey, order_id = _draft(tmp_path / "seal_before")
    before = _state(journey, order_id)
    code = _run_victim(journey, "seal", "commit:before", 1, {"order_id": order_id})
    assert code == CRASH, f"FR-003: victim must end with exit code 77 at commit:before, got {code}"
    assert before[0] == "draft"
    assert _state(journey, order_id) == before, (
        "FR-003: a victim killed at commit:before leaves the order draft with no sealed event"
    )

    # Seal killed after the commit: exit 77, the commit is durable (row "seal, after the commit").
    journey, order_id = _draft(tmp_path / "seal_after")
    before = _state(journey, order_id)
    code = _run_victim(journey, "seal", "commit:after", 1, {"order_id": order_id})
    assert code == CRASH, f"FR-003: victim must end with exit code 77 at commit:after, got {code}"
    assert _state(journey, order_id) == ("sealed", before[1] + 1), (
        "FR-003: a victim killed at commit:after leaves the order sealed with exactly 1 sealed event"
    )

    # Cancel killed before the commit (row "cancel, before the commit"): still sealed.
    journey, order_id, _ = _sealed(tmp_path / "cancel_before")
    before = _state(journey, order_id)
    code = _run_victim(journey, "cancel", "commit:before", 1, {"order_id": order_id})
    assert code == CRASH, f"FR-003: cancel victim must end with exit code 77, got {code}"
    assert before[0] == "sealed"
    assert _state(journey, order_id) == before, "FR-003: cancel killed before the commit stays sealed"

    # Dispatch has two commits (launching, then the handle). nth picks the occurrence per point.
    journey, order_id, request_hash = _sealed(tmp_path / "dispatch_first")
    args = {"order_id": order_id, "request_hash": request_hash}
    code = _run_victim(journey, "dispatch", "commit:before", 1, args)
    assert code == CRASH, f"FR-003: dispatch victim at commit:before #1 must exit 77, got {code}"
    assert _state(journey, order_id)[0] == "sealed", (
        "FR-003: killed at the 1st commit:before of dispatch, the order is still sealed"
    )
    assert journey.launches(order_id) == 0, "FR-003: no launch before the first commit"

    journey, order_id, request_hash = _sealed(tmp_path / "dispatch_second")
    args = {"order_id": order_id, "request_hash": request_hash}
    code = _run_victim(journey, "dispatch", "commit:before", 2, args)
    assert code == CRASH, f"FR-003: dispatch victim at commit:before #2 must exit 77, got {code}"
    assert _state(journey, order_id)[0] == "launching", (
        "FR-003: killed at the 2nd commit:before (handle store), the order is launching"
    )
    assert journey.launches(order_id) == 1, (
        "FR-003: killed after the runner call and before the handle is stored, total launches is 1"
    )


def test_kill_helper_joins_and_checks_exit_code(tmp_path):
    ran = []

    def survivor():
        # The victim was joined first: no child of the test is still running.
        ran.append([p.pid for p in multiprocessing.active_children()])

    # A victim that dies with 77 is accepted; the survivor starts only afterwards.
    journey, order_id = _draft(tmp_path / "killed")
    code = kill_and_join(
        journey.root, journey.log, "seal", "commit:before", 1, {"order_id": order_id}, survivor
    )
    assert code == CRASH, f"FR-003: the helper must return the victim's exit code 77, got {code!r}"
    assert ran == [[]], "FR-003: the survivor runs exactly once, after the victim has been joined"

    # A victim that never reaches the point finishes normally (exit 0): the helper must fail.
    ran.clear()
    journey, order_id = _draft(tmp_path / "exit0")
    failure = None
    try:
        kill_and_join(
            journey.root, journey.log, "seal", "commit:before", 99, {"order_id": order_id}, survivor
        )
    except AssertionError as error:
        failure = error
    assert failure is not None, "FR-003: a victim that exits 0 instead of 77 must fail the helper"
    assert ran == [], "FR-003: no survivor starts when the victim's exit code is not 77"

    # A victim that crashes with an error (exit 1) is not a kill either.
    journey = Journey(tmp_path / "exit1")
    failure = None
    try:
        kill_and_join(
            journey.root, journey.log, "seal", "commit:before", 1, {"order_id": "0" * 16}, survivor
        )
    except AssertionError as error:
        failure = error
    assert failure is not None, "FR-003: a victim that exits 1 instead of 77 must fail the helper"
    assert ran == [], "FR-003: no survivor starts when the victim exits 1"
