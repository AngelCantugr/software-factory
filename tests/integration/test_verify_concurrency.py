"""verify_order under concurrent callers, dead holders and crashes (006 FR-008, FR-009).

Every wait is bounded. Every process started here is ended here: the holder process ends the two
``sleep`` processes it started, and the test ends the holder.
"""

import json
import multiprocessing
import os
import signal
import subprocess
import threading
import time
from datetime import UTC, datetime, timedelta

from software_factory.core import OrderCore
from software_factory.errors import FactoryError, ReasonCode
from software_factory.process_identity import start_time
from software_factory.runner import Outputs, Poll
from software_factory.sqlite_store import SqliteStore
from software_factory.verifier import CommandResult
from software_factory.verifiers.local_git import LocalGitVerifier
from tests.fakes.runner import FakeRunner
from tests.fakes.verifier import FakeVerifier, PassthroughConfinement
from tests.support import procs_kill, raw_db

T0 = datetime(2026, 1, 1, 12, 0, 0, tzinfo=UTC)
REPO = "example/service"
BASE = "b" * 40
TIP = "c" * 40
BRANCH = "factory/x"
HANDLE = "run-handle-1"
FIELDS = {
    "intent": "Add a health endpoint",
    "brief": "Implement GET /health returning 200.",
    "repo": REPO,
    "base_sha": BASE,
    "runner_id": "stub",
    "launch_description": {"model": "model-x", "args": ["--fast"]},
    "deliverable_predicate": {
        "branch": BRANCH,
        "min_commits_past_base": 1,
        "verify": [{"cmd": "pytest", "expect": "0"}],
        "tasks": ["T1", "T2"],
        "pr": "optional",
        "report_path": "report.md",
    },
    "memories": [],
    "conventions": "",
}
# branch, commits, one verify, two tasks, report, pr (spec.md Story 1 scenario 1), then the
# `scope` row that 008 FR-001 appends.
CHECK_ROWS = 8
VERDICTS = ("delivered", "partial")
FAKE_PGID = 424242  # only ever recorded: FakeVerifier signals nothing
FAKE_PGID_STARTED = "Thu Jan  1 12:00:00 2026"
WAIT = 15


def _script(verifier, order_id, exit_code=0):
    """Repository facts of a run that meets the predicate, with ``exit_code`` for its command."""
    verifier.answer("head", (REPO, BRANCH), TIP)
    verifier.answer("is_ancestor", (REPO, BASE, TIP), True)
    verifier.answer("count_commits", (REPO, BASE, TIP), 2)
    for path in ("tasks.md", "report.md"):
        verifier.answer("file_kind", (REPO, TIP, path), "file")
        verifier.answer("file_size", (REPO, TIP, path), 64)
    verifier.answer("read_file", (REPO, TIP, "tasks.md"), "- [x] T1 one\n- [x] T2 two\n")
    verifier.answer("run_commands", (order_id,), [CommandResult("ran", exit_code, 7)])


class _GroupVerifier(FakeVerifier):
    """Records a command group, as the real adapter does, before it waits for the command."""

    def run_commands(self, repo, head, order_id, token, argvs, limits, seconds_left, on_group):
        on_group(FAKE_PGID, FAKE_PGID_STARTED)
        return super().run_commands(
            repo, head, order_id, token, argvs, limits, seconds_left, on_group
        )


class _ProcessVerifier(FakeVerifier):
    """Fake repository facts, real process liveness and group stopping (the adapter's)."""

    def __init__(self, log_path):
        super().__init__(log_path)
        self._processes = LocalGitVerifier(
            log_path.parent / "verify-root",
            runner_home=log_path.parent / "verify-home",
            confinement=PassthroughConfinement(),
        )

    def holder_alive(self, pid, started_at):
        return self._processes.holder_alive(pid, started_at)

    def stop_group(self, pgid, started_at):
        return self._processes.stop_group(pgid, started_at)


def _runner(log_path):
    runner = FakeRunner(log_path)
    runner.collect_returns(Outputs(BRANCH, str(log_path.parent / "checkout")))
    return runner


def _core(store_root, runner, verifier, now=T0, **options):
    return OrderCore(
        store_root,
        {"stub": runner},
        clock=lambda: now,
        verifier=verifier,
        **options,
    )


class _World:
    """One store holding one finished, unverified run whose work meets the predicate."""

    def __init__(self, root, verifier_class=FakeVerifier, exit_code=0):
        root.mkdir(parents=True)
        self.root = root
        self.store_root = root / "store"
        self.runner_log = root / "runner-calls.jsonl"
        self.verifier_log = root / "verifier-calls.jsonl"
        self.runner = _runner(self.runner_log)
        self.runner.launch_returns(HANDLE)
        self.verifier = verifier_class(self.verifier_log)
        setup = self.core()
        self.order_id = setup.create_order("operator", dict(FIELDS))
        sealed = setup.seal_order("operator", self.order_id)
        setup.dispatch("operator", self.order_id, {"request_hash": sealed, "source": "operator_signal"})
        self.runner.poll_returns(Poll("finished", None))
        setup.observe_order("core", self.order_id)
        _script(self.verifier, self.order_id, exit_code)
        self.store = SqliteStore(self.store_root)

    def core(self, now=T0):
        return _core(self.store_root, self.runner, self.verifier, now)

    def collects(self):
        return self.runner.collect_count(self.order_id)

    def commands(self):
        return self.verifier.run_commands_count(self.order_id)

    def calls(self):
        """The port calls so far, in order."""
        lines = self.verifier_log.read_text(encoding="utf-8").splitlines()
        return [json.loads(line)["method"] for line in lines]

    def rows(self, table):
        with raw_db.raw(self.store_root) as conn:
            return conn.execute(
                f"SELECT * FROM {table} WHERE order_id = ?", (self.order_id,)
            ).fetchall()

    def verdict_events(self):
        return [e["type"] for e in self.store.read_events(self.order_id) if e["type"] in VERDICTS]


class _Call(threading.Thread):
    """One ``verify_order`` call on its own thread, keeping what it returned or raised."""

    def __init__(self, core, order_id, barrier=None):
        super().__init__(daemon=True)
        self.core, self.order_id, self.barrier = core, order_id, barrier
        self.returned = self.raised = None

    def run(self):
        try:
            if self.barrier is not None:
                self.barrier.wait()
            self.returned = self.core.verify_order("core", self.order_id)
        except BaseException as exc:  # noqa: BLE001 - asserted by the test
            self.raised = exc

    def code(self):
        return self.raised.code if isinstance(self.raised, FactoryError) else self.raised

    def finished(self):
        self.join(WAIT)
        assert not self.is_alive(), "verify_order must return (006 FR-009)"
        return self


def _wait_for_commands(world, call):
    deadline = time.monotonic() + WAIT
    while call.is_alive() and not world.commands() and time.monotonic() < deadline:
        time.sleep(0.01)
    assert world.commands() == 1, (
        f"setup: the first call must reach its verify command, raised {call.raised!r}"
    )


def test_one_verification_under_concurrent_callers(tmp_path) -> None:
    # A second caller while the first holds a live claim (Story 3 scenario 5).
    held = _World(tmp_path / "held", _GroupVerifier)
    held.verifier.add_holder(os.getpid(), None)
    held.verifier.block_run_commands()
    collects_before = held.collects()
    first = _Call(held.core(), held.order_id)
    first.start()
    try:
        _wait_for_commands(held, first)
        claim = held.store.read_claim(held.order_id)
        assert claim is not None and claim["token"], "a live claim carries its token (FR-009)"
        assert claim["holder_pid"] == os.getpid(), "the claim records its holder (FR-009)"
        assert (claim["command_pgid"], str(claim["command_started_at"])) == (
            FAKE_PGID,
            FAKE_PGID_STARTED,
        ), "the claim records the running command's group (FR-009)"

        second = _Call(held.core(), held.order_id)
        second.start()
        second.finished()
        assert second.code() is ReasonCode.VERIFY_IN_PROGRESS, (
            f"a second caller must get VERIFY_IN_PROGRESS, got {second.returned or second.raised!r}"
        )
        assert held.collects() - collects_before == 1, "the second caller makes 0 collect calls"
        assert held.commands() == 1, "the second caller runs no command (FR-009)"
        assert held.store.read_claim(held.order_id) == claim, "the live claim is left as it was"
    finally:
        held.verifier.open_run_commands_gate()
        first.join(WAIT)
    first.finished()
    assert first.raised is None and first.returned["status"] == "delivered", (
        f"the first caller completes, got {first.returned or first.raised!r} (FR-009)"
    )

    # Two callers started together (Story 3 scenario 2, SC-004).
    worlds = [held]
    for attempt in range(50):
        world = _World(tmp_path / f"race-{attempt}")
        world.verifier.add_holder(os.getpid(), None)
        collects_before = world.collects()
        barrier = threading.Barrier(2, timeout=WAIT)
        calls = [_Call(world.core(), world.order_id, barrier) for _ in range(2)]
        for call in calls:
            call.start()
        for call in calls:
            call.finished()
        where = f"attempt {attempt}"

        winners = [call.returned for call in calls if call.raised is None]
        losers = [call.code() for call in calls if call.raised is not None]
        assert winners, f"{where}: one caller must complete, got {losers} (SC-004)"
        assert all(code is ReasonCode.VERIFY_IN_PROGRESS for code in losers), (
            f"{where}: the loser gets the stored result or VERIFY_IN_PROGRESS, got {losers!r}"
        )
        assert all(result == winners[0] for result in winners), f"{where}: one result (FR-009)"
        assert winners[0]["status"] == "delivered", f"{where}: {winners[0]}"
        assert len(world.rows("verifications")) == 1, f"{where}: 1 verification (SC-004)"
        assert len(world.rows("verification_checks")) == CHECK_ROWS, f"{where}: 1 set of checks"
        assert world.verdict_events() == ["delivered"], f"{where}: 1 status event (SC-004)"
        assert world.collects() - collects_before == 1, f"{where}: 1 collect call (FR-009)"
        assert world.commands() == 1, f"{where}: the command runs once (FR-009)"
        assert world.store.read_claim(world.order_id) is None, f"{where}: no claim is left"
        worlds.append(world)

    # Whoever takes the claim sweeps leftovers before its commands; a refused caller does not.
    for world in worlds:
        swept = [m for m in world.calls() if m in ("clean", "run_commands")]
        assert swept == ["clean", "run_commands"], (
            "each claim is followed by one clean(order_id) before the commands, and a caller "
            f"without the claim never cleans (006 FR-009), got {swept}"
        )


# -- takeover (FR-009) ------------------------------------------------------------------------

_HOLDER_SECONDS = 90


class _HolderVerifier(_ProcessVerifier):
    """The verify command of a holder process: real processes, driven over a pipe.

    ``die`` ends the holder inside the command. Otherwise it starts a command in its own group and
    a sibling in the holder's group, records the command's group, answers ``status`` and returns
    when told to ``finish``. It ends both processes before it returns.
    """

    pipe = None
    mode = None

    def run_commands(self, repo, head, order_id, token, argvs, limits, seconds_left, on_group):
        results = super().run_commands(
            repo, head, order_id, token, argvs, limits, seconds_left, on_group
        )
        if self.mode == "die":
            os._exit(procs_kill.KILL_EXIT_CODE)
        command = subprocess.Popen(["sleep", "120"], start_new_session=True)
        sibling = subprocess.Popen(["sleep", "120"])
        try:
            started = None if self.mode == "unreadable" else start_time(command.pid)
            on_group(command.pid, started)
            self.pipe.send((command.pid, started))
            deadline = time.monotonic() + _HOLDER_SECONDS
            while time.monotonic() < deadline:
                command.poll()  # reaps a stopped command, so that its group is gone
                if self.pipe.poll(0.02):
                    if self.pipe.recv() == "finish":
                        break
                    self.pipe.send((command.poll(), sibling.poll()))
        finally:
            for process in (command, sibling):
                process.kill()
                process.wait(WAIT)
        return results


def _hold(store_root, runner_log, verifier_log, order_id, mode, pipe):
    """Holder process (spawn target): verify the order as ``_HolderVerifier`` describes."""
    os.setpgid(0, 0)  # never signal or share the test run's own group
    verifier = _HolderVerifier(verifier_log)
    verifier.pipe, verifier.mode = pipe, mode
    _script(verifier, order_id)
    core = _core(store_root, _runner(runner_log), verifier)
    try:
        returned = core.verify_order("core", order_id)
    except BaseException as exc:  # noqa: BLE001 - reported to the test
        pipe.send(("raised", repr(exc)))
    else:
        pipe.send(("returned", returned))


class _Holder:
    """A process verifying ``world``'s order, which holds the claim until told otherwise."""

    def __init__(self, world, mode):
        context = multiprocessing.get_context("spawn")
        self.pipe, theirs = context.Pipe()
        self.process = context.Process(
            target=_hold,
            args=(
                world.store_root,
                world.runner_log,
                world.verifier_log,
                world.order_id,
                mode,
                theirs,
            ),
        )
        self.process.start()
        theirs.close()

    def receive(self):
        assert self.pipe.poll(WAIT * 2), "setup: the holder process did not answer in time"
        return self.pipe.recv()

    def status(self):
        """``(command returncode, sibling returncode)``; None while still running."""
        self.pipe.send("status")
        return self.receive()

    def end(self):
        if self.process.is_alive():
            try:
                self.pipe.send("finish")
            except OSError:
                pass
            self.process.join(WAIT)
        if self.process.is_alive():  # its own group, which holds the sibling too
            os.killpg(self.process.pid, signal.SIGKILL)
            self.process.join(WAIT)
        self.pipe.close()


def _taker(world, now):
    """A second process's view: this one, with the adapter's real liveness and stopping."""
    verifier = _ProcessVerifier(world.verifier_log)
    _script(verifier, world.order_id)
    return verifier, _core(world.store_root, world.runner, verifier, now)


def _call_verify(world, now):
    _, core = _taker(world, now)
    call = _Call(core, world.order_id)
    call.start()
    return call.finished()


def _assert_taken_over(world, call, why):
    assert call.raised is None, f"{why}: the claim must be taken over, got {call.code()!r} (FR-009)"
    assert call.returned["status"] == "delivered", f"{why}: the order is verified (FR-009)"
    assert len(world.rows("verifications")) == 1, f"{why}: 1 verification (FR-009)"
    assert len(world.rows("verification_checks")) == CHECK_ROWS, f"{why}: 1 set of checks"
    assert world.verdict_events() == ["delivered"], f"{why}: 1 status event (FR-009)"
    assert world.store.read_claim(world.order_id) is None, f"{why}: the claim is spent"


def _assert_claim_kept(world, call, claim, collects_before, why):
    assert call.code() is ReasonCode.VERIFY_IN_PROGRESS, (
        f"{why}: expected VERIFY_IN_PROGRESS, got {call.returned or call.raised!r} (FR-009)"
    )
    assert world.store.read_claim(world.order_id) == claim, f"{why}: the claim is kept (FR-009)"
    assert world.collects() == collects_before, f"{why}: 0 collect calls (FR-009)"
    assert world.rows("verifications") == [], f"{why}: nothing is stored (FR-009)"


def test_takeover_rules(tmp_path) -> None:
    # The holder process is gone: no waiting for any age.
    world = _World(tmp_path / "dead")
    holder = _Holder(world, "die")
    try:
        holder.process.join(WAIT * 2)
        assert holder.process.exitcode == procs_kill.KILL_EXIT_CODE, (
            f"setup: the holder must die holding the claim, exit {holder.process.exitcode}"
        )
    finally:
        holder.end()
    assert world.store.read_claim(world.order_id) is not None, "setup: a dead holder's claim"
    _assert_taken_over(world, _call_verify(world, T0 + timedelta(seconds=1)), "dead holder")

    # A live holder: kept at 3999 s, stopped and taken over at 4001 s.
    world = _World(tmp_path / "live")
    holder = _Holder(world, "run")
    try:
        command_pid, started = holder.receive()
        assert started is not None, "setup: the command's start time must be readable"
        claim = world.store.read_claim(world.order_id)
        assert claim["holder_pid"] == holder.process.pid, "setup: the holder has the claim"
        assert claim["command_pgid"] == command_pid, "setup: its command group is recorded"
        collects_before = world.collects()

        young = _call_verify(world, T0 + timedelta(seconds=3999))
        _assert_claim_kept(world, young, claim, collects_before, "live holder under 4000 s")
        assert holder.status() == (None, None), "nothing is signalled under 4000 s (FR-009)"

        old = _call_verify(world, T0 + timedelta(seconds=4001))
        _assert_taken_over(world, old, "live holder past 4000 s")
        command_code, sibling_code = holder.status()
        assert command_code == -signal.SIGKILL, (
            f"the recorded command group must be stopped, returncode {command_code} (FR-009)"
        )
        assert sibling_code is None, "only the recorded group is signalled (FR-009)"
        assert holder.process.is_alive(), "the holder itself is not signalled (FR-009)"

        # The stale holder finishes after the takeover.
        stored = (world.rows("verifications"), world.rows("verification_checks"))
        holder.pipe.send("finish")
        kind, value = holder.receive()
        assert kind == "returned", f"the stale holder gets no error, raised {value} (FR-009)"
        assert value == old.returned, "the stale holder gets the stored verdict (FR-009)"
        assert (world.rows("verifications"), world.rows("verification_checks")) == stored
        assert world.verdict_events() == ["delivered"], "no second verdict (FR-009)"
    finally:
        holder.end()

    # A command whose recorded start time is unreadable is never signalled, at any age.
    world = _World(tmp_path / "unreadable")
    holder = _Holder(world, "unreadable")
    try:
        holder.receive()
        claim = world.store.read_claim(world.order_id)
        collects_before = world.collects()
        late = _call_verify(world, T0 + timedelta(seconds=4001))
        _assert_claim_kept(world, late, claim, collects_before, "unreadable start time")
        assert holder.status() == (None, None), (
            "a group with an unreadable start time is never signalled (FR-009)"
        )
    finally:
        holder.end()

    # Two threads of one process: the second does not take the first for dead.
    world = _World(tmp_path / "threads")
    verifier, core = _taker(world, T0)
    verifier.block_run_commands()
    first = _Call(core, world.order_id)
    first.start()
    try:
        _wait_for_commands(world, first)
        claim = world.store.read_claim(world.order_id)
        collects_before = world.collects()
        second = _call_verify(world, T0 + timedelta(seconds=1))
        _assert_claim_kept(world, second, claim, collects_before, "same process, other thread")
    finally:
        verifier.open_run_commands_gate()
        first.join(WAIT)
    assert first.finished().raised is None, f"the first thread completes, got {first.raised!r}"
    assert world.verdict_events() == ["delivered"], "one verdict (FR-009)"


# -- kills (FR-008, SC-003) -------------------------------------------------------------------

_VERIFY_WRITE_POINTS = {
    "claim_verification:before",
    "claim_verification:after",
    "commit:before",
    "commit:after",
}


def _verify_to_kill(store_root, runner_log, verifier_log, order_id, exit_code, point, nth):
    """Victim target (spawn child): verify the order and die with exit 77 at ``point`` ``nth``."""
    verifier = FakeVerifier(verifier_log)
    _script(verifier, order_id, exit_code)
    core = _core(
        store_root,
        _runner(runner_log),
        verifier,
        store_options={"fault": procs_kill._kill_hook(point, nth)},
    )
    core.verify_order("core", order_id)


def _write_points(world):
    """Every ``(point, nth)`` the store passes during one verify of a world like the victims'."""
    points = []

    def record(name):
        points.append((name, 1 + sum(1 for seen, _ in points if seen == name)))

    core = _core(
        world.store_root, world.runner, world.verifier, store_options={"fault": record}
    )
    core.verify_order("core", world.order_id)
    return points


def test_kill_at_every_write_point(tmp_path) -> None:
    points = _write_points(_World(tmp_path / "control"))
    assert _VERIFY_WRITE_POINTS <= {name for name, _ in points}, (
        f"setup: the verify path must pass the claim and commit write points, saw {points}"
    )

    context = multiprocessing.get_context("spawn")
    for outcome, exit_code in (("delivered", 0), ("partial", 1)):
        for point, nth in points:
            where = f"{outcome}, killed at {point} #{nth}"
            name = f"{outcome}-{point.replace(':', '-')}-{nth}"
            world = _World(tmp_path / name, exit_code=exit_code)
            victim = context.Process(
                target=_verify_to_kill,
                args=(
                    world.store_root,
                    world.runner_log,
                    world.verifier_log,
                    world.order_id,
                    exit_code,
                    point,
                    nth,
                ),
            )
            victim.start()
            victim.join(WAIT * 2)
            if victim.is_alive():
                victim.kill()
                victim.join(WAIT)
            assert victim.exitcode == procs_kill.KILL_EXIT_CODE, (
                f"{where}: the victim must die there, exit {victim.exitcode}"
            )

            # Reopen: all of the verdict or none of it.
            store = SqliteStore(world.store_root)
            status = store.read_order(world.order_id)["status"]
            verifications = world.rows("verifications")
            checks = world.rows("verification_checks")
            claims = world.rows("verify_claims")
            if status == "running":
                assert (verifications, checks) == ([], []), f"{where}: no verification (FR-008)"
                assert world.verdict_events() == [], f"{where}: no status event (FR-008)"
                assert len(claims) <= 1, f"{where}: at most one dead claim (SC-003)"
            else:
                assert status == outcome, f"{where}: unexpected status {status} (FR-008)"
                assert len(verifications) == 1, f"{where}: the verification is stored (FR-008)"
                assert len(checks) == CHECK_ROWS, f"{where}: with all its checks (FR-008)"
                assert world.verdict_events() == [outcome], f"{where}: and its event (FR-008)"

            # The next call completes it.
            call = _call_verify_scripted(world, exit_code)
            assert call.raised is None, (
                f"{where}: the next call must complete the order, got {call.code()!r} "
                "(006 FR-008, SC-003)"
            )
            assert call.returned["status"] == outcome, f"{where}: {call.returned['status']}"
            assert len(world.rows("verifications")) == 1, f"{where}: 1 verification (SC-003)"
            assert len(world.rows("verification_checks")) == CHECK_ROWS, f"{where}: all checks"
            assert world.verdict_events() == [outcome], f"{where}: 1 status event (SC-003)"
            assert world.rows("verify_claims") == [], f"{where}: no claim is left (SC-003)"


def _call_verify_scripted(world, exit_code):
    """The next call after a kill, judging liveness with the adapter's real rule."""
    verifier, core = _taker(world, T0 + timedelta(seconds=1))
    _script(verifier, world.order_id, exit_code)
    call = _Call(core, world.order_id)
    call.start()
    return call.finished()
