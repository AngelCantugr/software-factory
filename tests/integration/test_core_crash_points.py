"""SC-001 through the core: killing the process at any store write point of any core operation
leaves every order and its events in step, and never causes a second launch (FR-002, FR-003).

Each case runs one operation in a spawn child whose store fault hook calls ``os._exit`` at the
k-th write point; k runs over every point the operation passes (counted by a dry run on an
identical store). The parent then checks the invariants through a raw connection.
"""

import multiprocessing
import os
import subprocess
import sys

import pytest

from software_factory.core import OrderCore
from software_factory.errors import FactoryError
from software_factory.sqlite_store import SqliteStore
from tests.fakes.runner import FakeRunner
from tests.integration._store_helpers import check_invariants
from tests.unit.test_core_store import FIELDS

CRASH = 77
NOW = "2026-01-01T12:00:00+00:00"
OPERATIONS = [
    "init",
    "create_order",
    "update_draft",
    "seal_order",
    "cancel_order",
    "dispatch",
    "refused_dispatch",
    "resolve",
    "clear_marker",
]


def _dead_pid():
    proc = subprocess.Popen([sys.executable, "-c", "pass"])
    proc.wait()
    return proc.pid


def _prepare(operation, store_root, log_path):
    """Build the state ``operation`` starts from; returns (order_id, request_hash)."""
    if operation in ("init", "create_order"):
        return None, None
    core = OrderCore(store_root, {"stub": FakeRunner(log_path)})
    order_id = core.create_order("model", dict(FIELDS))
    if operation == "update_draft":
        return order_id, None
    if operation == "seal_order":
        return order_id, None
    sealed_hash = core.seal_order("operator", order_id)
    if operation in ("cancel_order", "dispatch", "refused_dispatch"):
        return order_id, sealed_hash
    store = core._store
    record = store.read_order(order_id)
    store.commit(
        order_id,
        {
            **record,
            "status": "launching",
            "approval": {"source": "operator_signal", "request_hash": sealed_hash, "at": NOW},
            "launch_attempt": {"pid": _dead_pid(), "process_token": "tok", "started_at": NOW},
        },
        {
            "type": "dispatched",
            "actor": "operator",
            "reason": None,
            "from_status": "sealed",
            "to_status": "launching",
            "at": NOW,
        },
        record["version"],
    )
    return order_id, sealed_hash


def _run(operation, core, order_id, sealed_hash):
    if operation == "init":
        return
    if operation == "create_order":
        core.create_order("model", dict(FIELDS))
    elif operation == "update_draft":
        core.update_draft("model", order_id, {"intent": "changed"})
    elif operation == "seal_order":
        core.seal_order("operator", order_id)
    elif operation == "cancel_order":
        core.cancel_order("operator", order_id)
    elif operation == "dispatch":
        core.dispatch("operator", order_id, {"request_hash": sealed_hash, "source": "operator_signal"})
    elif operation == "refused_dispatch":
        with pytest.raises(FactoryError):
            core.dispatch("operator", order_id, {"request_hash": "sha256:" + "0" * 64, "source": "operator_signal"})
    elif operation == "resolve":
        core.resolve("core", order_id)
    elif operation == "clear_marker":
        store = core._store
        store.clear_marker(order_id, store.read_order(order_id)["version"])


def _core(store_root, log_path, fault):
    runner = FakeRunner(log_path)
    runner.lookup_returns("handle-found")
    return OrderCore(
        store_root, {"stub": runner}, launch_grace=0, store_options={"fault": fault}
    )


def crash_child(store_root, log_path, operation, order_id, sealed_hash, kill_at):
    """Spawn-child target: run the operation, ending the process at the kill_at-th write point."""
    calls = []

    def fault(name):
        calls.append(name)
        if len(calls) == kill_at:
            os._exit(CRASH)

    _run(operation, _core(store_root, log_path, fault), order_id, sealed_hash)


def _count_points(operation, tmp_path):
    root = tmp_path / "dry"
    log = tmp_path / "dry.jsonl"
    order_id, sealed_hash = _prepare(operation, root, log)
    calls = []
    _run(operation, _core(root, log, calls.append), order_id, sealed_hash)
    return len(calls)


def _launches(log_path):
    try:
        with open(log_path, encoding="utf-8") as handle:
            return sum(1 for line in handle if '"launch"' in line)
    except FileNotFoundError:
        return 0


@pytest.mark.parametrize("operation", OPERATIONS)
def test_kill_at_every_write_point_leaves_the_store_consistent(tmp_path, operation):
    total = _count_points(operation, tmp_path)
    assert total >= 2, f"{operation} passes write points the hook can see"
    for kill_at in range(1, total + 1):
        root = tmp_path / f"run{kill_at}"
        log = tmp_path / f"run{kill_at}.jsonl"
        order_id, sealed_hash = _prepare(operation, root, log)
        # a fresh child core also opens the store, so init points are included in the count
        proc = multiprocessing.get_context("spawn").Process(
            target=crash_child, args=(root, log, operation, order_id, sealed_hash, kill_at)
        )
        proc.start()
        try:
            proc.join(60)
            assert not proc.is_alive(), "crash child did not finish within 60s"
        finally:
            if proc.is_alive():
                proc.kill()
                proc.join()
        assert proc.exitcode == CRASH, (
            f"{operation}: child must reach write point {kill_at} of {total}, exit {proc.exitcode}"
        )
        SqliteStore(root).close()  # the next open finishes an interrupted initialisation
        check_invariants(root)
        assert _launches(log) <= 1, f"{operation}: a crash never causes a second launch"
        if operation == "dispatch" and order_id is not None:
            retry = _core(root, log, lambda name: None)
            try:
                retry.dispatch("operator", order_id, {"request_hash": sealed_hash, "source": "operator_signal"})
            except FactoryError:
                pass  # ALREADY_DISPATCHED once the attempt was consumed
            try:
                retry.resolve("core", order_id)
            except FactoryError:
                pass  # INVALID_TRANSITION when there is nothing to resolve
            assert _launches(log) <= 1, f"{operation}: retry and resolve never launch twice"
        if operation == "dispatch" and order_id is not None:
            with SqliteStore(root) as store:
                after = store.read_order(order_id)["status"]
            assert after in ("sealed", "launching", "running"), (
                f"{operation}: dispatch killed at point {kill_at} leaves {after!r}"
            )
