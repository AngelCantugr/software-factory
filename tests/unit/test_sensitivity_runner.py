"""The sensitivity runner's rule for what counts as a catch (spec FR-010, SC-003; research R7).

``classify(output, returncode, caught_by=..., check_names=..., timed_out=...)`` judges one nested
``pytest -x -q`` run. The contract names no signature, so this one is chosen here: it returns an
object with ``caught`` (bool), ``journey`` (first failing node id or None) and ``check`` (the first
name from ``check_names`` found in that first failure's message, else None). Output text is written
in pytest's real ``-q`` shape (FAILURES section and short summary). The check name leads the
assertion message, as journey messages are to carry it (R7), so a width-truncated summary keeps it.
"""

from tests.support.sensitivity import classify

CAUGHT_BY = "tests/journeys/test_book.py::test_book_journey"
CHECKS = ("status_last_event", "replay", "launches")


def _output(*failures, passed=3):
    """pytest -q output for failures given as (node id, message) pairs."""
    lines = ["F" * len(failures) + "." * passed + "  [100%]", "=== FAILURES ==="]
    for node, msg in failures:
        lines += [f"___ {node.split('::', 1)[1]} ___", f"E   AssertionError: {msg}"]
    lines.append("=== short test summary info ===")
    lines += [f"FAILED {node} - AssertionError: {msg}" for node, msg in failures]
    lines.append(f"{len(failures)} failed, {passed} passed in 1.20s")
    return "\n".join(lines) + "\n"


JOURNEY_FAIL = _output((CAUGHT_BY, "status_last_event: order O1 status draft, last event sealed (FR-007)"))


def test_only_exit_code_1_counts_as_caught():
    # FR-010 / R7: exit code 1 with a journey failure is a catch (positive control).
    ok = classify(JOURNEY_FAIL, 1, caught_by=CAUGHT_BY, check_names=CHECKS)
    assert ok.caught is True, "FR-010: exit code 1 with the caught_by journey failing must count as caught"
    # Exit codes 2 to 5 (interrupted, internal error, usage, nothing collected) are failures of the
    # check itself, even when the output still shows a journey failure line.
    for code in (0, 2, 3, 4, 5):
        res = classify(JOURNEY_FAIL, code, caught_by=CAUGHT_BY, check_names=CHECKS)
        assert res.caught is False, f"FR-010: exit code {code} must not count as caught"
    # A timeout is not a catch, whatever the exit status of the killed child.
    for code in (1, -9):
        res = classify(JOURNEY_FAIL, code, caught_by=CAUGHT_BY, check_names=CHECKS, timed_out=True)
        assert res.caught is False, f"FR-010: a timeout (exit {code}) must not count as caught"
    # An import error is not a catch: collection error (exit 2) and an ERROR line with no failure.
    import_error = (
        "ERROR tests/journeys/test_book.py - ModuleNotFoundError: No module named 'tests.support.nope'\n"
        "!!! Interrupted: 1 error during collection !!!\n1 error in 0.10s\n"
    )
    for code in (1, 2):
        res = classify(import_error, code, caught_by=CAUGHT_BY, check_names=CHECKS)
        assert res.caught is False, f"FR-010: an import error (exit {code}) must not count as caught"


def test_first_failure_must_be_a_journey():
    # FR-010 / R7: the first failing node id must be caught_by or a test under tests/journeys.
    other_journey = "tests/journeys/test_swarm_dispatch.py::test_swarm[4]"
    res = classify(_output((other_journey, "launches: order O3 has 2 launches")), 1, caught_by=CAUGHT_BY)
    assert res.caught is True, "FR-010: a failure in any test under tests/journeys is a catch"

    elsewhere = "tests/unit/test_core_store.py::test_core_runs_on_sqlite_store"
    for node in (
        elsewhere,
        "tests/journeys_extra/test_x.py::test_x",  # lookalike directory, not tests/journeys
        "tests/unit/tests/journeys/test_y.py::test_y",  # journeys deeper in another path
    ):
        res = classify(_output((node, "boom")), 1, caught_by=CAUGHT_BY)
        assert res.caught is False, f"FR-010: a first failure at {node} is not a journey and not caught_by"

    # caught_by itself counts even when it lives outside tests/journeys.
    unit_caught_by = "tests/unit/test_core_store.py::test_core_runs_on_sqlite_store"
    res = classify(_output((elsewhere, "boom")), 1, caught_by=unit_caught_by)
    assert res.caught is True, "FR-010: a first failure equal to the variant's caught_by is a catch"

    # Exit code 1 but no failing node id at all is not a catch.
    res = classify("1 passed in 0.1s\n", 1, caught_by=CAUGHT_BY)
    assert res.caught is False, "FR-010: exit 1 without any failing node id must not count as caught"

    # Only the FIRST failing node counts: a non-journey first failure is not rescued by a later journey.
    mixed = _output((elsewhere, "boom"), (CAUGHT_BY, "status_last_event: x"))
    res = classify(mixed, 1, caught_by=CAUGHT_BY)
    assert res.caught is False, "FR-010: the first failing node id decides, a later journey failure does not"


def test_result_records_journey_and_named_check():
    # SC-003: the result reports which journey caught the variant ...
    res = classify(JOURNEY_FAIL, 1, caught_by=CAUGHT_BY, check_names=CHECKS)
    assert res.journey == CAUGHT_BY, "SC-003: result must record the first failing journey node id"
    # ... and which named check fired (FR-010: the test confirms the named check fired).
    assert res.check == "status_last_event", "SC-003: result must record the named check that fired"

    # With several failures, both come from the FIRST failure, not a later one.
    first = "tests/journeys/test_swarm_dispatch.py::test_swarm[4]"
    out = _output((first, "launches: order O3 has 2 launches"), (CAUGHT_BY, "replay: bad history"))
    res = classify(out, 1, caught_by=CAUGHT_BY, check_names=CHECKS)
    assert res.journey == first, "SC-003: the recorded journey is the first failing node id"
    assert res.check == "launches", "SC-003: the recorded check is the one named by the first failure"

    # A failure that names none of the known checks records no check.
    res = classify(_output((CAUGHT_BY, "something else broke")), 1, caught_by=CAUGHT_BY, check_names=CHECKS)
    assert res.journey == CAUGHT_BY, "SC-003: the journey is recorded even when no named check fired"
    assert res.check is None, "SC-003: no known check name in the message means no check is recorded"
