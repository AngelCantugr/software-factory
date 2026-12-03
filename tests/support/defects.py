"""Planted test-only defects (spec FR-010). Stub scaffold: real behaviour lands with T042/T044."""

from typing import Callable, NamedTuple


class PlantedDefect(NamedTuple):
    letter: str
    patch: Callable[[], None]
    caught_by: str


DEFECTS: dict[str, PlantedDefect] = {}


def apply_from_env() -> None:
    return None
