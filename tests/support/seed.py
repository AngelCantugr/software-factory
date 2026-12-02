"""Seed orders in a chosen state through the store's public operations only.

Every test that needs an order in a state the core would reach by several calls (a sealed order
made ``running``, a launching order with a dead marker) seeds it here, so a store swap changes this
one helper and no test (FR-014 class b).
"""

from datetime import datetime, timezone

_EPOCH = datetime(2026, 1, 1, 12, 0, 0, tzinfo=timezone.utc).isoformat()


def seed_commit(store, order_id, record, event):
    """Commit ``record`` and its ``event`` together, as a completed commit does."""
    event = {"at": record.get("updated_at") or _EPOCH, "reason": None, **event}
    if event["type"] == "dispatched":
        approval = record["approval"]
        event.setdefault("request_hash", approval["request_hash"])
        event.setdefault("approval_source", approval["source"])
    return store.commit(order_id, record, event, store.read_order(order_id)["version"])


def seed_order(store, record, event):
    """Create an order from ``record`` (which carries its ``order_id``) and its created event."""
    event = {"at": record.get("created_at") or _EPOCH, "reason": None, **event}
    return store.create_order(record, event)
