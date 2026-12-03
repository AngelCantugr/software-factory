"""Planted test-only defects (spec FR-010, research R3).

``apply_from_env`` reads ``SF_DEFECT``: unset means nothing is patched; a known letter applies that
defect once per process; an unknown letter raises, on every call. Each layer appends its own
``DEFECTS`` entries, one per line.
"""

import os
from typing import Callable, NamedTuple


class PlantedDefect(NamedTuple):
    letter: str
    patch: Callable[[], None]
    caught_by: str


DEFECTS: dict[str, PlantedDefect] = {}

_applied: set[str] = set()


def apply_from_env() -> None:
    letter = os.environ.get("SF_DEFECT")
    if not letter:
        return
    if letter not in DEFECTS:
        raise ValueError(f"unknown planted defect {letter!r}; known: {sorted(DEFECTS)}")
    if letter in _applied:
        return
    DEFECTS[letter].patch()
    _applied.add(letter)
