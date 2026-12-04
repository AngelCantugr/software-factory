"""Defect-sensitivity run (spec FR-010, SC-003; research R7).

For each planted defect the journeys that can catch it run in a child pytest with ``SF_NESTED=1`` and
``SF_DEFECT=<letter>``. ``tests/support/sensitivity.classify`` decides whether the variant was caught
(exit code exactly 1, first failure under ``tests/journeys``), and this test asserts that the journey
and the named check are the ones FR-010's table names for that letter.

Time budget (FR-011): each child runs only the journey nodes the letter's table row names, never the
whole suite, and stops at the first failure (``-x``). Defects a, b and d are all caught by the book
journey (one node each), f by the reopen check, g by the settings check. Each layer adds its own
letters to ``CASES``.
"""

import os
import subprocess
import sys
from pathlib import Path

import pytest

from tests.support.sensitivity import classify

ROOT = Path(__file__).resolve().parents[2]
CHILD_TIMEOUT_SECONDS = 60

BOOK = "tests/journeys/test_book.py::test_six_order_book"
REOPEN = "tests/journeys/test_book.py::test_reopen_never_appends_an_event"
SWARM = "tests/journeys/test_swarm_dispatch.py::test_dispatch_swarm_one_launch_each"
SETTINGS = "tests/journeys/test_file_inspection.py::test_store_connection_settings"
LATE_HANDLE = "tests/journeys/test_late_handle.py::test_late_handle_keeps_earlier_handle"

# letter -> (journey node the variant must turn red, texts one of which its failure message must carry
# to name the check FR-010 lists, the FR-010 table row in words). For (a) the book journey checks each
# order's event types (FR-001) before its closing audit (FR-007), and a dropped event row trips the
# first, so either names the last-event discrepancy.
CASES = {
    "a": (BOOK, ("FR-007", "event types"), "book journey: last-event check (FR-007)"),
    "b": (BOOK, ("O4",), "book journey O4: the dispatch with no approval must be refused APPROVAL_REQUIRED"),
    "c": (SWARM, ("exactly one launch",), "dispatch swarm: launches per order"),
    "d": (BOOK, ("FR-001: status ",), "book journey: expected listings"),
    "e": (LATE_HANDLE, ("keeps H1",), "late-handle journey: the earlier handle stays in the late_handle extra (FR-008b)"),
    "f": (REOPEN, ("FR-009",), "FR-009 event-count check"),
    "g": (SETTINGS, ("FR-006a",), "FR-006a settings check"),
}


def _nested_run(letter, node, basetemp):
    # A wide terminal keeps pytest from truncating the "FAILED node - message" line classify reads.
    env = {**os.environ, "SF_NESTED": "1", "SF_DEFECT": letter, "COLUMNS": "400"}
    command = [
        sys.executable, "-m", "pytest", node, "-x", "-q", "-p", "no:cacheprovider",
        "--basetemp", str(basetemp),
    ]
    try:
        done = subprocess.run(
            command, cwd=ROOT, env=env, capture_output=True, text=True, timeout=CHILD_TIMEOUT_SECONDS
        )
    except subprocess.TimeoutExpired as expired:
        out = expired.stdout or ""
        return (out.decode() if isinstance(out, bytes) else out), None, True
    return done.stdout + done.stderr, done.returncode, False


@pytest.mark.parametrize("letter", sorted(CASES))
def test_defect_is_caught(letter, tmp_path):
    node, checks, row = CASES[letter]
    output, returncode, timed_out = _nested_run(letter, node, tmp_path / letter)

    result = classify(output, returncode, caught_by=node, check_names=checks, timed_out=timed_out)

    assert result.caught, (
        f"FR-010/SC-003: defect {letter} was not caught (expected {row}): exit code {returncode}, "
        f"timed out {timed_out}, classify {result}; nested output tail:\n{output[-1500:]}"
    )
    assert result.journey == node, (
        f"FR-010/SC-003: defect {letter} must be caught by {node} ({row}), first failure was {result.journey}"
    )
    assert result.check is not None, (
        f"FR-010/SC-003: defect {letter} was caught by {result.journey} but not by its named check "
        f"({row}; the failure message must carry one of {checks!r}); nested output tail:\n{output[-1500:]}"
    )
