"""Crash recovery of a claude-local launch through `lookup` (spec FR-008, US3; FR-003, FR-004, SC-001).

Expected values come from the spec, not from the runner:

* SC-001: for 20 orders in fresh stores, 10 of them with the process killed between the launch and
  the commit of its handle, the stand-in records exactly one start per order and every crashed order
  ends `running` with the handle of the session the stand-in started.
* FR-008: `lookup` returns the id of the one session started for the order (whatever its `state`),
  and `None` when there is none; the core then settles the order `running` or `failed`
  (`LAUNCH_NOT_FOUND`). Resolve runs with the injected clock past the 60 s launch grace (001 FR-010).

The kill is a real process end (`os._exit` in a spawn child) right after the real runner's `launch`
returned, so the session exists in the stand-in and the core never stored its handle.
"""

import json
import multiprocessing
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from software_factory.core import OrderCore
from software_factory.errors import FactoryError
from software_factory.sqlite_store import SqliteStore
from tests.integration._claude_local_helpers import (
    BRIEF,
    launch_description,
    make_repo,
    make_wrapper,
    runner_home_kwargs,
    start_calls,
)

KILL_EXIT_CODE = 77
PAST_GRACE = timedelta(seconds=120)  # the core's launch grace is 60 s


def _env(base):
    return {"PATH": os.environ["PATH"], "HOME": str(base), "USER": "tester"}


def _sessions(base):
    return json.loads((base / "stub.log.sessions").read_text())


def dispatch_then_die(
    store_root, runner_root, claude, env, order_id, request_hash, handle_file
):
    """Spawn-child target: dispatch for real, ending the process right after `launch` returned."""
    from software_factory.runners.claude_local import RUNNER_ID, ClaudeLocalRunner

    runner = ClaudeLocalRunner(
        root=runner_root,
        claude=claude,
        env=env,
        **runner_home_kwargs(Path(runner_root).parent),
    )
    real_launch = runner.launch

    def launch_then_die(oid, description):
        handle = real_launch(oid, description)
        Path(handle_file).write_text(handle)
        os._exit(KILL_EXIT_CODE)

    runner.launch = launch_then_die
    core = OrderCore(store_root, {RUNNER_ID: runner})
    core.dispatch("operator", order_id, {"request_hash": request_hash, "source": "operator_signal"})


class _Order:
    """One sealed order in its own store, runner root, repository and stand-in log."""

    def __init__(self, base, index, sha=None):
        from software_factory.runners.claude_local import RUNNER_ID, ClaudeLocalRunner

        base.mkdir()
        self.base = base
        self.repo, real_sha = make_repo(base)
        self.sha = sha or real_sha
        self.claude, self.log, _ = make_wrapper(base)
        self.env = _env(base)
        self.runner_root = base / "runner-root"
        self.store_root = base / "store"
        self.runner = ClaudeLocalRunner(
            root=self.runner_root,
            claude=str(self.claude),
            env=self.env,
            **runner_home_kwargs(base),
        )
        self.skew = timedelta(0)
        self.core = OrderCore(
            self.store_root,
            {RUNNER_ID: self.runner},
            clock=lambda: datetime.now(UTC) + self.skew,
            ids=lambda: f"{index + 1:016x}",
        )
        self.order_id = f"ord_{index + 1:016x}"
        fields = {
            "intent": "Add a health endpoint",
            "brief": BRIEF,
            "repo": self.repo,
            "base_sha": self.sha,
            "runner_id": RUNNER_ID,
            "launch_description": launch_description(
                self.repo, self.sha, self.order_id
            ),
            "deliverable_predicate": {
                "branch": f"factory/{self.order_id}",
                "min_commits_past_base": 1,
                "verify": [{"cmd": "pytest", "expect": "0"}],
                "tasks": ["T1"],
                "pr": "optional",
                "report_path": "report.md",
            },
            "memories": [],
            "conventions": "",
        }
        assert self.core.create_order("model", fields) == self.order_id
        self.request_hash = self.core.seal_order("operator", self.order_id)

    def crash_after_launch(self):
        handle_file = self.base / "crash-handle.txt"
        proc = multiprocessing.get_context("spawn").Process(
            target=dispatch_then_die,
            args=(
                self.store_root,
                self.runner_root,
                str(self.claude),
                self.env,
                self.order_id,
                self.request_hash,
                str(handle_file),
            ),
        )
        proc.start()
        proc.join(60)
        if proc.is_alive():
            proc.kill()
            proc.join()
        assert proc.exitcode == KILL_EXIT_CODE, (
            f"the victim must be killed after the launch with exit {KILL_EXIT_CODE}, got {proc.exitcode}"
        )
        return handle_file.read_text()

    def stored_handle(self):
        with SqliteStore(self.store_root) as store:
            response = store.read_order(self.order_id)["response"]
        return None if response is None else response["handle"]

    def status(self):
        return self.core.get_order("operator", self.order_id)["status"]


def _lookup(order):
    """Run `lookup`; return (result, None) or (None, the exception) so a test asserts on either."""
    from software_factory.runners._proc import RunnerError

    try:
        return order.runner.lookup(order.order_id), None
    except RunnerError as exc:
        return None, exc


def test_crash_between_launch_and_commit_finds_the_session(tmp_path):
    """SC-001, FR-003, FR-008, US3: a killed launch is found again by lookup, never started twice."""
    for index in range(20):
        crashed = index % 2 == 0  # 10 of the 20 orders are killed
        order = _Order(tmp_path / f"order-{index}", index)
        if crashed:
            launched = order.crash_after_launch()
            assert order.status() == "launching", (
                f"order {index}: the killed dispatch must leave the order launching (FR-003)"
            )
            order.skew = PAST_GRACE  # restart with the clock past the launch grace
            result = order.core.resolve("core", order.order_id)
            assert result == "running", (
                f"order {index}: resolve after the kill must find the session and end running, "
                f"got {result!r} (FR-008, SC-001)"
            )
        else:
            assert (
                order.core.dispatch(
                    "operator", order.order_id, {"request_hash": order.request_hash, "source": "operator_signal"}
                )
                == "running"
            )
            launched = _sessions(order.base)[0]["id"]

        printed = [s["id"] for s in _sessions(order.base)]
        assert len(printed) == 1 and launched == printed[0], (
            f"order {index}: the stand-in must have started exactly one session whose id was "
            f"returned by the launch (FR-003): printed {printed}, launched {launched!r}"
        )
        assert order.status() == "running"
        assert order.stored_handle() == printed[0], (
            f"order {index}: the stored handle must be the started session's id {printed[0]!r}, "
            f"got {order.stored_handle()!r} (FR-008, SC-001)"
        )
        assert len(start_calls(order.log)) == 1, (
            f"order {index}: the stand-in must record exactly one start, "
            f"saw {len(start_calls(order.log))} (SC-001)"
        )


def test_late_handle_race_ends_with_the_listed_id(tmp_path):
    """US3 scenario 5, FR-008: a forged late_handle race ends with the stored handle equal to the listed id."""
    order = _Order(tmp_path / "race", 0)
    real_launch = order.runner.launch

    def racing_launch(order_id, description):
        # The race is forged through the store (as 003 FR-008b does): the order moves to running
        # with another handle while the runner call is in flight.
        with SqliteStore(order.store_root) as store:
            current = store.read_order(order_id)
            at = datetime.now(UTC).isoformat()
            event = {
                "version": current["version"],
                "type": "launched",
                "actor": "core",
                "reason": None,
                "from_status": "launching",
                "to_status": "running",
                "at": at,
                "request_hash": None,
                "approval_source": None,
            }
            record = {
                **current,
                "status": "running",
                "response": {"handle": "forged-handle", "launched_at": at},
                "launch_attempt": None,
                "updated_at": at,
            }
            store.commit(order_id, record, event, current["version"])
        return real_launch(order_id, description)

    order.runner.launch = racing_launch

    status = order.core.dispatch(
        "operator", order.order_id, {"request_hash": order.request_hash, "source": "operator_signal"}
    )

    listed = [s["id"] for s in _sessions(order.base)]
    assert len(listed) == 1, (
        f"exactly one session must be listed, saw {listed} (FR-003)"
    )
    assert status == "running" and order.status() == "running", (
        "the order keeps its running status through a late_handle (US3 scenario 5)"
    )
    assert order.stored_handle() == listed[0], (
        f"the stored handle must equal the listed session id {listed[0]!r}, "
        f"got {order.stored_handle()!r} (US3 scenario 5)"
    )
    events = order.core.get_events("operator", order.order_id)
    assert [e["type"] for e in events].count("late_handle") == 1, (
        "the race must be recorded as exactly one late_handle event (US3 scenario 5)"
    )
    found, error = _lookup(order)
    assert error is None and found == listed[0], (
        f"lookup must return the listed session id {listed[0]!r}, the handle the order stores "
        f"(FR-008); got {found!r}, raised {error!r}"
    )


def test_done_session_is_still_found(tmp_path):
    """FR-008: a listed session with `state: done` still yields its id; `state` is not consulted."""
    order = _Order(tmp_path / "done", 0)
    handle = order.runner.launch(
        order.order_id, launch_description(order.repo, order.sha, order.order_id)
    )
    sessions = _sessions(order.base)
    sessions[0]["state"] = "done"
    sessions[0]["status"] = "idle"
    (order.base / "stub.log.sessions").write_text(json.dumps(sessions))

    found, error = _lookup(order)

    assert error is None and found == handle == sessions[0]["id"], (
        f"a session listed with state 'done' must still be found: expected {handle!r}, got {found!r}, raised {error!r} (FR-008)"
    )
    assert len(start_calls(order.log)) == 1, "lookup must start nothing (FR-008)"


def test_absent_base_sha_launch_ends_failed_launch_not_found(tmp_path):
    """US2 scenario 5, FR-004, FR-008: a refused absent base_sha ends failed LAUNCH_NOT_FOUND after the grace."""
    absent = "deadbeef" * 5  # well-formed 40 hex, not in the repository
    order = _Order(tmp_path / "absent", 0, sha=absent)

    with pytest.raises(FactoryError) as refused:
        order.core.dispatch(
            "operator", order.order_id, {"request_hash": order.request_hash, "source": "operator_signal"}
        )
    assert refused.value.code.value == "LAUNCH_OUTCOME_UNKNOWN", (
        "the refused launch must reach the core as an unknown outcome (FR-007, US2 scenario 5)"
    )
    assert order.status() == "launching"
    order.skew = PAST_GRACE

    result = order.core.resolve("core", order.order_id)

    assert result == "failed", (
        f"resolve past the launch grace must fail an order whose launch was refused, got {result!r} "
        "(US2 scenario 5, FR-008)"
    )
    summary = order.core.get_order("operator", order.order_id)
    assert summary["status"] == "failed" and summary["reason"] == "LAUNCH_NOT_FOUND", (
        f"the order must end failed with reason LAUNCH_NOT_FOUND, got {summary} (US2 scenario 5)"
    )
    assert start_calls(order.log) == [], (
        "the stand-in must record 0 starts (FR-004, FR-007)"
    )
    assert not os.path.lexists(order.runner_root / order.order_id / "work"), (
        "no checkout may exist for the refused launch (FR-004)"
    )
