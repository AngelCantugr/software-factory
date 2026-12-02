"""A busy store refuses and writes nothing (FR-007)."""

import sqlite3
import time

import pytest

from software_factory.errors import FactoryError, ReasonCode
from software_factory.sqlite_store import SqliteStore
from tests.support.raw_db import db_path
from tests.support.records import ORDER_A, event, record


def test_busy_store_refuses_and_writes_nothing(store_root):
    with SqliteStore(store_root, wait_seconds=0.2) as store:
        store.create_order(record(), event())
        holder = sqlite3.connect(db_path(store_root), isolation_level=None)
        holder.execute("BEGIN IMMEDIATE")  # another writer holds the store
        try:
            started = time.monotonic()
            with pytest.raises(FactoryError) as caught:
                store.append_event(ORDER_A, event("dispatch_refused", "draft", "draft"), 1)
            assert caught.value.code == ReasonCode.STORE_BUSY
            assert 0.15 <= time.monotonic() - started < 3, "it waited about wait_seconds"
            with pytest.raises(FactoryError) as caught:
                store.commit(ORDER_A, record(status="sealed"), event("sealed"), 1)
            assert caught.value.code == ReasonCode.STORE_BUSY
        finally:
            holder.execute("ROLLBACK")
            holder.close()
        assert [e["type"] for e in store.read_events(ORDER_A)] == ["created"], "not even an event"
        assert store.read_order(ORDER_A)["status"] == "draft"


@pytest.mark.parametrize("wait", [0, -1, -0.5, None, "5", True])
def test_non_positive_wait_refused(store_root, wait):
    with pytest.raises(FactoryError) as caught:
        SqliteStore(store_root, wait_seconds=wait)
    assert caught.value.code == ReasonCode.INVALID_FIELD
    assert not store_root.exists() or not (store_root / "factory.db").exists()


@pytest.mark.parametrize("wait", [float("nan"), float("inf")])
def test_non_finite_wait_refused(store_root, wait):
    with pytest.raises(FactoryError) as caught:
        SqliteStore(store_root, wait_seconds=wait)
    assert caught.value.code == ReasonCode.INVALID_FIELD
