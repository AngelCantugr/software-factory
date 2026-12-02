"""The success-measure questions and the history export on the SqliteStore (FR-012, FR-013, SC-007)."""

import io
import json

import pytest

from software_factory.errors import FactoryError, ReasonCode
from software_factory.lifecycle import TRANSITIONS
from software_factory.sqlite_store import SqliteStore
from tests.support.raw_db import (
    delete_approval,
    plant_event,
    set_approval_hash,
    set_request_body,
)
from tests.support.records import HASH, ORDER_A, ORDER_B, dispatch, event, record, seal


@pytest.fixture
def store(store_root):
    with SqliteStore(store_root) as opened:
        yield opened


def make(store, order_id, created_at, repo="repo-a"):
    store.create_order(record(order_id, created_at=created_at, updated_at=created_at, repo=repo), event(at=created_at))


def refused(code, call, *args, **kwargs):
    with pytest.raises(FactoryError) as caught:
        call(*args, **kwargs)
    assert caught.value.code == code


# -- count_created -------------------------------------------------------------------------------


def test_count_created_includes_start(store):
    make(store, ORDER_A, "2026-12-01T00:00:00+00:00")
    assert store.count_created("2026-12-01T00:00:00+00:00", "2026-12-02T00:00:00+00:00") == 1


def test_count_created_excludes_end(store):
    make(store, ORDER_A, "2026-12-02T00:00:00+00:00")
    assert store.count_created("2026-12-01T00:00:00+00:00", "2026-12-02T00:00:00+00:00") == 0
    assert store.count_created("2026-12-01T00:00:00+00:00", "2026-12-02T00:00:00.000001+00:00") == 1


def test_count_created_normalises_offset(store):
    make(store, ORDER_A, "2026-12-01T12:00:00+00:00")
    make(store, ORDER_B, "2026-12-01T13:30:00.123456+02:00")  # 11:30:00.123456 UTC
    assert store.count_created("2026-12-01T14:00:00+02:00", "2026-12-01T15:00:00+02:00") == 1
    assert store.count_created("2026-12-01T11:00:00+00:00", "2026-12-01T12:00:00+00:00") == 1
    assert store.count_created("2026-12-01T06:00:00-05:00", "2026-12-01T08:00:00-05:00") == 2


def test_count_created_by_repo(store):
    make(store, ORDER_A, "2026-12-01T01:00:00+00:00", repo="repo-a")
    make(store, ORDER_B, "2026-12-01T02:00:00+00:00", repo="repo-b")
    start, end = "2026-12-01T00:00:00+00:00", "2026-12-02T00:00:00+00:00"
    assert store.count_created(start, end) == 2
    assert store.count_created(start, end, repo="repo-a") == 1
    assert store.count_created(start, end, repo="nobody") == 0


def test_count_created_empty_cases(store):
    start, end = "2026-12-01T00:00:00+00:00", "2026-12-02T00:00:00+00:00"
    assert store.count_created(start, end) == 0
    make(store, ORDER_A, "2026-12-05T00:00:00+00:00")
    assert store.count_created(start, end) == 0
    assert store.count_created(start, start) == 0


def test_count_created_end_before_start(store):
    refused(ReasonCode.INVALID_FILTER, store.count_created, "2026-12-02T00:00:00+00:00", "2026-12-01T00:00:00+00:00")


@pytest.mark.parametrize(
    "bad", ["2026-12-01", "2026-12-01T00:00:00", "yesterday", "", None, 5, "2026-13-01T00:00:00+00:00"]
)
def test_count_created_non_iso_bound(store, bad):
    good = "2026-12-01T00:00:00+00:00"
    refused(ReasonCode.INVALID_FILTER, store.count_created, bad, good)
    refused(ReasonCode.INVALID_FILTER, store.count_created, good, bad)


@pytest.mark.parametrize("repo", ["", 5, ["repo-a"]])
def test_count_created_empty_repo(store, repo):
    refused(
        ReasonCode.INVALID_FILTER, store.count_created, "2026-12-01T00:00:00+00:00", "2026-12-02T00:00:00+00:00", repo=repo
    )


def test_count_by_status_all_states(store):
    assert store.count_by_status() == dict.fromkeys(TRANSITIONS, 0)
    make(store, ORDER_A, "2026-12-01T00:00:00+00:00")
    seal(store, "ord_00000000000000c3")
    counts = store.count_by_status()
    assert list(counts) == list(TRANSITIONS)
    assert counts["draft"] == 1 and counts["sealed"] == 1 and sum(counts.values()) == 2


# -- audit questions -----------------------------------------------------------------------------


def dispatched(store, order_id):
    seal(store, order_id)
    dispatch(store, order_id)


def test_unapproved_dispatches_clean_store(store):
    assert store.unapproved_dispatches() == []
    dispatched(store, ORDER_A)
    assert store.unapproved_dispatches() == []


def test_unapproved_dispatches_each_plant(store, store_root):
    ids = ["ord_00000000000000d1", "ord_00000000000000d2", "ord_00000000000000d3", ORDER_A]
    for order_id in ids:
        dispatched(store, order_id)
    delete_approval(store_root, ids[0])  # a dispatched event with no approval
    set_approval_hash(store_root, ids[1], "sha256:" + "00" * 32)  # an approval for another hash
    plant_event(  # an event whose hash differs from the sealed one
        store_root, ids[2], version=9, request_hash="sha256:" + "11" * 32, approval_source="operator_signal"
    )
    # ids[2] now has two dispatched events: one matching, one not; the unmatched one is reported.
    assert store.unapproved_dispatches() == sorted(ids[:3])
    assert ids[3] not in store.unapproved_dispatches()


def test_unapproved_dispatches_tolerates_tampered_body(store, store_root):
    dispatched(store, ORDER_A)
    dispatched(store, ORDER_B)
    set_request_body(store_root, ORDER_A, "[1, 2]")
    set_request_body(store_root, ORDER_B, "{not json")
    assert store.unapproved_dispatches() == sorted([ORDER_A, ORDER_B])


def test_repeated_dispatches(store, store_root):
    assert store.repeated_dispatches() == []
    dispatched(store, ORDER_A)
    dispatched(store, ORDER_B)
    assert store.repeated_dispatches() == []
    plant_event(store_root, ORDER_B, version=9, request_hash=HASH, approval_source="operator_signal")
    assert store.repeated_dispatches() == [ORDER_B]


# -- export --------------------------------------------------------------------------------------


def lines(stream):
    return [json.loads(line) for line in stream.getvalue().splitlines()]


def test_export_one_order_matches_read_events(store):
    dispatched(store, ORDER_A)
    out = io.StringIO()
    assert store.export_events(out, ORDER_A) is None
    exported = lines(out)
    assert exported == store.read_events(ORDER_A)
    assert all("recovered" not in e for e in exported)
    assert out.getvalue().endswith("\n") and "\n\n" not in out.getvalue()
    first = out.getvalue().splitlines()[0]
    assert list(json.loads(first)) == [
        "order_id", "seq", "version", "type", "actor", "reason", "from_status", "to_status", "at"
    ], "keys come in the documented order"


def test_export_all_and_empty_store(store):
    empty = io.StringIO()
    store.export_events(empty)
    assert empty.getvalue() == ""
    dispatched(store, ORDER_B)
    dispatched(store, ORDER_A)
    out = io.StringIO()
    store.export_events(out)
    exported = lines(out)
    assert [(e["order_id"], e["seq"]) for e in exported] == sorted((e["order_id"], e["seq"]) for e in exported)
    assert {e["order_id"] for e in exported} == {ORDER_A, ORDER_B} and len(exported) == 6


def test_export_unknown_order_refused(store):
    out = io.StringIO()
    refused(ReasonCode.ORDER_NOT_FOUND, store.export_events, out, "ord_00000000000000ff")
    refused(ReasonCode.ORDER_NOT_FOUND, store.export_events, out, "nonsense")
    assert out.getvalue() == ""
