"""The journey harness (tests/support/journey.py) does what contracts/harness-api.md says.

Expected values come from the spec and the contract, never from the harness: file layout from
FR-006/FR-007, event counts from the order lifecycle (create + seal = 2 events), ids and clock from
FR-011, the marker scan from FR-012.
"""

import json
import os
import re
from datetime import UTC, datetime
from pathlib import Path

import pytest

from software_factory.core import OrderCore
from software_factory.errors import FactoryError, ReasonCode
from tests.fakes.runner import FakeRunner
from tests.support import raw_db
from tests.support.journey import Journey

FIELDS = {
    "intent": "Add a health endpoint",
    "brief": "Implement GET /health returning 200.",
    "repo": "example/service",
    "base_sha": "b" * 40,
    "runner_id": "stub",
    "launch_description": {"model": "model-x", "args": ["--fast"]},
    "deliverable_predicate": {
        "branch": "factory/x",
        "min_commits_past_base": 1,
        "verify": [{"cmd": "pytest", "expect": "0"}],
        "tasks": ["T1"],
        "pr": "optional",
        "report_path": "report.md",
    },
    "memories": [],
    "conventions": "",
}
STORE_FILES = {"factory.db", "factory.db-wal", "factory.db-shm"}
MARKER = "SECRET-MARKER-7f3a"


def test_log_is_created_empty_outside_store_root(tmp_path):
    j = Journey(tmp_path)
    j.core()
    root, log = Path(j.root), Path(j.log)

    assert log.exists(), "FR-007: Journey creates the runner log at construction, so a journey that never calls the runner audits clean"
    assert log.stat().st_size == 0, "FR-007: the runner log starts empty"
    assert root not in log.parents, f"FR-006: the runner log {log} must not be inside the store directory {root}"
    assert log.parent != root, "FR-006: the runner log lives in a sibling directory, not the store directory"
    assert log.parent.parent == root.parent, "FR-006: the runner log directory is a sibling of the store directory"
    assert set(os.listdir(root)) <= STORE_FILES, (
        f"FR-006: store directory may hold only {sorted(STORE_FILES)}, found {sorted(os.listdir(root))}"
    )
    assert j.launches("ord_0000000000000001") == 0, "FR-007: an existing empty log counts zero launches"

    log.unlink()
    with pytest.raises((AssertionError, OSError)):  # a missing log is a failure, never 0
        j.launches("ord_0000000000000001")
    j.close()


def test_core_reopens_and_event_count_survives(tmp_path):
    j = Journey(tmp_path)
    first = j.core()
    j.seal(dict(FIELDS))
    closed = []
    original_close = first._store.close

    def spy_close():
        closed.append(True)
        return original_close()

    first._store.close = spy_close
    before = j.events_total()
    assert before == 2, f"FR-009: one created and one sealed event expected before reopen, got {before}"

    second = j.core()

    assert second is not first, "FR-009: core() opens a fresh OrderCore on every call"
    assert closed == [True], "FR-009: core() must close the previous store (core._store.close()) exactly once"
    after = j.events_total()
    assert after == before == 2, (
        f"FR-009: opening a store must not append an event; events before reopen {before}, after {after}"
    )
    j.core()
    assert j.events_total() == 2, "FR-009: a second reopen still leaves the event count unchanged"
    j.close()


def test_real_mode_passes_no_clock_or_ids(tmp_path):
    first = Journey(tmp_path / "a", real=True)
    second = Journey(tmp_path / "b", real=True)
    ids, stamps = [], []
    for j in (first, second):
        order_id, _ = j.seal(dict(FIELDS))
        ids.append(order_id)
        stamps += [datetime.fromisoformat(e["at"]) for e in j.core().get_events("operator", order_id)]
        j.close()

    now = datetime.now(UTC)
    assert ids[0] != ids[1], "FR-011: the real id source gives different ids in two journeys"
    assert all(re.fullmatch(r"ord_[0-9a-f]{16}", i) for i in ids), f"FR-011: ord_ + 16 hex expected, got {ids}"
    assert not any(i.endswith("0000000000000001") for i in ids), (
        "FR-011: real=True must not use the fixed, counting id source"
    )
    assert len(stamps) == 4
    for stamp in stamps:
        assert abs((now - stamp).total_seconds()) < 300, (
            f"FR-011: real=True must use the real clock; event stamped {stamp.isoformat()}, now is {now.isoformat()}"
        )


NON_ASCII_MARKER = "SECRET-M\u00c5RKER-7f3a"  # json.dumps escapes it, so raw text alone misses it in extra


def _seed(j):
    """One sealed order made by the product's own core, independent of the harness under test."""
    core = OrderCore(j.root, {"stub": FakeRunner(j.log)})
    order_id = core.create_order("operator", dict(FIELDS))
    core.seal_order("operator", order_id)
    core._store.close()
    return order_id


def _plant_in_events_reason(j, order_id, marker):
    raw_db.plant_event(j.root, order_id, type="draft_updated", from_status="sealed", to_status="sealed", reason=marker)


def _plant_in_events_extra(j, order_id, marker):
    with raw_db.raw(j.root) as conn:
        (seq,) = conn.execute("SELECT MAX(seq) + 1 FROM events WHERE order_id=?", (order_id,)).fetchone()
        conn.execute(
            "INSERT INTO events (order_id, seq, version, type, actor, at, extra) VALUES (?,?,?,?,?,?,?)",
            (order_id, seq, 1, "late_handle", "core", "2026-01-01T12:00:00+00:00", json.dumps({"note": marker})),
        )


def _plant_in_orders_text(j, order_id, marker):
    # Only the raw database text holds it: no events column and no extra contains the marker.
    with raw_db.raw(j.root) as conn:
        sql = raw_db.drop_trigger(conn, "orders_version_steps")  # the store refuses a bare UPDATE
        conn.execute("UPDATE orders SET reason=? WHERE order_id=?", (marker, order_id))
        conn.execute(sql)


def test_assert_no_marker_scans_every_place(tmp_path):
    clean = Journey(tmp_path / "clean")
    _seed(clean)
    clean.assert_no_marker(MARKER)  # absent everywhere: must pass (FR-012)

    # Each place alone. The non-ASCII marker in extra is stored escaped, so a scanner that reads
    # only the raw text misses it; the orders.reason plant is outside every events column, so a
    # scanner that reads only events (with extra) misses it.
    for name, plant, marker in (
        ("an events column", _plant_in_events_reason, MARKER),
        ("the events extra column", _plant_in_events_extra, NON_ASCII_MARKER),
        ("the raw database text only", _plant_in_orders_text, MARKER),
    ):
        j = Journey(tmp_path / name.replace(" ", "_"))
        order_id = _seed(j)
        plant(j, order_id, marker)
        try:
            j.assert_no_marker(marker)
        except AssertionError:
            continue
        pytest.fail(f"FR-012: marker planted in {name} was not found by assert_no_marker")
    # The audit-output place of FR-012 is not covered here: tests/support/audit.py is not in this slice.


def test_store_connection_is_the_stores_own(tmp_path):
    j = Journey(tmp_path)
    core = j.core()
    j.seal(dict(FIELDS))

    conn = j.store_connection()

    assert conn is core._store._conn(), "FR-006a: store_connection() is the connection the store itself opened"
    assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1, (
        "FR-006a: foreign_keys = ON is set by the store on its own connection; a fresh connection has 0"
    )
    assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal", "FR-006a: the store's journal mode is wal"
    assert conn.execute("PRAGMA synchronous").fetchone()[0] == 2, "FR-006a: the store sets synchronous = FULL (2)"
    j.close()


def test_seal_and_dispatch_helpers(tmp_path):
    j = Journey(tmp_path)
    order_id, request_hash = j.seal(dict(FIELDS))

    assert re.fullmatch(r"ord_[0-9a-f]{16}", order_id), f"FR-001: an order id is returned, got {order_id!r}"
    assert re.fullmatch(r"sha256:[0-9a-f]{64}", request_hash), f"FR-001: a request hash is returned, got {request_hash!r}"
    assert json.loads(raw_db.request_body(j.root, order_id))["request_hash"] == request_hash, (
        "FR-001: the returned hash is the sealed request's own hash"
    )
    core = j.core()
    assert core.get_order("operator", order_id)["status"] == "sealed", "FR-001: seal() leaves the order sealed"
    events = core.get_events("operator", order_id)
    assert [(e["type"], e["actor"]) for e in events] == [("created", "operator"), ("sealed", "operator")], (
        "FR-001: seal() creates and seals as operator"
    )

    wrong = j.dispatch(order_id, "sha256:" + "0" * 64)
    assert isinstance(wrong, FactoryError), "FR-001: a refusal is returned, not raised"
    assert wrong.code == ReasonCode.APPROVAL_REQUIRED, f"FR-001: wrong hash refuses by reason code, got {wrong.code!r}"
    assert j.launches(order_id) == 0, "FR-001: a refused dispatch launches nothing"

    assert j.dispatch(order_id, request_hash) == "running", "FR-001: an approved dispatch returns the status"
    assert j.launches(order_id) == 1, "FR-001: one approved dispatch is one launch"

    again = j.dispatch(order_id, request_hash)
    assert isinstance(again, FactoryError) and again.code == ReasonCode.ALREADY_DISPATCHED, (
        f"FR-001: a second dispatch refuses ALREADY_DISPATCHED, got {again!r}"
    )
    assert j.launches(order_id) == 1, "FR-001: a refused second dispatch launches nothing"
    j.close()


def test_close_then_core_opens_fresh_store(tmp_path):
    j = Journey(tmp_path)
    first = j.core()
    order_id, _ = j.seal(dict(FIELDS))
    assert (Path(j.root) / "factory.db-wal").exists(), "precondition: an open store has a -wal file"

    j.close()

    assert not (Path(j.root) / "factory.db-wal").exists(), (
        "FR-009: close() closes the store (checkpoints and drops -wal) so a reopen starts from a closed store"
    )
    second = j.core()
    assert second is not first, "FR-009: core() after close() opens a fresh OrderCore"
    assert second.get_order("operator", order_id)["status"] == "sealed", (
        "FR-009: the fresh store on the same root still holds the order"
    )
    assert j.events_total() == 2, "FR-009: reopening after close() appends no event"
    j.close()


def test_ids_keep_counting_after_reopen(tmp_path):
    # The core retries a repeated id (up to 8 draws), so a restarted id source hides for a few
    # orders; ten orders, each sealed after a reopen, outlast any such retry.
    j = Journey(tmp_path)
    ids = []
    for _ in range(10):
        order_id, request_hash = j.seal(dict(FIELDS))
        ids.append(order_id)
        assert re.fullmatch(r"sha256:[0-9a-f]{64}", request_hash), "FR-001: every seal after a reopen succeeds"
        j.core()  # reopen between operations (FR-001)

    assert len(set(ids)) == 10, f"FR-001: a reopen must not restart the id source; ids were {ids}"
    j.close()


def test_real_mode_ignores_a_supplied_clock(tmp_path):
    far_past = datetime(2001, 1, 1, tzinfo=UTC)
    j = Journey(tmp_path, real=True)
    core = j.core(clock=lambda: far_past)
    order_id = core.create_order("operator", dict(FIELDS))
    core.seal_order("operator", order_id)

    now = datetime.now(UTC)
    stamps = [datetime.fromisoformat(e["at"]) for e in core.get_events("operator", order_id)]

    assert len(stamps) == 2
    for stamp in stamps:
        assert abs((now - stamp).total_seconds()) < 300, (
            f"FR-011: real=True must use the real clock even if one is supplied; event stamped {stamp.isoformat()}"
        )
    j.close()
