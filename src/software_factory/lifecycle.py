"""The order lifecycle: the FR-011 transition table as data, and ``transition()``."""

from software_factory.errors import FactoryError, ReasonCode

# One row per source status: the statuses it may move to (FR-011).
TRANSITIONS: dict[str, frozenset[str]] = {
    "draft": frozenset({"sealed"}),
    "sealed": frozenset({"launching", "cancelled"}),
    "launching": frozenset({"running", "failed"}),
    "running": frozenset({"delivered", "partial", "failed", "cancelled"}),
    "delivered": frozenset({"landed", "closed"}),
    "partial": frozenset({"closed"}),
    "failed": frozenset({"closed"}),
    "cancelled": frozenset({"closed"}),
    "landed": frozenset(),
    "closed": frozenset(),
}


def transition(current: str, target: str) -> str:
    """Return ``target`` if ``current -> target`` is in the table, else refuse."""
    if target not in TRANSITIONS.get(current, frozenset()):
        raise FactoryError(ReasonCode.INVALID_TRANSITION)
    return target
