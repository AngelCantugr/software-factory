"""A store that cannot write refuses with STORE_WRITE_FAILED and keeps its rows (FR-011, FR-017)."""

import pytest

from software_factory.errors import FactoryError, ReasonCode
from software_factory.sqlite_store import SqliteStore
from tests.support.raw_db import raw
from tests.support.records import ORDER_A, ORDER_B, event, record


def dump(store_root):
    with raw(store_root) as conn:
        return {
            table: conn.execute(f"SELECT * FROM {table} ORDER BY 1, 2").fetchall()
            for table in ("orders", "requests", "approvals", "attempts", "responses", "events")
        }


@pytest.mark.parametrize("failure", ["read-only", "full"])
def test_write_failure_keeps_previous_state(store_root, failure):
    with SqliteStore(store_root) as store:
        store.create_order(record(), event())
        before = dump(store_root)
        conn = store._conn()
        if failure == "read-only":
            conn.execute("PRAGMA query_only = ON")
        else:
            pages = conn.execute("PRAGMA page_count").fetchone()[0]
            conn.execute(f"PRAGMA max_page_count = {pages}")  # no room to grow
        big = {"intent": "x" * 200_000}

        with pytest.raises(FactoryError) as caught:
            store.create_order(record(ORDER_B, draft=big), event())
        assert caught.value.code == ReasonCode.STORE_WRITE_FAILED
        with pytest.raises(FactoryError) as caught:
            store.commit(ORDER_A, record(draft=big, status="sealed"), event("sealed"), 1)
        assert caught.value.code == ReasonCode.STORE_WRITE_FAILED
        assert dump(store_root) == before, "every row is equal before and after"

        conn.execute("PRAGMA query_only = OFF")
        conn.execute("PRAGMA max_page_count = 1073741823")
        store.create_order(record(ORDER_B), event())  # the store still works
