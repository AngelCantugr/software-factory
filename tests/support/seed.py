"""Seed orders in a chosen state through the store's public operations only.

Every test that needs an order in a state the core would reach by several calls (a sealed order
made ``running``, a launching order with a dead marker) seeds it here, so a store swap changes this
one helper and no test (FR-014 class b).
"""

from datetime import UTC, datetime
from pathlib import Path

from tests.support.raw_db import raw

_EPOCH = datetime(2026, 1, 1, 12, 0, 0, tzinfo=UTC).isoformat()


def _seed_verification(store, order_id, outcome, at):
    """Plant the verification the store requires before an order may become ``outcome``."""
    with raw(Path(store._root_path)) as conn:
        conn.execute(
            "INSERT INTO verifications (order_id, request_hash, head_sha, outcome, started_at, finished_at)"
            " SELECT ?, ?, NULL, ?, ?, ? WHERE NOT EXISTS (SELECT 1 FROM verifications WHERE order_id = ?)",
            (order_id, "0" * 64, outcome, at, at, order_id),
        )


def seed_commit(store, order_id, record, event):
    """Commit ``record`` and its ``event`` together, as a completed commit does."""
    event = {"at": record.get("updated_at") or _EPOCH, "reason": None, **event}
    if event["type"] == "dispatched":
        approval = record["approval"]
        event.setdefault("request_hash", approval["request_hash"])
        event.setdefault("approval_source", approval["source"])
    if record["status"] in ("delivered", "partial"):
        _seed_verification(store, order_id, record["status"], event["at"])
    return store.commit(order_id, record, event, store.read_order(order_id)["version"])


def seed_order(store, record, event):
    """Create an order from ``record`` (which carries its ``order_id``) and its created event."""
    event = {"at": record.get("created_at") or _EPOCH, "reason": None, **event}
    return store.create_order(record, event)
