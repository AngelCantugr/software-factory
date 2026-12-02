"""Lifecycle transition table behavior (FR-011)."""

import itertools

import pytest

from software_factory import lifecycle
from software_factory.errors import FactoryError, ReasonCode

# Written out from the FR-011 table in spec.md, independent of the implementation.
ALLOWED = [
    ("draft", "sealed"),
    ("sealed", "launching"),
    ("sealed", "cancelled"),
    ("launching", "running"),
    ("launching", "failed"),
    ("running", "delivered"),
    ("running", "partial"),
    ("running", "failed"),
    ("running", "cancelled"),
    ("delivered", "landed"),
    ("delivered", "closed"),
    ("partial", "closed"),
    ("failed", "closed"),
    ("cancelled", "closed"),
]

# Named explicitly in FR-011 "Disallowed examples tested".
DISALLOWED_EXAMPLES = [
    ("draft", "running"),
    ("draft", "cancelled"),
    ("launching", "cancelled"),
    ("failed", "landed"),
    ("cancelled", "landed"),
]

ALL_STATUSES = [
    "draft",
    "sealed",
    "launching",
    "running",
    "delivered",
    "partial",
    "failed",
    "cancelled",
    "landed",
    "closed",
]


def _transition():
    fn = getattr(lifecycle, "transition", None)
    assert callable(fn), "FR-011: lifecycle.transition() must exist"
    return fn


@pytest.mark.parametrize(("current", "target"), ALLOWED)
def test_allowed_pairs_accepted(current: str, target: str) -> None:
    result = _transition()(current, target)
    assert result == target, (
        f"FR-011: {current} -> {target} is in the table and must return the new status {target!r}"
    )


@pytest.mark.parametrize(("current", "target"), DISALLOWED_EXAMPLES)
def test_disallowed_pairs_refused(current: str, target: str) -> None:
    with pytest.raises(FactoryError) as excinfo:
        _transition()(current, target)
    assert excinfo.value.code == ReasonCode.INVALID_TRANSITION, (
        f"FR-011: {current} -> {target} must be refused with INVALID_TRANSITION"
    )


def test_every_pair_outside_the_table_refused() -> None:
    transition = _transition()
    allowed = set(ALLOWED)
    for current, target in itertools.product(ALL_STATUSES, repeat=2):
        if (current, target) in allowed:
            continue
        with pytest.raises(FactoryError) as excinfo:
            transition(current, target)
        assert excinfo.value.code == ReasonCode.INVALID_TRANSITION, (
            f"FR-011: {current} -> {target} is not in the table and must be INVALID_TRANSITION"
        )
