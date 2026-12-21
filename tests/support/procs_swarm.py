"""Swarm, lock-holder and observer targets (spec FR-004, FR-005, FR-008a; research R6).

Every target is a top-level spawn-child function. The swarm targets append one JSON line per call
to ``results_path``; ``observe`` writes one JSON report; ``hold_lock`` writes only its ready file.
"""

import json
import sqlite3
import time
from pathlib import Path

from tests.support import defects

_OBSERVE_PAUSE = 0.01


def _core(root, log):
    defects.apply_from_env()
    from software_factory.core import OrderCore
    from tests.fakes.runner import FakeRunner

    return OrderCore(root, {"stub": FakeRunner(log)})


def _outcome(call):
    """Run ``call``; return its status string, or the refusal's reason code."""
    from software_factory.errors import FactoryError
    from software_factory.lifecycle import TRANSITIONS

    statuses = set(TRANSITIONS).union(*TRANSITIONS.values())
    try:
        result = call()
    except FactoryError as refusal:
        return str(refusal.code.value)
    return result if isinstance(result, str) and result in statuses else "ok"


def _write_line(handle, record):
    handle.write(json.dumps(record) + "\n")
    handle.flush()


def swarm_dispatch(root, log, targets, results_path):
    """Spawn-child target: attempt dispatch on every (order_id, request_hash) target."""
    core = _core(root, log)
    with open(results_path, "a", encoding="utf-8") as out:
        for order_id, request_hash in targets:
            outcome = _outcome(
                lambda o=order_id, h=request_hash: core.dispatch(
                    "operator", o, {"request_hash": h, "source": "operator_signal"}
                )
            )
            _write_line(out, {"order_id": order_id, "outcome": outcome})
    core._store.close()


def _mixed_op(core, op, order_id, request_hash):
    """Run one scripted op; return ``(outcome, request_hash)`` (the hash changes only on seal)."""
    from software_factory.errors import FactoryError
    from tests.support.order_fields import FIELDS

    if op == "create":
        return "ok", request_hash
    if op == "seal":
        try:
            return "ok", core.seal_order("operator", order_id)
        except FactoryError as refusal:
            return str(refusal.code.value), request_hash
    calls = {
        "update": lambda: core.update_draft(
            "operator", order_id, {"intent": FIELDS["intent"] + "!"}
        ),
        "dispatch": lambda: core.dispatch(
            "operator", order_id, {"request_hash": request_hash, "source": "operator_signal"}
        ),
        "cancel": lambda: core.cancel_order("operator", order_id),
        "resolve": lambda: core.resolve("core", order_id),
        "list": lambda: core.list_orders("operator"),
    }
    if op not in calls:
        raise ValueError(f"unknown op {op!r}")
    return _outcome(calls[op]), request_hash


def swarm_mixed(root, log, script, results_path):
    """Spawn-child target: run the per-process operation script for its rounds."""
    from tests.support.order_fields import FIELDS

    core = _core(root, log)
    with open(results_path, "a", encoding="utf-8") as out:
        for round_number in range(script["rounds"]):
            order_id = core.create_order("operator", dict(FIELDS))
            request_hash = None
            for op in script["ops"]:
                outcome, request_hash = _mixed_op(core, op, order_id, request_hash)
                _write_line(
                    out,
                    {
                        "round": round_number,
                        "op": op,
                        "order_id": order_id,
                        "outcome": outcome,
                    },
                )
    core._store.close()


def hold_lock(root, seconds, ready_path):
    """Spawn-child target: BEGIN IMMEDIATE, write ready_path, sleep, ROLLBACK."""
    defects.apply_from_env()
    conn = sqlite3.connect(Path(root) / "factory.db", timeout=30, isolation_level=None)
    try:
        conn.execute("BEGIN IMMEDIATE")
        Path(ready_path).touch()
        time.sleep(seconds)
        conn.execute("ROLLBACK")
    finally:
        conn.close()


def _snapshot(conn):
    """One read transaction over every order and its events; return the mismatched order ids."""
    conn.execute("BEGIN")
    try:
        orders = conn.execute(
            "SELECT order_id, status FROM orders ORDER BY order_id"
        ).fetchall()
        last = dict(
            conn.execute(
                "SELECT e.order_id, e.to_status FROM events e WHERE e.seq = "
                "(SELECT MAX(seq) FROM events WHERE order_id = e.order_id)"
            ).fetchall()
        )
    finally:
        conn.execute("ROLLBACK")
    return [order_id for order_id, status in orders if last.get(order_id) != status]


def observe(root, stop_path, results_path, ready_path=None):
    """Spawn-child target: read-only snapshots until stop_path appears.

    ``ready_path`` (optional) is created after the first snapshot; the report lists every distinct
    total event count a snapshot saw as ``event_counts``."""
    defects.apply_from_env()
    conn = sqlite3.connect(
        f"file:{Path(root) / 'factory.db'}?mode=ro",
        uri=True,
        timeout=30,
        isolation_level=None,
    )
    try:
        mode = conn.execute("PRAGMA journal_mode").fetchone()[0]
        if str(mode).lower() != "wal":
            raise AssertionError(f"observe requires journal mode wal, found {mode!r}")
        snapshots = 0
        mismatches = set()
        event_counts = set()
        while True:
            mismatches.update(_snapshot(conn))
            event_counts.add(conn.execute("SELECT COUNT(*) FROM events").fetchone()[0])
            snapshots += 1
            if ready_path is not None:
                Path(ready_path).touch()
            if Path(stop_path).exists():
                break
            time.sleep(_OBSERVE_PAUSE)
    finally:
        conn.close()
    Path(results_path).write_text(
        json.dumps(
            {
                "snapshots": snapshots,
                "mismatches": sorted(mismatches),
                "event_counts": sorted(event_counts),
            }
        ),
        encoding="utf-8",
    )
