"""The survivor target of the crash-and-recover journeys (spec FR-003).

Contract pinned here (tests/support/procs_survivor.py):

* ``survive(root, log, script, out_path)`` is a top-level spawn-child target. It opens an
  ``OrderCore`` on ``root`` (fake runner logging to ``log``) and runs ``script["steps"]`` in order,
  then writes JSON ``{"pid": <its pid>, "results": [...]}`` to ``out_path`` and exits 0. A step is
  ``{"op": name, "order_id": id, ...}``; its result is the returned status or request hash, or the
  refusal's reason code (a refusal never stops the run). Ops: ``state`` (result
  ``{"status", "reason", "types"}``), ``seal``, ``dispatch`` (needs ``request_hash``), ``cancel``,
  ``resolve``. An unknown op ends the process with a non-zero exit code.
* ``script["runner"]`` may hold ``lookup_returns`` (a handle) and ``raise_on_lookup`` (a message for a
  RuntimeError). ``script["clock_after_marker"]`` is ``{"order_id", "seconds"}``: the core's clock is
  fixed that many seconds after the order's in-flight marker.
* ``run_survivor(root, log, script, directory)`` spawns it, joins it, raises ``AssertionError``
  unless it exited 0 in a different process than the caller, and returns the results list.
"""

import pytest

from tests.support.journey import Journey
from tests.support.procs_kill import kill_and_join
from tests.support.procs_survivor import run_survivor
from tests.unit.test_core_store import FIELDS


def _sealed(tmp_path):
    journey = Journey(tmp_path)
    order_id, request_hash = journey.seal(dict(FIELDS))
    journey.close()
    return journey, order_id, request_hash


def test_survivor_runs_steps_in_another_process(tmp_path):
    journey, order_id, request_hash = _sealed(tmp_path)

    results = run_survivor(
        journey.root,
        journey.log,
        {
            "steps": [
                {"op": "state", "order_id": order_id},
                {"op": "dispatch", "order_id": order_id, "request_hash": request_hash},
                {"op": "state", "order_id": order_id},
            ]
        },
        tmp_path / "out",
    )

    assert results[0] == {"status": "sealed", "reason": None, "types": ["created", "sealed"]}, (
        f"FR-003: the first state step reads the sealed order, got {results[0]!r}"
    )
    assert results[1] == "running", f"FR-003: the dispatch step returns the status, got {results[1]!r}"
    assert results[2]["types"] == ["created", "sealed", "dispatched", "launched"], (
        f"FR-003: the last state step sees the dispatch, got {results[2]!r}"
    )
    assert journey.launches(order_id) == 1, "FR-003/SC-002: the survivor launched exactly once"


def test_survivor_reports_refusals_and_keeps_going(tmp_path):
    journey, order_id, request_hash = _sealed(tmp_path)

    results = run_survivor(
        journey.root,
        journey.log,
        {
            "steps": [
                {"op": "cancel", "order_id": order_id},
                {"op": "dispatch", "order_id": order_id, "request_hash": request_hash},
                {"op": "resolve", "order_id": order_id},
            ]
        },
        tmp_path / "out",
    )

    assert results == ["cancelled", "ORDER_CANCELLED", "INVALID_TRANSITION"], (
        f"FR-003: refusals come back as reason codes and later steps still run, got {results!r}"
    )


def test_survivor_applies_runner_options_and_marker_clock(tmp_path):
    for options, expected in (
        ({"lookup_returns": "handle-found"}, "running"),
        ({"raise_on_lookup": "boom"}, "launching"),
        ({}, "failed"),
    ):
        journey, order_id, request_hash = _sealed(tmp_path / str(expected))
        kill_and_join(
            journey.root,
            journey.log,
            "dispatch",
            "commit:after",
            1,
            {"order_id": order_id, "request_hash": request_hash},
        )

        results = run_survivor(
            journey.root,
            journey.log,
            {
                "runner": options,
                "clock_after_marker": {"order_id": order_id, "seconds": 61},
                "steps": [{"op": "resolve", "order_id": order_id}],
            },
            tmp_path / f"out-{expected}",
        )

        assert results == [expected], (
            f"FR-003: resolve 61 s past the marker with runner options {options!r} must give "
            f"{expected!r}, got {results!r}"
        )


def test_survivor_with_unknown_op_fails_the_run(tmp_path):
    journey, order_id, _ = _sealed(tmp_path)

    with pytest.raises(AssertionError):
        run_survivor(
            journey.root,
            journey.log,
            {"steps": [{"op": "frobnicate", "order_id": order_id}]},
            tmp_path / "out",
        )
