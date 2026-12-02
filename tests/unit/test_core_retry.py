"""A conflicting write makes the core re-read and re-check; too many conflicts give up (FR-007)."""

import pytest

from software_factory.core import OrderCore
from software_factory.errors import FactoryError, ReasonCode, StoreConflict

FIELDS = {
    "intent": "Add a health endpoint",
    "brief": "Implement GET /health returning 200.",
    "repo": "example/service",
}


class ConflictingStore:
    """Raises StoreConflict from ``commit`` a set number of times, then forwards to the store."""

    def __init__(self, store, conflicts):
        self._store = store
        self.conflicts = conflicts
        self.reads = 0

    def read_order(self, order_id):
        self.reads += 1
        return self._store.read_order(order_id)

    def commit(self, *args, **kwargs):
        if self.conflicts:
            self.conflicts -= 1
            raise StoreConflict
        return self._store.commit(*args, **kwargs)

    def __getattr__(self, name):
        return getattr(self._store, name)


def _core(store_root, fixed_clock, fixed_ids, conflicts):
    core = OrderCore(store_root, {}, clock=fixed_clock, ids=fixed_ids)
    order_id = core.create_order("model", dict(FIELDS))
    core._store = ConflictingStore(core._store, conflicts)
    return core, order_id


def test_conflict_retries_and_counts(store_root, fixed_clock, fixed_ids):
    core, order_id = _core(store_root, fixed_clock, fixed_ids, conflicts=1)
    assert core.conflict_retries == 0
    reads = core._store.reads

    core.update_draft("model", order_id, {"intent": "changed"})

    assert core.conflict_retries == 1, "the one conflict is retried once and counted"
    assert core._store.reads - reads == 2, "the retry re-reads the order before re-checking"
    assert core.get_order("core", order_id)["status"] == "draft"
    assert core._store.read_order(order_id)["draft"]["intent"] == "changed"
    assert core._store.read_order(order_id)["version"] == 2, "the update committed once"

    core._store.conflicts = 4
    core.update_draft("model", order_id, {"intent": "again"})
    assert core.conflict_retries == 5, "four more conflicts are retried and counted"


def test_five_conflicts_refuse_store_busy(store_root, fixed_clock, fixed_ids):
    core, order_id = _core(store_root, fixed_clock, fixed_ids, conflicts=5)
    before = core._store.read_order(order_id)

    with pytest.raises(FactoryError) as caught:
        core.update_draft("model", order_id, {"intent": "never lands"})

    assert caught.value.code == ReasonCode.STORE_BUSY, "the fifth conflict refuses STORE_BUSY"
    assert core.conflict_retries == 4, "four retries, then the fifth conflict is refused"
    assert core._store.read_order(order_id) == before, "nothing was written"


def test_retry_exhaustion_is_store_busy(store_root, fixed_clock, fixed_ids):
    """A conflict that arrives after the wait_seconds deadline is not retried (FR-007)."""
    import time

    core = OrderCore(
        store_root, {}, clock=fixed_clock, ids=fixed_ids, store_options={"wait_seconds": 0.05}
    )
    order_id = core.create_order("model", dict(FIELDS))
    slow = ConflictingStore(core._store, conflicts=99)
    real_commit = slow.commit

    def commit_after_deadline(*args, **kwargs):
        time.sleep(0.1)
        return real_commit(*args, **kwargs)

    slow.commit = commit_after_deadline
    core._store = slow
    before = core._store.read_order(order_id)

    with pytest.raises(FactoryError) as caught:
        core.update_draft("model", order_id, {"intent": "never lands"})

    assert caught.value.code == ReasonCode.STORE_BUSY
    assert core.conflict_retries == 0, "past the deadline the first conflict is not retried"
    assert core._store.read_order(order_id) == before, "nothing was written"
    assert len(core._store.read_events(order_id)) == 1, "no event was written"
