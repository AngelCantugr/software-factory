"""The fake runner keeps a durable call log and can fail, block or die on demand (research R6)."""

import json
import multiprocessing
import threading

import pytest

from tests.fakes.runner import FakeRunner

EXIT_CODE = 23


class _CustomError(Exception):
    pass


def _launch_then_exit(log_path, order_id):
    """Spawn-child target: the fake must record the launch, then os._exit with EXIT_CODE."""
    runner = FakeRunner(log_path)
    runner.exit_after_launch(EXIT_CODE)
    runner.launch(order_id, {"cmd": "x"})


def _records(log_path):
    text = log_path.read_text() if log_path.exists() else ""
    return [json.loads(line) for line in text.splitlines()]


def test_fake_logs_durably_and_switches_work(tmp_path):
    # Plan-sourced (research R6); supports FR-008 (launch counts) and SC-002 (launch log).
    log = tmp_path / "runner.jsonl"
    runner = FakeRunner(log)

    runner.launch("order-a", {"cmd": "x"})
    runner.lookup("order-a")
    runner.lookup("order-a")
    runner.lookup("order-b")

    # Per-order per-method counts, exact.
    assert runner.launch_count("order-a") == 1
    assert runner.lookup_count("order-a") == 2
    assert runner.launch_count("order-b") == 0
    assert runner.lookup_count("order-b") == 1

    # One JSON line per call, in call order, naming order and method.
    records = _records(log)
    assert [(r.get("order_id"), r.get("method")) for r in records] == [
        ("order-a", "launch"),
        ("order-a", "lookup"),
        ("order-a", "lookup"),
        ("order-b", "lookup"),
    ]

    # Counts come from the file, so a fresh instance on the same log sees them.
    again = FakeRunner(log)
    assert again.launch_count("order-a") == 1
    assert again.lookup_count("order-a") == 2

    # Arbitrary exception carrying a marker string; the attempt is still logged.
    marker = "MARKER-7f3a9c"
    failing = FakeRunner(tmp_path / "raise.jsonl")
    failing.raise_on_launch(_CustomError(marker))
    with pytest.raises(_CustomError, match=marker):
        failing.launch("order-r", {})
    assert failing.launch_count("order-r") == 1

    # Block until released.
    blocking = FakeRunner(tmp_path / "block.jsonl")
    blocking.block_launch()
    outcome = []
    worker = threading.Thread(
        target=lambda: outcome.append(blocking.launch("order-k", {})), daemon=True
    )
    worker.start()
    worker.join(timeout=0.3)
    assert worker.is_alive(), "launch must block until release() is called"
    blocking.release()
    worker.join(timeout=10)
    assert not worker.is_alive(), "launch must return after release()"
    assert len(outcome) == 1

    # os._exit after recording a launch, in a spawned child; the log survives the crash.
    exit_log = tmp_path / "exit.jsonl"
    ctx = multiprocessing.get_context("spawn")
    proc = ctx.Process(target=_launch_then_exit, args=(exit_log, "order-x"))
    proc.start()
    proc.join(timeout=30)
    if proc.is_alive():
        proc.kill()
        proc.join()
        pytest.fail("child did not exit within the timeout")
    assert proc.exitcode == EXIT_CODE
    assert [(r.get("order_id"), r.get("method")) for r in _records(exit_log)] == [
        ("order-x", "launch")
    ]
    assert FakeRunner(exit_log).launch_count("order-x") == 1


def test_counts_are_zero_before_any_call(tmp_path):
    log = tmp_path / "none.jsonl"
    fake = FakeRunner(log)

    assert fake.launch_count("x") == 0
    assert fake.lookup_count("x") == 0
    assert not log.exists()
