"""The event record, shared by the core and its mixins (a module of its own: no import cycle)."""


def _event(type_, actor, from_status, to_status, at, *, reason=None, **extra):
    """An event the store logs with its commit; the store adds the version, seq and order id."""
    return {
        "type": type_,
        "actor": actor,
        "reason": reason,
        "from_status": from_status,
        "to_status": to_status,
        "at": at,
        **extra,
    }
