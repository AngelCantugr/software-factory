"""Sensitivity runner logic (spec FR-010). Stub scaffold: real behaviour lands with T047/T049/T051."""

from typing import NamedTuple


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
    return SensitivityResult(caught=False, journey=None, check=None)
