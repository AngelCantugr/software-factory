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

# The one status no transition targets: where every order starts (create_order's first status).
INITIAL_STATUS = "draft"

ACTORS: frozenset[str] = frozenset({"model", "operator", "core"})

# One row per operation: the actors allowed to perform it (FR-020).
ALLOWED_ACTORS: dict[str, frozenset[str]] = {
    "create_order": frozenset({"model", "operator"}),
    "update_draft": frozenset({"model", "operator"}),
    "seal_order": frozenset({"model", "operator"}),
    "cancel_order": frozenset({"model", "operator"}),
    "dispatch": frozenset({"operator"}),
    "resolve": frozenset({"core"}),
    "observe_order": frozenset({"core"}),
    "get_outputs": frozenset({"core", "operator"}),
    "teardown_order": frozenset({"core", "operator"}),
    "verify_order": frozenset({"core", "operator"}),
    "get_verification": ACTORS,
    "get_order": ACTORS,
    "get_allow_paths": ACTORS,
    "get_events": ACTORS,
    "list_orders": ACTORS,
    "sealed_hash": frozenset({"operator"}),
    "list_artefacts": frozenset({"operator"}),
}


def check_actor(operation: str, actor: object) -> None:
    """Refuse with INVALID_ACTOR unless ``actor`` may perform ``operation``."""
    allowed = ALLOWED_ACTORS.get(operation, frozenset())
    if not isinstance(actor, str) or actor not in allowed:
        raise FactoryError(ReasonCode.INVALID_ACTOR)


def transition(current: str, target: str) -> str:
    """Return ``target`` if ``current -> target`` is in the table, else refuse."""
    if target not in TRANSITIONS.get(current, frozenset()):
        raise FactoryError(ReasonCode.INVALID_TRANSITION)
    return target


def render_markdown() -> str:
    """Render ``TRANSITIONS`` as a Markdown table, one row per source status."""
    lines = ["| From | To |", "| --- | --- |"]
    for source, targets in TRANSITIONS.items():
        rendered = ", ".join(sorted(targets)) if targets else "(terminal)"
        lines.append(f"| {source} | {rendered} |")
    return "\n".join(lines)
