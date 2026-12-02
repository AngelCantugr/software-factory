"""The order core: draft creation and update (FR-001, FR-004, FR-009, FR-012, FR-020)."""

from datetime import UTC, datetime

from software_factory.errors import FactoryError, ReasonCode
from software_factory.lifecycle import check_actor
from software_factory.store import Store

# The FR-001 draft field names; anything else (an approval, a hash, a status) is INVALID_FIELD.
DRAFT_FIELDS = frozenset(
    {
        "intent",
        "brief",
        "repo",
        "base_sha",
        "runner_id",
        "launch_description",
        "deliverable_predicate",
        "memories",
        "conventions",
    }
)


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _check_fields(fields) -> None:
    if not isinstance(fields, dict):
        raise FactoryError(ReasonCode.INVALID_FIELD)
    for name in fields:
        if name not in DRAFT_FIELDS:
            raise FactoryError(ReasonCode.INVALID_FIELD, field=str(name))


class OrderCore:
    def __init__(self, store_root, runners, *, clock=None, ids=None, launch_grace=60):
        self._clock = clock if clock is not None else _utc_now
        self._runners = runners
        self._launch_grace = launch_grace
        self._store = Store(store_root, ids=ids, clock=self._clock)

    def create_order(self, actor, fields):
        check_actor("create_order", actor)
        _check_fields(fields)
        now = self._clock().isoformat()
        last_commit = {
            "type": "created",
            "actor": actor,
            "reason": None,
            "from_status": None,
            "to_status": "draft",
        }
        # The store picks the id, so the record is created at version 0 without it and the
        # commit that stamps `order_id` (version 1) is the one the single `created` event
        # belongs to.
        order_id = self._store.create_order(
            {
                "status": "draft",
                "repo": fields.get("repo"),
                "version": 0,
                "created_at": now,
                "updated_at": now,
                "draft": dict(fields),
                "approval": None,
                "launch_attempt": None,
                "response": None,
                "reason": None,
            }
        )
        record = {**self._store.read_order(order_id), "order_id": order_id}
        written = self._store.commit(order_id, record, last_commit)
        self._store.append_event(
            order_id, {**last_commit, "version": written["version"], "at": now}
        )
        return order_id

    def update_draft(self, actor, order_id, fields):
        check_actor("update_draft", actor)
        with self._store.lock(order_id):
            order = self._store.read_order(order_id)
            if order["status"] != "draft":
                raise FactoryError(ReasonCode.ORDER_SEALED)
            _check_fields(fields)
            now = self._clock().isoformat()
            last_commit = {
                "type": "draft_updated",
                "actor": actor,
                "reason": None,
                "from_status": "draft",
                "to_status": "draft",
            }
            record = {
                **order,
                "draft": {**order["draft"], **fields},
                "updated_at": now,
            }
            if "repo" in fields:
                record["repo"] = fields["repo"]
            written = self._store.commit(order_id, record, last_commit)
            self._store.append_event(
                order_id, {**last_commit, "version": written["version"], "at": now}
            )
