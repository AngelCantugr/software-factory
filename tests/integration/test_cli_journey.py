"""The `sf` command journeys through the real handlers and the real core (007 FR-004, SC-001).

Seams (plan-sourced, contracts/cli.md): data dir ``$SF_HOME``, password-database home from ``pwd``
(never ``HOME``), ``cli._runners`` replaced by the fake runner, and ``subprocess.run`` answering a
``claude`` argv (the auth probe) without ever starting the real binary.
"""

import json
import os
import subprocess
import sys
from types import SimpleNamespace

import pytest

from software_factory import cli
from software_factory.runners import claude_local_control
from tests.fakes.runner import FakeRunner
from tests.fakes.verifier import PassthroughConfinement
from tests.support.raw_db import raw

ASK = "Bash(sf order dispatch:*)"
RUNNER_ID = "claude@local"


def _git(cwd, *argv):
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com",
        "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.com",
        "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_SYSTEM": "/dev/null",
    }
    subprocess.run(["git", "-c", "commit.gpgsign=false", *argv], cwd=cwd, env=env, check=True, capture_output=True, text=True)


class NoStdin:
    """stdin double that fails the test on any read: sf itself prompts nothing on the Claude Code path."""

    reads = 0

    def isatty(self):
        return False

    def readline(self, *args):
        self.reads += 1
        return ""

    read = readline


@pytest.fixture
def journey(tmp_path, monkeypatch):
    # `cli._core` builds the real confinement, which only macOS has (009 plan, "Testing").
    if sys.platform != "darwin":
        monkeypatch.setattr(cli, "confinement", PassthroughConfinement())
    for name in ("SF_RUNNER_CONTEXT", "SF_RUNNER_ROOT"):
        monkeypatch.delenv(name, raising=False)
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q")
    (repo / "README.md").write_text("hello\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "c")
    home, pw_home = tmp_path / "sfhome", tmp_path / "pwhome"
    runner_dir = home / "runner-home"
    (runner_dir / ".claude").mkdir(parents=True)
    (runner_dir / ".claude" / ".credentials.json").write_text("{}")
    (runner_dir / ".claude" / ".credentials.json").chmod(0o600)
    (pw_home / ".claude").mkdir(parents=True)
    (pw_home / ".claude" / "settings.json").write_text(json.dumps({"permissions": {"ask": [ASK]}}))
    (home / "config.json").write_text(
        json.dumps({"default_model": "model-x", "runner_home": str(runner_dir), "artefact_root": str(home / "artefacts")})
    )
    monkeypatch.setenv("SF_HOME", str(home))
    monkeypatch.setenv("HOME", str(pw_home))
    monkeypatch.setenv("CLAUDECODE", "1")
    monkeypatch.setattr("pwd.getpwuid", lambda uid: SimpleNamespace(pw_dir=str(pw_home), pw_name="sfuser"))
    monkeypatch.chdir(repo)
    log = tmp_path / "runner.jsonl"
    log.touch()
    fake = FakeRunner(log)
    monkeypatch.setattr(cli, "_runners", lambda data_dir, settings: {RUNNER_ID: fake})
    # No ancestor works under the runner root, and the probe answers READY without running `claude`.
    monkeypatch.setattr(claude_local_control, "_parent_pid", lambda pid: None)
    monkeypatch.setattr(claude_local_control, "_proc_directories", lambda: {})
    monkeypatch.setattr(claude_local_control, "_lsof_directories", lambda env: {})
    real_run = subprocess.run

    def run(cmd, *args, **kwargs):
        if isinstance(cmd, (list, tuple)) and cmd and cmd[0] == "claude":
            return subprocess.CompletedProcess(cmd, 0, stdout="READY\n", stderr="")
        return real_run(cmd, *args, **kwargs)

    monkeypatch.setattr(subprocess, "run", run)
    return SimpleNamespace(home=home, fake=fake, log=log)


def _sf(capsys, *argv):
    status = cli.main(list(argv))
    out, err = capsys.readouterr()
    assert "Traceback" not in out + err, "FR-007: no traceback"
    fields = dict(line.split("=", 1) for line in out.splitlines() if "=" in line)
    return status, fields, out


def test_three_commands_one_prompt_to_running(journey, capsys, monkeypatch):
    # FR-004, SC-001; US1 scenario 3 (plan-sourced: contracts/cli.md step 3 and the command table).
    stdin = NoStdin()
    monkeypatch.setattr(sys, "stdin", stdin)

    status, new, text = _sf(capsys, "order", "new", "--intent", "Add health", "--brief", "Do it", "--verify", "pytest", "--report", "report.md")
    assert status == 0 and new.get("status") == "draft", f"SC-001: command 1 (order new) must create a draft; got {text!r}"
    order_id = new["order_id"]
    status, sealed, text = _sf(capsys, "order", "seal", order_id)
    assert status == 0 and sealed.get("status") == "sealed", f"SC-001: command 2 (order seal) must seal; got {text!r}"

    status, dispatched, text = _sf(capsys, "order", "dispatch", order_id)

    assert status == 0, f"SC-001: command 3 (order dispatch) must succeed; got {status}: {text!r}"
    assert dispatched.get("order_id") == order_id, f"FR-004: dispatch prints order_id; got {text!r}"
    assert dispatched.get("status") == "running", f"SC-001: the brief reaches running in three commands; got {text!r}"
    assert dispatched.get("approval_source") == "operator_prompt", f"FR-004: dispatch prints approval_source=operator_prompt; got {text!r}"
    assert stdin.reads == 0, "SC-001: the one Claude Code ask prompt is the only approval; sf reads nothing from stdin"
    assert journey.fake.launch_count(order_id) == 1, "SC-001: the runner is launched exactly once"
    with raw(journey.home) as conn:
        approvals = conn.execute(
            "SELECT type, approval_source FROM events WHERE order_id = ? AND approval_source IS NOT NULL", (order_id,)
        ).fetchall()
        (stored_status,) = conn.execute("SELECT status FROM orders WHERE order_id = ?", (order_id,)).fetchone()
    assert approvals == [("dispatched", "operator_prompt")], (
        f"SC-001: exactly one approval, from the operator prompt, is recorded; got {approvals}"
    )
    assert stored_status == "running", f"SC-001: the stored status is running; got {stored_status}"


# ---------------------------------------------------------------------------------------------------
# `order status`, `order teardown`, `order cancel`, `order list` (007 PR 5).
#
# Plan-sourced anchor: contracts/cli.md lines 5-30 (the command table and the `order status` notes).
# Choices the contract leaves open, fixed here for the GREEN side to meet:
#   * check counts print as `checks_<outcome>=<n>` (one key per outcome that has a row);
#   * the `launching` cancel refusal prints `next=sf order status` (the contract's one fixed
#     space-bearing value, like `next=sf runner setup`);
#   * `order list` prints one line of space-separated `key=value` pairs per order.
# Verified outcomes are produced with the real `LocalGitVerifier` on a real branch, so the CLI is
# free to build its own verifier; the tests only name the behaviour.
# ---------------------------------------------------------------------------------------------------
import threading
from collections import Counter
from datetime import UTC, datetime, timedelta
from pathlib import Path

from software_factory.core import OrderCore
from software_factory.errors import FactoryError, ReasonCode
from software_factory.runner import Outputs, Poll, RunnerRefused
from software_factory.verifiers.local_git import LocalGitVerifier
from tests.support.audit import assert_clean


def _new(capsys, verify="true", seal=True):
    status, fields, text = _sf(capsys, "order", "new", "--intent", "Add health", "--brief", "Do it", "--verify", verify, "--report", "report.md")
    assert status == 0, f"setup: order new failed: {text!r}"
    order_id = fields["order_id"]
    if seal:
        status, _, text = _sf(capsys, "order", "seal", order_id)
        assert status == 0, f"setup: order seal failed: {text!r}"
    return order_id


def _new_deliverable(capsys, journey, verify):
    """A sealed order placed with `--report report.md`, so its predicate can reach `delivered`."""
    return _new(capsys, verify)


def _dispatched(capsys, journey, verify="true", deliverable=False):
    order_id = _new_deliverable(capsys, journey, verify) if deliverable else _new(capsys, verify)
    status, fields, text = _sf(capsys, "order", "dispatch", order_id)
    assert status == 0 and fields.get("status") == "running", f"setup: order dispatch must reach running: {text!r}"
    return order_id


def _launching(capsys, journey):
    """A launched-but-unrecorded order: the runner raised, so the core left it `launching`."""
    order_id = _new(capsys)
    journey.fake.raise_on_launch(RuntimeError("runner went away"))
    status, _, text = _sf(capsys, "order", "dispatch", order_id)
    journey.fake.raise_on_launch(None)
    assert status == 2, f"setup: an unknown launch outcome exits 2: {text!r}"
    return order_id


def _finish_run(journey, order_id):
    """Script the fake so the run is finished and its branch holds one commit past the base."""
    repo = Path.cwd()
    _git(repo, "checkout", "-q", "-b", f"factory/{order_id}")
    (repo / "report.md").write_text("done\n")
    _git(repo, "add", "report.md")
    _git(repo, "commit", "-q", "-m", "work")
    _git(repo, "checkout", "-q", "-")
    journey.fake.poll_returns(Poll("finished", None))
    journey.fake.collect_returns(Outputs(f"factory/{order_id}", str(repo)))


def _test_core(journey):
    """A core on the CLI's store with a real verifier, used only to put orders in a state."""
    verifier = LocalGitVerifier(
        root=journey.home.parent / "verify-root",
        runner_home=journey.home / "runner-home",
        confinement=PassthroughConfinement(),
    )
    return OrderCore(journey.home, {RUNNER_ID: journey.fake}, verifier=verifier)


def _verified(capsys, journey, verify="true"):
    """A `delivered` (verify `true`) or `partial` (verify `false`) order, not yet released."""
    order_id = _dispatched(capsys, journey, verify, deliverable=True)
    _finish_run(journey, order_id)
    core = _test_core(journey)
    core.observe_order("core", order_id)
    core.verify_order("core", order_id)
    return order_id


def _calls(journey, order_id):
    lines = [json.loads(line) for line in journey.log.read_text().splitlines() if line.strip()]
    return Counter(r["method"] for r in lines if r["order_id"] == order_id)


def _method_sequence(journey, order_id):
    lines = [json.loads(line) for line in journey.log.read_text().splitlines() if line.strip()]
    return [r["method"] for r in lines if r["order_id"] == order_id]


def _events(journey, order_id):
    with raw(journey.home) as conn:
        return conn.execute("SELECT type, at FROM events WHERE order_id = ? ORDER BY seq", (order_id,)).fetchall()


def _stored_status(journey, order_id):
    with raw(journey.home) as conn:
        return conn.execute("SELECT status FROM orders WHERE order_id = ?", (order_id,)).fetchone()[0]


def _build_draft(capsys, journey):
    return _new(capsys, seal=False)


def _build_sealed(capsys, journey):
    return _new(capsys)


def _build_launching(capsys, journey):
    order_id = _launching(capsys, journey)
    journey.fake.lookup_returns({"order_id": order_id})
    return order_id


def _build_running(capsys, journey):
    order_id = _dispatched(capsys, journey)
    journey.fake.poll_returns(Poll("running", None))
    return order_id


def _build_finished(capsys, journey):
    order_id = _dispatched(capsys, journey, deliverable=True)
    _finish_run(journey, order_id)
    return order_id


def _build_finished_failing_check(capsys, journey):
    order_id = _dispatched(capsys, journey, verify="false", deliverable=True)
    _finish_run(journey, order_id)
    return order_id


def _build_run_failed(capsys, journey):
    order_id = _dispatched(capsys, journey)
    journey.fake.poll_returns(Poll("failed", None))
    return order_id


def _build_cancelled_unreleased(capsys, journey):
    order_id = _dispatched(capsys, journey)
    journey.fake.raise_on_save_transcripts(RuntimeError("disk full"))
    with pytest.raises(FactoryError) as refused:
        _test_core(journey).cancel_order("operator", order_id)
    assert refused.value.code == ReasonCode.TRANSCRIPT_NOT_SAVED, "setup: the cancel commits, its teardown is refused"
    assert _stored_status(journey, order_id) == "cancelled", "setup: cancelled and not released"
    return order_id


def _build_cancelled_released(capsys, journey):
    order_id = _dispatched(capsys, journey)
    _test_core(journey).cancel_order("operator", order_id)
    assert "released" in {t for t, _ in _events(journey, order_id)}, "setup: the cancelled order is released"
    return order_id


# (builder, status printed, runner calls the one status call makes, teardown field, checks printed)
STATUS_CASES = {
    "draft": (_build_draft, "draft", {}, None, False),
    "sealed": (_build_sealed, "sealed", {}, None, False),
    "released": (_build_cancelled_released, "cancelled", {}, None, False),
    "launching": (_build_launching, "running", {"lookup": 1}, None, False),
    "running": (_build_running, "running", {"poll": 1, "release": 0}, None, False),
    "delivered": (_build_finished, "delivered", {"poll": 1, "cancel": 0, "save_transcripts": 1, "release": 1}, "done", True),
    "partial": (_build_finished_failing_check, "partial", {"poll": 1, "cancel": 0, "save_transcripts": 1, "release": 1}, "done", True),
    "failed": (_build_run_failed, "failed", {"poll": 1, "cancel": 1, "save_transcripts": 1, "release": 1}, "done", False),
    "cancelled": (_build_cancelled_unreleased, "cancelled", {"save_transcripts": 1, "release": 1}, "done", False),
}


@pytest.mark.parametrize("case", list(STATUS_CASES))
def test_status_drives_the_core_by_state(case, journey, capsys):
    # FR-005, SC-004; US1 scenarios 4 and 7 (plan-sourced: contracts/cli.md `order status` row).
    build, want_status, want_calls, want_teardown, want_checks = STATUS_CASES[case]
    order_id = build(capsys, journey)
    before = _calls(journey, order_id)

    status, fields, text = _sf(capsys, "order", "status", order_id)

    delta = Counter(_calls(journey, order_id))
    delta.subtract(before)
    assert status == 0, f"FR-005: `order status` on a {case} order exits 0; got {status}: {text!r}"
    assert fields.get("order_id") == order_id, f"FR-005: prints order_id; got {text!r}"
    assert fields.get("status") == want_status, f"FR-005: a {case} order prints status={want_status}; got {text!r}"
    last_type, last_at = _events(journey, order_id)[-1]
    assert fields.get("last_event") == last_type, f"FR-005: last_event is the order's last event ({last_type}); got {text!r}"
    assert fields.get("last_event_at") == last_at, f"FR-005: last_event_at is that event's time ({last_at}); got {text!r}"
    assert delta["launch"] == 0, "FR-005: status never launches"
    for method, count in want_calls.items():
        assert delta[method] == count, f"FR-005/SC-004: a {case} order makes {count} {method} call(s); made {delta[method]}"
    if not want_calls:
        assert sum(delta.values()) == 0, f"FR-005/SC-004: a {case} order makes no runner call; made {dict(delta)}"
    if want_teardown is not None:
        assert fields.get("teardown") == want_teardown, f"SC-004: a {case} order is torn down (teardown=done); got {text!r}"
        assert "released" in {t for t, _ in _events(journey, order_id)}, "SC-004: the teardown records released"
    if want_checks:
        with raw(journey.home) as conn:
            rows = conn.execute(
                "SELECT outcome, COUNT(*) FROM verification_checks WHERE order_id = ? GROUP BY outcome", (order_id,)
            ).fetchall()
        assert rows, "setup: a verified order has check rows"
        for outcome, count in rows:
            assert fields.get(f"checks_{outcome}") == str(count), (
                f"FR-005: prints checks_{outcome}={count} once verified; got {text!r}"
            )


@pytest.mark.parametrize("polled", ["running", "waiting", "unknown"])
def test_status_prints_what_the_run_is_doing(polled, journey, capsys):
    # FR-005 (A-005): a run waiting for an answer nobody can give must not look like a working one.
    order_id = _dispatched(capsys, journey)
    journey.fake.poll_returns(Poll(polled, None))

    status, fields, text = _sf(capsys, "order", "status", order_id)

    assert status == 0 and fields.get("status") == "running", f"FR-005: the order stays running; got {text!r}"
    assert fields.get("run") == polled, f"FR-005: prints run={polled}; got {text!r}"


def test_status_prints_no_run_once_the_order_ended(journey, capsys):
    status, fields, text = _sf(capsys, "order", "status", _build_finished(capsys, journey))
    assert status == 0 and fields.get("status") == "delivered", f"setup: got {text!r}"
    assert "run" not in fields, f"FR-005: only a running order prints run; got {text!r}"


class _RoutedStdout:
    """sys.stdout stand-in that keeps each thread's output apart."""

    def __init__(self, fallback):
        self.fallback = fallback
        self.local = threading.local()

    def write(self, text):
        return getattr(self.local, "buffer", self.fallback).write(text)

    def flush(self):
        pass


def test_two_status_calls_at_once(journey, capsys, monkeypatch):
    # FR-005; edge case "two status commands at once" (plan-sourced: contracts/cli.md `order status`).
    order_id = _build_finished(capsys, journey)
    fake = journey.fake
    original_poll, barrier, lock, arrivals = fake.poll, threading.Barrier(2), threading.Lock(), []

    def poll(order, handle):
        with lock:
            arrivals.append(order)
            waits = len(arrivals) <= 2
        if waits:
            try:
                barrier.wait(timeout=10)
            except threading.BrokenBarrierError:
                pass
        return original_poll(order, handle)

    monkeypatch.setattr(fake, "poll", poll)
    import io

    routed = _RoutedStdout(sys.stdout)
    monkeypatch.setattr(sys, "stdout", routed)
    results, errors = [], []

    def call():
        routed.local.buffer = io.StringIO()
        try:
            code = cli.main(["order", "status", order_id])
        except BaseException as exc:  # noqa: BLE001 - reported below
            errors.append(exc)
            return
        results.append((code, routed.local.buffer.getvalue()))

    threads = [threading.Thread(target=call) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(60)
    monkeypatch.undo()

    assert not errors, f"FR-005: neither concurrent call may raise; got {errors!r}"
    assert len(results) == 2, "FR-005: both calls finish"
    assert not barrier.broken and len(arrivals) >= 2, "FR-005: both calls observe the run at the same time"
    for code, out in results:
        printed = dict(line.split("=", 1) for line in out.splitlines() if "=" in line)
        assert code == 0, f"FR-005: each call exits 0; got {code}: {out!r}"
        assert printed.get("status") in ("running", "delivered"), (
            f"FR-005: each call prints a status the order held; got {out!r}"
        )
    types = [t for t, _ in _events(journey, order_id)]
    for once in ("created", "sealed", "dispatched", "launched", "run_finished", "delivered", "released"):
        assert types.count(once) == 1, f"FR-005: one {once} event, none duplicated; got {types}"
    with raw(journey.home) as conn:
        seqs = [s for (s,) in conn.execute("SELECT seq FROM events WHERE order_id = ? ORDER BY seq", (order_id,))]
    assert seqs == list(range(1, len(types) + 1)), f"FR-005: event sequence is gapless and unique; got {seqs}"
    assert _stored_status(journey, order_id) == "delivered", "FR-005: the one observation committed and verified"
    assert_clean(journey.home, journey.log)


def test_status_teardown_refusal_next_and_na(journey, capsys):
    # FR-005; edge case "credentials file missing at launch" (plan-sourced: contracts/cli.md lines 19-22).
    # A teardown refusal prints teardown=refused:<code> with the status, exit 2.
    order_id = _build_run_failed(capsys, journey)
    journey.fake.raise_on_save_transcripts(RuntimeError("disk full"))
    status, fields, text = _sf(capsys, "order", "status", order_id)
    assert status == 2, f"FR-005: a teardown refusal exits 2; got {status}: {text!r}"
    assert fields.get("status") == "failed", f"FR-005: the refusal is printed alongside the status; got {text!r}"
    assert fields.get("teardown") == "refused:TRANSCRIPT_NOT_SAVED", f"FR-005: teardown=refused:<code>; got {text!r}"
    assert "next" not in fields, f"contracts/cli.md: `next` only for the three runner-setup reasons; got {text!r}"
    assert journey.fake.release_count(order_id) == 0, "FR-005: a refused teardown releases nothing"

    # A failed order with no handle and a runner-setup reason prints next=sf runner setup and teardown=n/a.
    for code in ("RUNNER_HOME_UNSET", "RUNNER_HOME_UNSAFE", "RUNNER_AUTH_MISSING"):
        refused_id = _new(capsys)
        journey.fake.raise_on_launch(RunnerRefused(code))
        _sf(capsys, "order", "dispatch", refused_id)
        journey.fake.raise_on_launch(None)
        assert _stored_status(journey, refused_id) == "failed", f"setup: a launch refused {code} fails the order"
        before = _calls(journey, refused_id)
        status, fields, text = _sf(capsys, "order", "status", refused_id)
        assert status == 0, f"FR-005: {code} order status exits 0; got {status}: {text!r}"
        assert fields.get("status") == "failed", f"FR-005: prints status=failed; got {text!r}"
        assert fields.get("next") == "sf runner setup", f"contracts/cli.md: {code} prints next=sf runner setup; got {text!r}"
        assert fields.get("teardown") == "n/a", f"contracts/cli.md: no handle prints teardown=n/a; got {text!r}"
        assert _calls(journey, refused_id) == before, f"contracts/cli.md: {code} order calls no runner (no teardown)"

    # A failed order with no handle and another reason: teardown=n/a, no next, no teardown call.
    lost_id = _launching(capsys, journey)
    status, fields, text = _sf(capsys, "order", "status", lost_id)
    assert status == 0 and fields.get("status") == "failed", f"setup: an unfindable launch fails the order: {text!r}"
    assert fields.get("teardown") == "n/a", f"contracts/cli.md: no handle prints teardown=n/a; got {text!r}"
    assert "next" not in fields, f"contracts/cli.md: LAUNCH_NOT_FOUND has no next; got {text!r}"
    calls = _calls(journey, lost_id)
    assert not (calls["cancel"] or calls["save_transcripts"] or calls["release"]), "contracts/cli.md: no teardown call"


def test_teardown_command_retries(journey, capsys):
    # FR-005a (plan-sourced: contracts/cli.md `order teardown` row).
    order_id = _dispatched(capsys, journey)
    journey.fake.poll_returns(Poll("failed", None))
    _test_core(journey).observe_order("core", order_id)
    assert _stored_status(journey, order_id) == "failed", "setup: the run failed, nothing released yet"

    journey.fake.raise_on_save_transcripts(RuntimeError("disk full"))
    status, fields, text = _sf(capsys, "order", "teardown", order_id)
    assert status == 2, f"FR-005a: a teardown that still fails exits 2; got {status}: {text!r}"
    assert fields.get("code") == "TRANSCRIPT_NOT_SAVED", f"FR-005a: prints the refusal code; got {text!r}"
    assert journey.fake.release_count(order_id) == 0, "FR-005a: nothing released while the save fails"

    status, fields, text = _sf(capsys, "order", "teardown", order_id)
    assert status == 0, f"FR-005a: the retry succeeds once the fake is re-scripted; got {status}: {text!r}"
    assert fields.get("order_id") == order_id and fields.get("status") == "failed", f"FR-005a: prints order_id and status; got {text!r}"
    assert journey.fake.release_count(order_id) == 1, "FR-005a: the retry releases the session"
    assert "released" in {t for t, _ in _events(journey, order_id)}, "FR-005a: released is recorded"


def test_cancel_outcomes(journey, capsys):
    # FR-005b; US1 scenarios 8 and 10 (plan-sourced: contracts/cli.md `order cancel` row).
    sealed_id = _new(capsys)
    status, fields, text = _sf(capsys, "order", "cancel", sealed_id)
    assert status == 0, f"FR-005b: cancelling a sealed order exits 0; got {status}: {text!r}"
    assert fields.get("order_id") == sealed_id and fields.get("status") == "cancelled", f"FR-005b: prints order_id and cancelled; got {text!r}"
    assert _stored_status(journey, sealed_id) == "cancelled", "FR-005b: the sealed order is cancelled"
    assert sum(_calls(journey, sealed_id).values()) == 0, "FR-005b: a sealed order has no session to touch"

    running_id = _dispatched(capsys, journey)
    status, fields, text = _sf(capsys, "order", "cancel", running_id)
    assert status == 0, f"FR-005b: cancelling a running order exits 0; got {status}: {text!r}"
    assert fields.get("order_id") == running_id and fields.get("status") == "cancelled", f"FR-005b: prints order_id and cancelled; got {text!r}"
    teardown = [m for m in _method_sequence(journey, running_id) if m in ("cancel", "save_transcripts", "release")]
    assert teardown == ["cancel", "save_transcripts", "release"], (
        f"US1 scenario 8: stopped, transcripts saved, then released; got {teardown}"
    )
    assert _stored_status(journey, running_id) == "cancelled", "FR-005b: the running order is cancelled"
    assert "released" in {t for t, _ in _events(journey, running_id)}, "US1 scenario 8: released is recorded"

    # Refused: delivered (no cancel edge) and launching (settle with `order status` first); nothing changes.
    for label, build in (("delivered", lambda: _verified(capsys, journey)), ("launching", lambda: _launching(capsys, journey))):
        order_id = build()
        assert _stored_status(journey, order_id) == label, f"setup: the order is {label}"
        with raw(journey.home) as conn:
            rows_before = {
                t: conn.execute(f"SELECT * FROM {t} WHERE order_id = ? ORDER BY 1, 2", (order_id,)).fetchall()
                for t in ("orders", "events", "approvals", "responses")
            }
        calls_before = _calls(journey, order_id)
        status, fields, text = _sf(capsys, "order", "cancel", order_id)
        assert status == 2, f"FR-005b: cancelling a {label} order exits 2; got {status}: {text!r}"
        assert fields.get("code") == "INVALID_TRANSITION", f"FR-005b: {label} is refused INVALID_TRANSITION; got {text!r}"
        with raw(journey.home) as conn:
            rows_after = {
                t: conn.execute(f"SELECT * FROM {t} WHERE order_id = ? ORDER BY 1, 2", (order_id,)).fetchall()
                for t in ("orders", "events", "approvals", "responses")
            }
        assert rows_after == rows_before, f"FR-005b: a refused cancel of a {label} order changes nothing"
        assert _calls(journey, order_id) == calls_before, f"FR-005b: a refused cancel of a {label} order calls no runner"
        if label == "launching":
            assert fields.get("next") == "sf order status", f"US1 scenario 10: a launching refusal says `order status` settles it first; got {text!r}"
        else:
            assert "next" not in fields, f"US1 scenario 10: only a launching refusal points at `order status`; got {text!r}"

    # The cancel commits, then the teardown fails: that code, status=cancelled, exit 2.
    failing_id = _dispatched(capsys, journey)
    journey.fake.raise_on_save_transcripts(RuntimeError("disk full"))
    status, fields, text = _sf(capsys, "order", "cancel", failing_id)
    assert status == 2, f"FR-005b: a teardown failure after the cancel exits 2; got {status}: {text!r}"
    assert fields.get("code") == "TRANSCRIPT_NOT_SAVED", f"FR-005b: prints the teardown code; got {text!r}"
    assert fields.get("status") == "cancelled", f"FR-005b: prints status=cancelled beside the code; got {text!r}"
    assert fields.get("order_id") == failing_id, f"FR-005b: prints order_id; got {text!r}"
    assert _stored_status(journey, failing_id) == "cancelled", "FR-005b: the cancel stays committed"


def test_list_filters_and_empty(journey, capsys, monkeypatch, tmp_path):
    # FR-005c; US1 scenario 9 (plan-sourced: contracts/cli.md `order list` row).
    status, _, text = _sf(capsys, "order", "list")
    assert (status, text) == (0, ""), f"FR-005c: an empty store prints nothing and exits 0; got {status}: {text!r}"

    repo_one = Path.cwd()
    repo_two = tmp_path / "repo2"
    repo_two.mkdir()
    _git(repo_two, "init", "-q")
    (repo_two / "README.md").write_text("two\n")
    _git(repo_two, "add", "-A")
    _git(repo_two, "commit", "-q", "-m", "c")
    base = datetime(2026, 3, 1, 12, 0, tzinfo=UTC)
    now = [base]
    monkeypatch.setattr(cli, "CLOCK", lambda: now[0])

    order_a = _new(capsys)  # repo one, sealed, oldest
    now[0] = base + timedelta(hours=1)
    monkeypatch.chdir(repo_two)
    order_b = _new(capsys, seal=False)  # repo two, draft
    now[0] = base + timedelta(hours=2)
    monkeypatch.chdir(repo_one)
    order_c = _new(capsys, seal=False)  # repo one, draft, newest by updated_at
    now[0] = base + timedelta(hours=3)
    _sf(capsys, "order", "dispatch", order_b)  # refused NOT_SEALED: an event-only append to B
    types_b = [t for t, _ in _events(journey, order_b)]
    assert types_b[-1] == "dispatch_refused", f"setup: B's last event is the event-only audit append; got {types_b}"

    with raw(journey.home) as conn:
        stored = {
            oid: (repo, st, updated)
            for oid, repo, st, updated in conn.execute("SELECT order_id, repo, status, updated_at FROM orders")
        }
    assert stored[order_b][2] < stored[order_c][2], "setup: updated_at alone would put C before B"

    def listing(*extra):
        status, _, text = _sf(capsys, "order", "list", *extra)
        assert status == 0, f"FR-005c: `order list {extra}` exits 0; got {status}: {text!r}"
        lines = [line for line in text.splitlines() if line.strip()]
        return [dict(token.split("=", 1) for token in line.split()) for line in lines]

    rows = listing()
    assert [r.get("order_id") for r in rows] == [order_b, order_c, order_a], (
        f"FR-005c: one line per order, newest last event first (B's event-only append is newest); got {rows}"
    )
    for row in rows:
        repo, st, _ = stored[row["order_id"]]
        assert row.get("repo") == repo and row.get("status") == st, f"FR-005c: repo and status of {row['order_id']}; got {row}"
        assert row.get("last_event_at") == _events(journey, row["order_id"])[-1][1], (
            f"FR-005c: last_event_at is the last event's time, not updated_at; got {row}"
        )
    repo_a = stored[order_a][0]
    assert [r["order_id"] for r in listing("--repo", repo_a)] == [order_c, order_a], "FR-005c: --repo filters, newest first"
    assert [r["order_id"] for r in listing("--status", "draft")] == [order_b, order_c], "FR-005c: --status filters, newest first"
    assert [r["order_id"] for r in listing("--repo", repo_a, "--status", "draft")] == [order_c], "FR-005c: both filters combine"
    status, _, text = _sf(capsys, "order", "list", "--status", "cancelled")
    assert (status, text) == (0, ""), f"FR-005c: an empty result prints nothing and exits 0; got {status}: {text!r}"


@pytest.mark.parametrize("code", ["STORE_BUSY", "VERIFY_IN_PROGRESS"])
def test_status_verify_refusals(code, journey, capsys, monkeypatch):
    # FR-005; edge case "two status commands at once" (tasks.md T141/T143 rows; plan-sourced seam:
    # the core's verify_order refusal, patched). A busy or in-progress verify is another caller's work:
    # status re-reads and prints the current status, exit 0. Any other verify refusal is printed, exit 2.
    order_id = _build_finished(capsys, journey)

    def refuse(self, actor, order):
        raise FactoryError(ReasonCode[code])

    monkeypatch.setattr(OrderCore, "verify_order", refuse)
    status, fields, text = _sf(capsys, "order", "status", order_id)
    assert status == 0, f"FR-005: a {code} verify refusal re-reads the order and exits 0; got {status}: {text!r}"
    assert fields.get("order_id") == order_id and fields.get("status") == "running", (
        f"FR-005: prints the current status (still running, run finished, verdict not stored); got {text!r}"
    )
    assert "code" not in fields, f"FR-005: {code} is not printed as a refusal; got {text!r}"
    assert _stored_status(journey, order_id) == "running", "FR-005: nothing was verified"


def test_status_other_verify_refusal_is_printed(journey, capsys, monkeypatch):
    # FR-005 (contracts/cli.md line 12): a verify refusal other than busy/in-progress is a refusal, exit 2.
    order_id = _build_finished(capsys, journey)

    def refuse(self, actor, order):
        raise FactoryError(ReasonCode.HASH_MISMATCH)

    monkeypatch.setattr(OrderCore, "verify_order", refuse)
    status, fields, text = _sf(capsys, "order", "status", order_id)
    assert status == 2, f"FR-005: another verify refusal exits 2; got {status}: {text!r}"
    assert fields.get("code") == "HASH_MISMATCH", f"FR-005: prints the refusal code; got {text!r}"


@pytest.mark.parametrize("setup_code", ["RUNNER_HOME_UNSET", "RUNNER_HOME_UNSAFE", "RUNNER_AUTH_MISSING"])
def test_status_next_only_for_failed_orders(setup_code, journey, capsys):
    # FR-005 (contracts/cli.md lines 19-20): `next=sf runner setup` is for a `failed` order only.
    order_id = _build_running(capsys, journey)
    with raw(journey.home) as conn:
        conn.execute("UPDATE orders SET reason = ?, version = version + 1 WHERE order_id = ?", (setup_code, order_id))
    status, fields, text = _sf(capsys, "order", "status", order_id)
    assert status == 0 and fields.get("status") == "running", f"setup: a running order; got {text!r}"
    assert "next" not in fields, f"FR-005: a non-failed order never prints next, whatever its reason; got {text!r}"


# ---------------------------------------------------------------------------------------------------
# `--allow-path` on `order new` and the `allow_paths` output of `order new` and `order seal` (008).
# Expected escapes are written by hand: every byte outside [A-Za-z0-9._/@+-] prints as \xNN (FR-012).
# ---------------------------------------------------------------------------------------------------

ORDER_NEW = ("order", "new", "--intent", "Add health", "--brief", "Do it", "--verify", "true", "--report", "report.md")


def _allow_args(*entries):
    return [token for entry in entries for token in ("--allow-path", entry)]


def _stored_draft(journey, order_id):
    with raw(journey.home) as conn:
        return json.loads(conn.execute("SELECT draft FROM orders WHERE order_id = ?", (order_id,)).fetchone()[0])


def _store_counts(journey):
    with raw(journey.home) as conn:
        return tuple(conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] for table in ("orders", "events"))


def test_order_new_stores_and_prints_allow_paths(journey, capsys):
    # FR-010, FR-011: the values go into the predicate raw, in the given order, and are listed escaped and uncut.
    long_entry = "gen/" + "a" * 230
    given = [".github/workflows/ci.yml", "docs/read me.md", long_entry, "[]", "a.txt"]
    printed = [".github/workflows/ci.yml", r"docs/read\x20me.md", long_entry, r"\x5b\x5d", "a.txt"]

    status, fields, text = _sf(capsys, *ORDER_NEW, *_allow_args(*given))

    assert status == 0, f"FR-011: `order new --allow-path` must create the draft; got {status}: {text!r}"
    stored = _stored_draft(journey, fields["order_id"])["deliverable_predicate"].get("allow_paths")
    assert stored == given, f"FR-010: deliverable_predicate.allow_paths must hold the raw values in order; got {stored!r}"
    assert fields.get("allow_paths") == " ".join(printed), (
        f"FR-011: allow_paths= must list each entry escaped, uncut, space separated; got {fields.get('allow_paths')!r}"
    )


def test_order_new_prints_an_empty_allow_list_explicitly(journey, capsys):
    # FR-010, FR-011: without --allow-path the list is empty and is still shown.
    status, fields, text = _sf(capsys, *ORDER_NEW)

    assert status == 0, f"setup: order new failed: {text!r}"
    assert fields.get("allow_paths") == "[]", f"FR-011: an empty list prints allow_paths=[]; got {text!r}"
    stored = _stored_draft(journey, fields["order_id"])["deliverable_predicate"].get("allow_paths", [])
    assert stored == [], f"FR-010: no --allow-path must not allow anything; got {stored!r}"


@pytest.mark.parametrize(
    "given,printed",
    [(["docs/read me.md", "a.txt"], [r"docs/read\x20me.md", "a.txt"]), ([], [])],
    ids=["two-entries", "empty"],
)
def test_order_new_json_gives_allow_paths_as_an_array(given, printed, journey, capsys):
    # FR-011 (contracts/cli.md "How <entries> is printed"): under --json it is an array of the escaped strings.
    status = cli.main([*ORDER_NEW, "--json", *_allow_args(*given)])
    out, err = capsys.readouterr()

    assert status == 0, f"FR-011: `order new --json` with allow paths {given} must succeed; got {status}: {out + err!r}"
    obj = json.loads(out)
    assert obj.get("allow_paths") == printed, f"FR-011: --json allow_paths must be the array {printed}; got {out!r}"


INVALID_ALLOW_PATHS = {
    "empty": [""],
    "dot": ["."],
    "dot-slash": ["./"],
    "leading-dot-slash": ["./src/a.py"],
    "absolute": ["/etc/passwd"],
    "not-utf8": ["src/\udcff"],
    "backslash": ["src\\a.py"],
    "double-slash": ["src//a.py"],
    "newline": ["src/a\nb"],
    "tab": ["src/a\tb"],
    "delete-char": ["src/a\x7fb"],
    "nul": ["src/a\x00b"],
    "dot-component": ["src/./a.py"],
    "dotdot": [".."],
    "dotdot-component": ["src/../a.py"],
    "git-component-first": [".git/config"],
    "git-component-last": ["sub/.git/"],
    "256-bytes": ["a" * 256],
    "256-bytes-in-128-characters": ["\u00e9" * 128],
    "101-entries": [f"f{n}" for n in range(101)],
    "second-of-two": ["ok.txt", "../escape"],
}


@pytest.mark.parametrize("case", list(INVALID_ALLOW_PATHS))
def test_order_new_refuses_an_invalid_allow_path(case, journey, capsys):
    # FR-009, FR-011, SC-004: refused INVALID_FIELD field=allow_paths before any order or event exists.
    _new(capsys, seal=False)  # the store exists and holds one order
    before = _store_counts(journey)

    status, fields, text = _sf(capsys, *ORDER_NEW, *_allow_args(*INVALID_ALLOW_PATHS[case]))

    assert status == 2, f"FR-009: an invalid --allow-path ({case}) must be refused with exit 2; got {status}: {text!r}"
    assert (fields.get("code"), fields.get("field")) == ("INVALID_FIELD", "allow_paths"), (
        f"FR-011: the refusal ({case}) must be INVALID_FIELD naming allow_paths; got {text!r}"
    )
    assert _store_counts(journey) == before, f"SC-004: a refused value ({case}) must create no order and no event"


@pytest.fixture
def tree_at_base(journey):
    """The journey repository with directories, a file and a symlink to a directory committed at HEAD."""
    repo = Path.cwd()
    (repo / "src" / "pkg").mkdir(parents=True)
    (repo / "src" / "pkg" / "mod.py").write_text("x = 1\n")
    (repo / "gone").mkdir()
    (repo / "gone" / "old.txt").write_text("old\n")
    (repo / ".claude").symlink_to("src")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "tree")
    # The working tree now differs from base_sha: `gone` is only in the commit, `later` only on disk.
    (repo / "gone" / "old.txt").unlink()
    (repo / "gone").rmdir()
    (repo / "later").mkdir()
    return repo


@pytest.mark.parametrize(
    "cwd,entry",
    [(".", "src"), (".", "src/pkg"), (".", "gone"), ("src", "src"), ("src", "src/pkg"), ("src", "gone")],
)
def test_order_new_refuses_a_directory_without_a_trailing_slash(cwd, entry, tree_at_base, journey, capsys, monkeypatch):
    # FR-011: an entry naming a directory at base_sha needs the trailing `/`, wherever `sf` runs from.
    _new(capsys, seal=False)
    before = _store_counts(journey)
    monkeypatch.chdir(tree_at_base / cwd)

    status, fields, text = _sf(capsys, *ORDER_NEW, *_allow_args("README.md", entry))

    assert status == 2, (
        f"FR-011: {entry!r} is a directory at base_sha with no trailing '/', run from {cwd!r}: must be refused; "
        f"got {status}: {text!r}"
    )
    assert (fields.get("code"), fields.get("field")) == ("INVALID_FIELD", "allow_paths"), (
        f"FR-011: the refusal must be INVALID_FIELD naming allow_paths; got {text!r}"
    )
    assert _store_counts(journey) == before, "FR-011: the refusal comes before the order is created"


@pytest.mark.parametrize("cwd", [".", "src"])
def test_order_new_accepts_entries_that_are_not_bare_directories(cwd, tree_at_base, journey, capsys, monkeypatch):
    # FR-011: a `dir/` entry, a file, a symlink (even to a directory) and a path that is no directory at
    # base_sha are all accepted. `pkg` is a directory only relative to `src`; `later` only in the working tree.
    entries = ["src/", "src/pkg/mod.py", ".claude", "pkg", "later", "absent/file.txt"]
    monkeypatch.chdir(tree_at_base / cwd)

    status, fields, text = _sf(capsys, *ORDER_NEW, *_allow_args(*entries))

    assert status == 0, f"FR-011: {entries} name no bare directory at base_sha and must be accepted; got {status}: {text!r}"
    stored = _stored_draft(journey, fields["order_id"])["deliverable_predicate"].get("allow_paths")
    assert stored == entries, f"FR-011: the accepted entries must be stored unchanged; got {stored!r}"


def _draft_with_allow_paths(capsys, journey, allow_paths):
    """A draft whose stored predicate holds `allow_paths` (None: no such field), written past `order new`."""
    order_id = _new(capsys, seal=False)
    draft = _stored_draft(journey, order_id)
    predicate = draft["deliverable_predicate"]
    predicate.pop("allow_paths", None)
    if allow_paths is not None:
        predicate["allow_paths"] = allow_paths
    with raw(journey.home) as conn:
        conn.execute("UPDATE orders SET draft = ?, version = version + 1 WHERE order_id = ?", (json.dumps(draft), order_id))
    return order_id


SEALED_LONG = "gen/" + "b" * 230

SEAL_CASES = {
    "entries": (["docs/read me.md", SEALED_LONG, "[]", "src/"], [r"docs/read\x20me.md", SEALED_LONG, r"\x5b\x5d", "src/"]),
    "empty": ([], []),
    "no-field": (None, []),
}


@pytest.mark.parametrize("case", list(SEAL_CASES))
def test_order_seal_prints_the_sealed_allow_paths(case, journey, capsys):
    # FR-011 (contracts/cli.md `order seal`): the sealed list is shown, escaped and uncut, `[]` when empty.
    allow_paths, printed = SEAL_CASES[case]
    order_id = _draft_with_allow_paths(capsys, journey, allow_paths)

    status, fields, text = _sf(capsys, "order", "seal", order_id)

    assert status == 0 and fields.get("status") == "sealed", f"setup: order seal failed: {text!r}"
    expected = " ".join(printed) if printed else "[]"
    assert fields.get("allow_paths") == expected, (
        f"FR-011: `order seal` must print the sealed allow_paths as {expected!r}; got {text!r}"
    )


@pytest.mark.parametrize("case", list(SEAL_CASES))
def test_order_seal_json_gives_allow_paths_as_an_array(case, journey, capsys):
    # FR-011: under --json the sealed list is an array of the escaped strings, empty included.
    allow_paths, printed = SEAL_CASES[case]
    order_id = _draft_with_allow_paths(capsys, journey, allow_paths)

    status = cli.main(["order", "seal", order_id, "--json"])
    out, err = capsys.readouterr()

    assert status == 0, f"setup: order seal --json failed: {out + err!r}"
    obj = json.loads(out)
    assert obj.get("allow_paths") == printed, f"FR-011: --json allow_paths must be the array {printed}; got {out!r}"


# ---------------------------------------------------------------------------------------------------
# The `scope_fail_<i>` and `scope_more` lines of `order status` (008 FR-015, contracts/cli.md).
# Expected lines are written by hand; rows come in the byte order of the raw paths.
# ---------------------------------------------------------------------------------------------------

DELETED_TEST = "tests/test_a.py"


def _finish_touching(journey, order_id, add=(), delete=()):
    """Like ``_finish_run``, with the branch also adding ``add`` and deleting ``delete``."""
    repo = Path.cwd()
    _git(repo, "checkout", "-q", "-b", f"factory/{order_id}")
    for path in ("report.md", *add):
        (repo / path).parent.mkdir(parents=True, exist_ok=True)
        (repo / path).write_text("done\n")
    for path in delete:
        (repo / path).unlink()
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "work")
    _git(repo, "checkout", "-q", "-")
    journey.fake.poll_returns(Poll("finished", None))
    journey.fake.collect_returns(Outputs(f"factory/{order_id}", str(repo)))


def _scope_lines(fields):
    return {key: value for key, value in fields.items() if key.startswith("scope_")}


def _workflows(count):
    return [f".github/workflows/w{number:03}.yml" for number in range(count)]


def _protected(paths):
    return [f"protected_path_changed {path}" for path in paths]


# (added paths, deleted paths, the lines shown, `scope_more`, stored `scope` rows)
SCOPE_LINE_CASES = {
    "both-reasons-escaped": (
        [".github/workflows/a b.yml"],
        [DELETED_TEST],
        [r"protected_path_changed .github/workflows/a\x20b.yml", "test_removed tests/test_a.py"],
        None,
        2,
    ),
    "ten": (_workflows(10), [], _protected(_workflows(10)), None, 10),
    "eleven": (_workflows(11), [], _protected(_workflows(10)), "+1 more", 11),
    # Past the 100 stored rows, N counts from `found`, not from the rows.
    "past-the-row-cap": (_workflows(120), [], _protected(_workflows(10)), "+110 more", 100),
}


@pytest.mark.parametrize("case", list(SCOPE_LINE_CASES))
def test_status_names_the_offending_paths_of_a_partial_order(case, journey, capsys):
    # FR-015, SC-007 (contracts/cli.md `sf order status ID`).
    added, deleted, shown, more, stored_rows = SCOPE_LINE_CASES[case]
    repo = Path.cwd()
    (repo / "tests").mkdir()
    (repo / DELETED_TEST).write_text("def test_a():\n    pass\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "a test at base")
    order_id = _dispatched(capsys, journey, deliverable=True)
    _finish_touching(journey, order_id, added, deleted)
    want = {f"scope_fail_{number}": line for number, line in enumerate(shown, start=1)}
    if more is not None:
        want["scope_more"] = more

    status, fields, text = _sf(capsys, "order", "status", order_id)

    assert status == 0 and fields.get("status") == "partial", f"setup: offending paths make the order partial; got {text!r}"
    read = _test_core(journey).get_verification("core", order_id)["verification"]["checks"]
    rows = [check for check in read if check["kind"] == "scope"]
    assert len(rows) == stored_rows, f"FR-015: the read operation returns every stored scope row ({stored_rows}); got {len(rows)}"
    assert _scope_lines(fields) == want, (
        f"FR-015/SC-007: `order status` must name each offending path, at most 10, then `+N more`: want {want}; got {text!r}"
    )
    keys = list(fields)
    last_count = max(i for i, key in enumerate(keys) if key.startswith("checks_"))
    assert keys[last_count + 1 : last_count + 1 + len(want)] == list(want), (
        f"contracts/cli.md: the scope lines follow the checks_* lines, in order; got {text!r}"
    )

    status = cli.main(["order", "status", order_id, "--json"])
    out, err = capsys.readouterr()
    assert status == 0, f"setup: order status --json failed: {out + err!r}"
    got = _scope_lines(json.loads(out))
    assert got == want, f"FR-015: --json carries the same scope keys and values: want {want}; got {out!r}"


def test_status_shows_a_path_less_scope_failure_as_its_reason_alone(journey, capsys, monkeypatch):
    # FR-015: a failing row with no path (`check_error`) has its reason and no `scope_more`.
    order_id = _build_finished(capsys, journey)

    def unreadable(self, *args, **kwargs):
        raise RuntimeError("git read failed")

    monkeypatch.setattr(LocalGitVerifier, "changes", unreadable)

    status, fields, text = _sf(capsys, "order", "status", order_id)

    assert status == 0 and fields.get("status") == "partial", f"setup: a failing scope row makes the order partial; got {text!r}"
    assert _scope_lines(fields) == {"scope_fail_1": "check_error"}, (
        f"FR-015: a path-less failing row prints its reason alone, without scope_more; got {text!r}"
    )


def test_status_has_no_line_for_a_scope_row_not_evaluated(journey, capsys):
    # FR-015: a `not_evaluated` row shows only in the outcome counts.
    order_id = _build_finished(capsys, journey)
    journey.fake.collect_returns(Outputs("factory/no-such-branch", str(Path.cwd())))

    status, fields, text = _sf(capsys, "order", "status", order_id)

    assert status == 0 and "checks_not_evaluated" in fields, f"setup: a verified order with rows not evaluated; got {text!r}"
    with raw(journey.home) as conn:
        rows = conn.execute(
            "SELECT outcome, reason FROM verification_checks WHERE order_id = ? AND kind = 'scope'", (order_id,)
        ).fetchall()
    assert [tuple(row) for row in rows] == [("not_evaluated", "branch_failed")], f"setup: the scope row is not evaluated; got {rows}"
    assert _scope_lines(fields) == {}, f"FR-015: a not_evaluated scope row has no line; got {text!r}"
