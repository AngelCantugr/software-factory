"""Actor rules: the closed actor set and operation-to-allowed-actor table (FR-020)."""

import pytest

from software_factory import lifecycle
from software_factory.errors import FactoryError, ReasonCode

# Written out from data-model.md "Lifecycle and actors", independent of the implementation.
ALLOWED = {
    "create_order": {"model", "operator"},
    "update_draft": {"model", "operator"},
    "seal_order": {"model", "operator"},
    "cancel_order": {"model", "operator"},
    "dispatch": {"operator"},
    "resolve": {"core"},
    "observe_order": {"core"},
    "get_outputs": {"core", "operator"},
    "teardown_order": {"core", "operator"},
    "get_order": {"model", "operator", "core"},
    "get_events": {"model", "operator", "core"},
    "list_orders": {"model", "operator", "core"},
    # 006 contracts/core-operations.md (006 FR-001, FR-012).
    "verify_order": {"core", "operator"},
    "get_verification": {"core", "operator", "model"},
    # 007 FR-002: operator-only core reads for the order CLI.
    "sealed_hash": {"operator"},
    "list_artefacts": {"operator"},
    # 008 FR-011: the sealed allow list, readable by whoever may call get_order.
    "get_allow_paths": {"model", "operator", "core"},
}
ACTORS = {"model", "operator", "core"}

# Missing (None), empty, unknown, and wrong-case actors (FR-020: "a missing or other actor").
BAD_ACTORS = [None, "", "admin", "Operator", "MODEL", "system"]


def _check_actor():
    check = getattr(lifecycle, "check_actor", None)
    assert callable(check), "lifecycle.check_actor(operation, actor) must exist (FR-020)"
    return check


def _refused(operation: str, actor: object) -> bool:
    try:
        _check_actor()(operation, actor)
    except FactoryError as err:
        assert err.code is ReasonCode.INVALID_ACTOR, (
            f"{operation} by {actor!r} must be refused with INVALID_ACTOR, got {err.code}"
        )
        return True
    return False


def test_actor_table_and_invalid_actor() -> None:
    for operation, allowed in ALLOWED.items():
        for actor in sorted(ACTORS):
            refused = _refused(operation, actor)
            assert refused == (actor not in allowed), (
                f"{operation} by {actor!r}: expected "
                f"{'accepted' if actor in allowed else 'INVALID_ACTOR'} (FR-020, data-model.md)"
            )
        for actor in BAD_ACTORS:
            assert _refused(operation, actor), (
                f"{operation} by {actor!r} must be refused with INVALID_ACTOR (FR-020)"
            )


@pytest.mark.parametrize("operation", ["create_order", "seal_order", "cancel_order"])
def test_core_cannot_declare_caller_actor_operations(operation: str) -> None:
    """FR-020: create/seal/cancel actor MUST be model or operator, never core."""
    with pytest.raises(FactoryError) as info:
        _check_actor()(operation, "core")
    assert info.value.code is ReasonCode.INVALID_ACTOR


@pytest.mark.parametrize("actor", [1, 0, 1.5, True, ["operator"], {"actor": "operator"}, ("model",), b"model"])
@pytest.mark.parametrize("operation", sorted(ALLOWED))
def test_non_string_actor_refused(operation: str, actor: object) -> None:
    """FR-020: a non-string or unhashable actor is INVALID_ACTOR, never a TypeError."""
    with pytest.raises(FactoryError) as info:
        _check_actor()(operation, actor)
    assert info.value.code is ReasonCode.INVALID_ACTOR
