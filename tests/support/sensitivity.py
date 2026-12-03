"""Sensitivity runner logic (spec FR-010, SC-003; research R7).

``classify`` judges one nested ``pytest -x -q`` run: a variant is caught only when the exit code is
exactly 1, the run did not time out, and the first failing node id is the variant's ``caught_by`` or
a test under ``tests/journeys``. Exit codes 0 and 2 to 5, a timeout and an import error (a collection
error leaves no FAILED line) are failures of the check itself, not catches.
"""

import re
from typing import NamedTuple

JOURNEYS_PREFIX = "tests/journeys/"
_FAILED = re.compile(r"^FAILED (\S+)(?: - (.*))?$", re.MULTILINE)


class SensitivityResult(NamedTuple):
    caught: bool
    journey: str | None
    check: str | None


def classify(
    output: str,
    returncode: int | None,
    *,
    caught_by: str,
    check_names: tuple[str, ...] = (),
    timed_out: bool = False,
) -> SensitivityResult:
    not_caught = SensitivityResult(caught=False, journey=None, check=None)
    if timed_out or returncode != 1:
        return not_caught
    first = _FAILED.search(output)
    if first is None:
        return not_caught
    node, message = first.group(1), first.group(2) or ""
    if node != caught_by and not node.startswith(JOURNEYS_PREFIX):
        return not_caught
    check = next((name for name in check_names if name in message), None)
    return SensitivityResult(caught=True, journey=node, check=check)
