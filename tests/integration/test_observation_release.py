"""`ClaudeLocalRunner.cancel`, `release` and the bounded locks (spec FR-004, FR-006, FR-007, FR-016).

`cancel` sends SIGKILL to real processes. Every process these tests expect to die is spawned here
with its working directory under ``tmp_path``, and ``signals`` (autouse) installs the guard of
``tests/support/signal_guard.py``, which drops, and records, any signal aimed at a process the test
did not start, so a wrong process filter cannot reach the rest of the developer's machine.

Expected values come from spec.md, research.md R1/R2 and contracts/runner-observation.md.
"""

import dataclasses
import json
import os
import pwd
import shutil
import signal
import subprocess
import sys
import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor

import pytest

from software_factory.runners._proc import RunnerError
from tests.fakes.claude_stub import set_state
from tests.integration._claude_local_helpers import (
    ORDER_ID,
    STUB,
    branch_names,
    calls,
    git_out,
    launch_description,
    make_git_logger,
    make_repo,
    make_wrapper,
    runner_home_kwargs,
    start_calls,
)
from tests.support import signal_guard
from tests.support.tree import diff, snapshot

_OTHER_ORDER = "ord-0002"
# The contract's macOS scan command; Linux reads /proc/<pid>/cwd instead (research.md R2).
_LSOF = "/usr/sbin/lsof"
_SCAN_CANARY = "CANARY-SCAN-7f3a91"


@pytest.fixture(autouse=True)
def signals(monkeypatch):
    """The shared signal guard, plus the means to fault the macOS process scan."""
    state = signal_guard.install(monkeypatch)
    state.scan_stand_in = None  # path replacing lsof
    state.scan_runs = 0
    state.scan_timeouts = []

    class ScanFaultingPopen(subprocess.Popen):  # the guard's tracking Popen
        def __init__(self, args, *rest, **kwargs):
            self._faulted_scan = (
                state.scan_stand_in is not None
                and isinstance(args, (list, tuple))
                and str(args[0]) == _LSOF
            )
            if self._faulted_scan:
                state.scan_runs += 1
                args = [state.scan_stand_in, *args[1:]]
            super().__init__(args, *rest, **kwargs)

        def _capped(self, timeout):
            """Record the bound given to the faulted scan, then expire it early."""
            if not self._faulted_scan:
                return timeout
            state.scan_timeouts.append(timeout)
            return 1.0 if timeout is None else min(timeout, 1.0)

        def wait(self, timeout=None):
            if self.returncode is None and timeout is not None:
                timeout = self._capped(timeout)
            return super().wait(timeout=timeout)

        def communicate(self, input=None, timeout=None):  # noqa: A002 - Popen's name
            return super().communicate(input=input, timeout=self._capped(timeout))

    monkeypatch.setattr(subprocess, "Popen", ScanFaultingPopen)
    return state


_SLEEPER = "import sys, time; print('ready', flush=True); time.sleep(120)"


@pytest.fixture
def spawn(signals):
    """Start a real process working in ``cwd``; every one is killed after the test."""
    started = []

    def _spawn(cwd, *, detached=False):
        cwd.mkdir(parents=True, exist_ok=True)
        proc = subprocess.Popen(
            [sys.executable, "-c", _SLEEPER],
            cwd=cwd,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            start_new_session=detached,
        )
        started.append(proc)
        assert proc.stdout.readline().strip() == b"ready"
        return proc

    yield _spawn
    signals.swallow.clear()
    for proc in started:
        proc.kill()
        proc.wait(timeout=10)
        proc.stdout.close()


def _died(proc):
    """The exit status once the process ends, or None while it is still running after 5 s."""
    try:
        return proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        return None


def _env(home):
    # The real user name, because the macOS scan is restricted to `<user>`.
    return {
        "PATH": os.environ["PATH"],
        "HOME": str(home),
        "USER": pwd.getpwuid(os.getuid()).pw_name,
    }


def _timeouts(**bounds):
    from software_factory.runners.claude_local import Timeouts

    missing = set(bounds) - {f.name for f in dataclasses.fields(Timeouts)}
    assert not missing, (
        f"Timeouts must offer an injectable bound for {sorted(missing)} (FR-016)"
    )
    return Timeouts(**bounds)


def _runner(base, claude, **extra):
    from software_factory.runners.claude_local import ClaudeLocalRunner

    kwargs = {
        "root": base / "runner-root",
        "env": _env(base),
        "claude": str(claude),
        **runner_home_kwargs(base),
    }
    return ClaudeLocalRunner(**{**kwargs, **extra})


def _checkout(base, order_id=ORDER_ID):
    return base / "runner-root" / order_id / "work"


def _launched(base):
    """Launch one order with the ok stand-in; return (wrapper, call log, handle)."""
    repo, sha = make_repo(base)
    wrapper, log, _ = make_wrapper(base)
    handle = _runner(base, wrapper).launch(ORDER_ID, launch_description(repo, sha))
    return wrapper, log, handle


def _sessions(log):
    return json.loads(log.with_name(log.name + ".sessions").read_text())


def _write_sessions(log, sessions):
    log.with_name(log.name + ".sessions").write_text(json.dumps(sessions))


def _stops_and_removals(log):
    return [c["argv"] for c in calls(log) if c["argv"][:1] in (["stop"], ["rm"])]


def _try(operation, *args):
    """(result, None) or (None, the exception) so a test can assert on either."""
    try:
        return operation(*args), None
    except Exception as exc:  # noqa: BLE001 - the test inspects what was raised
        return None, exc


def _assert_bare_runner_error(raised, result, what):
    assert type(raised) is RunnerError, (
        f"{what} must raise RunnerError, got raised={raised!r} result={result!r}"
    )
    assert raised.args == (), f"{what}: the RunnerError must carry no arguments"
    assert raised.__cause__ is None and raised.__context__ is None, (
        f"{what}: the RunnerError must carry no exception chain"
    )


def _assert_cancelled(runner, handle, what):
    result, raised = _try(runner.cancel, ORDER_ID, handle)
    assert raised is None and result is None, (
        f"{what}: cancel must return normally, got raised={raised!r} result={result!r}"
    )


@pytest.mark.parametrize("session_count", [0, 1, 2])
def test_cancel_stops_only_this_orders_sessions(tmp_path, signals, session_count):
    """FR-004, FR-007, SC-002, FR-013: `stop` once per session of the order, never `rm`, no other session."""
    wrapper, log, handle = _launched(tmp_path)
    (entry,) = _sessions(log)
    second = "00000000" if handle != "00000000" else "11111111"
    ours = [entry, {**entry, "id": second}][:session_count]
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    sibling = _checkout(tmp_path, _OTHER_ORDER)
    sibling.mkdir(parents=True)
    others = [
        {**entry, "id": "aaaaaaaa", "name": f"factory/{_OTHER_ORDER}",
         "cwd": os.path.realpath(sibling)},
        {**entry, "id": "bbbbbbbb", "name": f"factory/{_OTHER_ORDER}"},
        {**entry, "id": "cccccccc", "cwd": os.path.realpath(elsewhere)},
    ]  # fmt: skip
    _write_sessions(log, [*ours, *others])
    runner = _runner(tmp_path, wrapper)
    # SC-002: with two sessions, 20 cancels in all: the first one alone, then four concurrent, then
    # the rest.
    concurrent, repeats = (4, 15) if session_count == 2 else (1, 1)

    outcomes = [_try(runner.cancel, ORDER_ID, handle)]

    assert outcomes == [(None, None)], (
        f"cancel of {session_count} session(s) must return normally, got {outcomes}"
    )
    ran = _stops_and_removals(log)
    assert [argv for argv in ran if argv[0] == "rm"] == [], (
        f"cancel must never run `claude rm` (FR-013; research R10), ran {ran}"
    )
    assert sorted(ran) == sorted(["stop", session["id"]] for session in ours), (
        f"the first cancel must run `stop` exactly once for each of this order's {session_count} "
        f"session(s) and nothing else (FR-013, R10), ran {ran}"
    )
    other_ids = {s["id"] for s in others}
    stopped = [
        {k: v for k, v in session.items() if k not in ("pid", "status")}
        for session in ours
    ]
    assert _sessions(log) == [*stopped, *others], (
        "after a stop-only cancel this order's sessions stay listed (stopped, no process) and "
        "every session that is not this order's is left exactly as it was"
    )

    with ThreadPoolExecutor(max_workers=concurrent) as pool:
        outcomes = list(
            pool.map(lambda _: _try(runner.cancel, ORDER_ID, handle), range(concurrent))
        )

    assert outcomes == [(None, None)] * concurrent, (
        f"concurrent cancels must each return normally, got {outcomes}"
    )
    outcomes = [_try(runner.cancel, ORDER_ID, handle) for _ in range(repeats)]

    assert outcomes == [(None, None)] * repeats, (
        f"a repeated cancel must succeed again, got {outcomes}"
    )
    assert not [argv for argv in _stops_and_removals(log) if argv[0] == "rm"], (
        "repeated cancels must never run `claude rm` either (FR-013)"
    )
    assert not [argv for argv in _stops_and_removals(log) if argv[1] in other_ids]
    assert _sessions(log) == [*stopped, *others]
    assert signals.refused == [], (
        f"cancel signalled a foreign process: {signals.refused}"
    )


@pytest.mark.parametrize("state", ["working", "done"])
def test_cancel_stops_only_and_rm_runs_in_release(tmp_path, signals, state):
    """FR-013, research R10: cancel runs `stop` only and confirms from the listing; `rm` runs in release."""
    repo, wrapper, log, handle, description = _launched_with_work(tmp_path)
    if state == "working":
        (entry,) = _sessions(log)
        _write_sessions(log, [{**entry, "state": "working", "pid": 999999, "status": "busy"}])
    runner = _runner(tmp_path, wrapper)
    before = len(calls(log))

    _assert_cancelled(runner, handle, f"a {state} session")

    during_cancel = calls(log)[before:]
    commands = [c["argv"] for c in during_cancel]
    assert ["stop", handle] in commands, (
        f"cancel must run `claude stop {handle}`, ran {commands}"
    )
    assert not [argv for argv in commands if argv[:1] == ["rm"]], (
        f"cancel must not run `claude rm`; it belongs to release (FR-013, R10), ran {commands}"
    )
    stop_at = commands.index(["stop", handle])
    assert any(argv[:1] == ["agents"] for argv in commands[stop_at + 1 :]), (
        "cancel must read the listing again after `stop` to confirm the stop (FR-013, R10), "
        f"ran {commands}"
    )
    (still_listed,) = _sessions(log)
    assert still_listed["id"] == handle and "pid" not in still_listed and (
        "status" not in still_listed
    ), (
        "after cancel the session stays listed, stopped and without a process: nothing removed it"
    )
    assert _checkout(tmp_path).is_dir(), "cancel must leave the checkout for release"

    _assert_released(runner, handle, description, f"release after cancel of a {state} session")

    after_release = [c["argv"] for c in calls(log)[before + len(during_cancel) :]]
    assert ["stop", handle] in after_release and ["rm", handle] in after_release, (
        f"release must run `claude stop` and `claude rm` for the session, ran {after_release}"
    )
    assert after_release.index(["stop", handle]) < after_release.index(["rm", handle]), (
        "release must stop the session before it removes it"
    )
    assert [argv for argv in _stops_and_removals(log) if argv[0] == "rm"] == [["rm", handle]], (
        "`claude rm` must have run exactly once in all, and in release (FR-013, R10)"
    )
    assert _sessions(log) == [], "release must leave no session of the order listed"


# Reads its faults on every call, so a test can clear them between two cancels.
_FAULTY_CLAUDE = """#!{python}
import json, os, sys
with open({faults!r}) as handle:
    faults = json.load(handle)
command = sys.argv[1]
os.environ["STUB_MODE"] = "ok"
os.environ["STUB_LOG"] = {log!r}
if command == "stop":
    open({stopped!r}, "w").close()
if command in ("stop", "rm") and command in faults:
    os.environ["STUB_" + command.upper() + "_MODE"] = faults[command]
if command == "agents" and os.path.exists({stopped!r}) and "listing_after_stop" in faults:
    os.environ["STUB_AGENTS_MODE"] = faults["listing_after_stop"]
os.execv({python!r}, [{python!r}, {stub!r}] + sys.argv[1:])
"""


def _faulty_claude(base, log, faults):
    faults_file = base / "faults.json"
    faults_file.write_text(json.dumps(faults))
    claude = base / "faulty-bin" / "claude"
    claude.parent.mkdir()
    claude.write_text(
        _FAULTY_CLAUDE.format(
            python=sys.executable,
            faults=str(faults_file),
            log=str(log),
            stopped=str(base / "stop-seen"),
            stub=str(STUB),
        )
    )
    claude.chmod(0o755)
    return claude, faults_file


_KEEPS_SESSION = {"stop": "fail", "rm": "fail"}


@pytest.mark.parametrize(
    ("faults", "state", "process_keys"),
    [
        pytest.param(
            {"stop": "hang", "rm": "fail"},
            "working",
            ("pid", "status"),
            id="stop-hangs-still-working",
        ),
        pytest.param(_KEEPS_SESSION, "working", (), id="working-without-process"),
        pytest.param(_KEEPS_SESSION, "stopped", ("pid",), id="stopped-keeps-pid"),
        pytest.param(_KEEPS_SESSION, "stopped", ("status",), id="stopped-keeps-status"),
        pytest.param(
            {"listing_after_stop": "fail"}, "working", ("pid", "status"),
            id="second-listing-fails",
        ),
        pytest.param(
            {"listing_after_stop": "badjson"}, "working", ("pid", "status"),
            id="second-listing-invalid",
        ),
    ],
)  # fmt: skip
def test_cancel_raises_when_stop_unconfirmed(
    tmp_path, signals, faults, state, process_keys
):
    """FR-004: cancel returns normally only when the listing shows no session of the order running."""
    _, log, handle = _launched(tmp_path)
    (entry,) = _sessions(log)
    kept = {k: v for k, v in entry.items() if k not in ("pid", "status")}
    kept.update({k: entry[k] for k in process_keys}, state=state)
    _write_sessions(log, [kept])
    claude, faults_file = _faulty_claude(tmp_path, log, faults)
    extra = {}
    if faults.get("stop") == "hang":
        extra["timeouts"] = _timeouts(stop=2.0)
    runner = _runner(tmp_path, claude, **extra)

    result, raised = _try(runner.cancel, ORDER_ID, handle)

    _assert_bare_runner_error(raised, result, "cancel with an unconfirmed stop")
    assert ["stop", handle] in _stops_and_removals(log), (
        "cancel must have tried to stop the session before reporting it unconfirmed"
    )

    # The same session, now listed as stopped with neither `pid` nor `status`, is confirmed
    # even though it is still listed (research.md R2, s7-findings.md Q1).
    faults_file.write_text(json.dumps(_KEEPS_SESSION))
    _write_sessions(log, [kept])  # `rm` may have dropped it
    set_state(log, handle, "stopped", keep_process=False)

    _assert_cancelled(
        runner, handle, "a listed session that is stopped with no process"
    )
    assert signals.refused == [], (
        f"cancel signalled a foreign process: {signals.refused}"
    )


@pytest.mark.parametrize("listed", [True, False], ids=["session-listed", "no-session"])
def test_cancel_kills_processes_in_the_checkout(
    tmp_path, signals, spawn, monkeypatch, listed
):
    """FR-004, FR-007, SC-004: every process working in the checkout dies, and no other."""
    wrapper, log, handle = _launched(tmp_path)
    if not listed:
        _write_sessions(log, [])
    checkout = _checkout(tmp_path)
    doomed = {
        "in the checkout": spawn(checkout),
        "detached, in a subdirectory": spawn(
            checkout / "sub" / "deeper", detached=True
        ),
    }
    survivors = {
        "in the order directory": spawn(checkout.parent),
        "in a directory sharing the checkout's prefix": spawn(checkout.parent / "work-old"),
        "in a sibling order's checkout": spawn(_checkout(tmp_path, _OTHER_ORDER)),
        "outside the runner root": spawn(tmp_path / "outside"),
    }  # fmt: skip
    monkeypatch.chdir(checkout)  # the factory's own process works in the checkout too
    runner = _runner(tmp_path, wrapper)

    _assert_cancelled(runner, handle, "processes working in the checkout")

    for where, proc in doomed.items():
        assert _died(proc) == -signal.SIGKILL, (
            f"cancel must have killed the process {where}, exit status {proc.poll()}"
        )
    for where, proc in survivors.items():
        assert proc.poll() is None and signals.sent_to(proc.pid) == [], (
            f"cancel must not signal the process {where}"
        )
    assert signals.sent_to(os.getpid()) == [], (
        "cancel must never signal its own process"
    )
    assert signals.refused == [], (
        f"cancel signalled a foreign process: {signals.refused}"
    )


# Runs `cancel` under the same signal guard; only `killable` pids and its own children can be
# signalled.
_CANCEL_DRIVER = """
import json, os, sys

import pytest

from software_factory.runners.claude_local import ClaudeLocalRunner
from tests.support import signal_guard

config = json.loads(sys.argv[1])
guard = signal_guard.install(pytest.MonkeyPatch(), killable=config["killable"])
runner = ClaudeLocalRunner(
    root=config["root"],
    env=config["env"],
    claude=config["claude"],
    runner_home=config["runner_home"],
    artefact_root=config["artefact_root"],
)
try:
    runner.cancel(config["order_id"], config["handle"])
    error = None
except Exception as exc:
    error = type(exc).__name__
with open(config["report"], "w") as handle:
    json.dump({"error": error, "refused": guard.refused, "driver": os.getpid()}, handle)
"""

# Starts a chain of `depth` processes above the driver, each waiting for the one below.
_ANCESTOR = """
import subprocess, sys
script, depth, driver, config = sys.argv[1], int(sys.argv[2]), sys.argv[3], sys.argv[4]
if depth > 1:
    command = [sys.executable, "-c", script, script, str(depth - 1), driver, config]
else:
    command = [sys.executable, "-c", driver, config]
sys.exit(subprocess.run(command, timeout=60).returncode)
"""


def test_cancel_spares_its_own_ancestors(tmp_path, spawn):
    """FR-004: the factory's own process and its ancestors survive, even inside the checkout."""
    wrapper, log, handle = _launched(tmp_path)
    checkout = _checkout(tmp_path)
    victim = spawn(checkout)
    report = tmp_path / "driver-report.json"
    config = {
        "killable": [victim.pid],
        "root": str(tmp_path / "runner-root"),
        "env": _env(tmp_path),
        "claude": str(wrapper),
        "runner_home": str(runner_home_kwargs(tmp_path)["runner_home"]),
        "artefact_root": str(runner_home_kwargs(tmp_path)["artefact_root"]),
        "order_id": ORDER_ID,
        "handle": handle,
        "report": str(report),
    }

    # Grandparent, parent, then the cancelling process, all working in the checkout.
    chain = [_ANCESTOR, _ANCESTOR, "2", _CANCEL_DRIVER, json.dumps(config)]
    grandparent = subprocess.run(
        [sys.executable, "-c", *chain],
        cwd=checkout,
        env={**os.environ, "PYTHONPATH": os.pathsep.join(p for p in sys.path if p)},
        capture_output=True,
        text=True,
        timeout=90,
    )

    assert grandparent.returncode == 0 and report.exists(), (
        "the parent and grandparent of the cancelling process must survive: exit "
        f"{grandparent.returncode}, stderr {grandparent.stderr}"
    )
    outcome = json.loads(report.read_text())
    assert outcome["refused"] == [], (
        "cancel must not signal itself, an ancestor or an unrelated process, "
        f"signalled {outcome['refused']}"
    )
    assert outcome["error"] is None, (
        f"cancel run from inside the checkout must return normally, raised {outcome['error']}"
    )
    assert _died(victim) == -signal.SIGKILL, (
        "cancel must still kill the other process working in the checkout"
    )


_SCAN_STAND_IN = """#!{python}
import sys, time
canary, mode = {canary!r}, {mode!r}
if mode == "unparseable":
    print(canary + " is not field output\\np" + canary + "\\nfcwd\\nn/")
    sys.exit(0)
print(canary, flush=True)
print(canary, file=sys.stderr, flush=True)
if mode == "times-out":
    time.sleep(20)
sys.exit(1)
"""


def _fault_scan(base, signals, monkeypatch, mode):
    """Make the process scan fail; return a function that repairs it.

    macOS replaces the contract's lsof command. Linux has no command to time out or to garble,
    so only the failure of listing /proc applies there.
    """
    if sys.platform == "darwin":
        stand_in = base / "fake-lsof"
        stand_in.write_text(
            _SCAN_STAND_IN.format(python=sys.executable, canary=_SCAN_CANARY, mode=mode)
        )
        stand_in.chmod(0o755)
        signals.scan_stand_in = str(stand_in)

        def repair():
            signals.scan_stand_in = None

        return repair

    broken = [True]

    def faulted(real):
        def listing(path=".", *args, **kwargs):
            if broken and isinstance(path, (str, os.PathLike)):
                if os.fspath(path).rstrip("/") == "/proc":
                    signals.scan_runs += 1
                    raise OSError(5, _SCAN_CANARY)
            return real(path, *args, **kwargs)

        return listing

    monkeypatch.setattr(os, "listdir", faulted(os.listdir))
    monkeypatch.setattr(os, "scandir", faulted(os.scandir))
    return broken.clear


_SCAN_FAULTS = (
    ["scan-fails", "scan-times-out", "scan-unparseable"]
    if sys.platform == "darwin"
    else ["scan-fails"]
)
_SYMLINKS = {
    "symlink-root": lambda base: base / "runner-root",
    "symlink-order-dir": lambda base: base / "runner-root" / ORDER_ID,
    "symlink-checkout": _checkout,
}


@pytest.mark.parametrize("case", [*_SCAN_FAULTS, "survivor", *_SYMLINKS])
def test_cancel_raises_when_processes_unconfirmed(
    tmp_path, signals, spawn, monkeypatch, case
):
    """FR-004, FR-007, SC-003: no success unless a scan confirms the checkout has no process."""
    wrapper, log, handle = _launched(tmp_path)
    runner = _runner(tmp_path, wrapper)
    checkout = _checkout(tmp_path)

    if case in _SYMLINKS:
        # The real directory moves outside the root and a link takes its place.
        link = _SYMLINKS[case](tmp_path)
        moved = tmp_path / "outside-the-root"
        inside = checkout.relative_to(link)
        link.rename(moved)
        link.symlink_to(moved, target_is_directory=True)
        victim = spawn(moved / inside)

        def repair():
            link.unlink()
            moved.rename(link)

    else:
        victim = spawn(checkout)
        if case == "survivor":
            signals.swallow.add(victim.pid)
            repair = signals.swallow.clear
        else:
            repair = _fault_scan(
                tmp_path, signals, monkeypatch, case.removeprefix("scan-")
            )

    result, raised = _try(runner.cancel, ORDER_ID, handle)

    _assert_bare_runner_error(raised, result, f"cancel with {case}")
    shown = "".join(traceback.format_exception(raised)) + repr(raised) + str(raised)
    assert _SCAN_CANARY not in shown, "no scan output may reach the error or its chain"
    if case in _SYMLINKS:
        assert signals.sent == [] and victim.poll() is None, (
            f"with {case}, cancel must signal no process, signalled {signals.sent}"
        )
    elif case == "survivor":
        assert signal.SIGKILL in signals.sent_to(victim.pid), (
            "cancel must have tried to kill the process before reporting it still there"
        )
    else:
        assert signals.scan_runs, f"cancel must scan for processes ({case})"
    if case == "scan-times-out":
        assert signals.scan_timeouts and all(
            bound is not None and 0 < bound <= 30 for bound in signals.scan_timeouts
        ), f"the scan must be bounded by at most 30 s, got {signals.scan_timeouts}"

    repair()

    _assert_cancelled(runner, handle, f"once {case} is repaired")
    assert _died(victim) == -signal.SIGKILL, (
        "after the repair, cancel must kill the process working in the checkout"
    )
    assert signals.refused == [], (
        f"cancel signalled a foreign process: {signals.refused}"
    )


# Announces that it is about to run `command`, then waits (at most 15 s) for the gate.
_GATED = """#!{python}
import os, sys, time
if {command!r} in sys.argv:
    open({reached!r}, "w").close()
    deadline = time.monotonic() + 15
    while not os.path.exists({gate!r}) and time.monotonic() < deadline:
        time.sleep(0.02)
os.execv({target!r}, [{target!r}] + sys.argv[1:])
"""


@pytest.mark.parametrize("case", ["order-lock-cancel", "repo-lock-launch"])
def test_locks_have_a_bounded_wait(tmp_path, case):
    """FR-016: a lock held elsewhere is waited for only for the injected bound, then it raises."""
    repo, sha = make_repo(tmp_path)
    wrapper, log, _ = make_wrapper(tmp_path)
    gate, reached = tmp_path / "gate", tmp_path / "reached"
    # A launch holds the order lock while it starts the CLI, and the repository lock while
    # git adds the worktree; stall it at that point.
    order_case = case == "order-lock-cancel"
    gated = tmp_path / "gated"
    gated.write_text(
        _GATED.format(
            python=sys.executable,
            command="--bg" if order_case else "add",
            reached=str(reached),
            gate=str(gate),
            target=str(wrapper) if order_case else shutil.which("git"),
        )
    )
    gated.chmod(0o755)
    holder = _runner(
        tmp_path,
        gated if order_case else wrapper,
        **({} if order_case else {"git": str(gated)}),
    )
    other_base = tmp_path / "waiter"
    other_base.mkdir()
    waiter_claude, waiter_log, _ = make_wrapper(other_base)
    waiter = _runner(tmp_path, waiter_claude, timeouts=_timeouts(lock=1.0))
    if order_case:
        operation = lambda: waiter.cancel(ORDER_ID, "abcdef12")  # noqa: E731
    else:
        operation = lambda: waiter.launch(  # noqa: E731
            _OTHER_ORDER, launch_description(repo, sha, order_id=_OTHER_ORDER)
        )
    outcome = {}

    def wait_for_lock():
        started = time.monotonic()
        outcome["result"], outcome["raised"] = _try(operation)
        outcome["seconds"] = time.monotonic() - started

    first = threading.Thread(
        target=_try,
        args=(holder.launch, ORDER_ID, launch_description(repo, sha)),
    )
    second = threading.Thread(target=wait_for_lock)
    first.start()
    try:
        deadline = time.monotonic() + 10
        while not reached.exists() and time.monotonic() < deadline:
            time.sleep(0.02)
        assert reached.exists(), (
            "the first launch never reached the point holding the lock"
        )
        second.start()
        second.join(timeout=8)
        gave_up = not second.is_alive() and first.is_alive()
        ran_while_locked = calls(waiter_log)
    finally:
        gate.touch()
        first.join(timeout=60)
        if second.ident is not None:
            second.join(timeout=60)

    assert gave_up, (
        f"{case}: with the lock held elsewhere the call must give up after the 1 s bound, "
        "not wait for the holder"
    )
    _assert_bare_runner_error(outcome["raised"], outcome["result"], case)
    assert outcome["seconds"] >= 0.9, (
        f"{case}: the call must wait the injected 1 s for the lock before raising, "
        f"raised after {outcome['seconds']:.2f} s"
    )
    if order_case:
        assert ran_while_locked == [], (
            f"cancel must run no command without the order lock, ran {ran_while_locked}"
        )
    else:
        assert start_calls(waiter_log) == [], "the refused launch must start no session"

    result, raised = _try(operation)

    assert raised is None, (
        f"{case}: once the lock is free the same call must succeed, raised {raised!r}"
    )


_BRANCH = f"factory/{ORDER_ID}"
_TEARDOWN_CANARY = "CANARY"  # also what the stand-in prints in its `canary` mode


def _launched_with_work(base):
    """Launch one order whose branch is past the base and whose checkout holds uncommitted work."""
    repo, _ = make_repo(base)
    source = base / "source-repo"
    (source / "tracked.txt").write_text("base\n")
    git_out(repo, "add", "-A")
    git_out(repo, "commit", "-q", "-m", "files")
    base_sha = git_out(repo, "rev-parse", "HEAD")
    wrapper, log, _ = make_wrapper(base)
    description = launch_description(repo, base_sha)
    handle = _runner(base, wrapper).launch(ORDER_ID, description)

    checkout = _checkout(base)
    (checkout / "committed.txt").write_text("committed by the run\n")
    git_out(checkout, "add", "-A")
    git_out(checkout, "commit", "-q", "-m", "work")
    (checkout / "tracked.txt").write_text("uncommitted change\n")
    (checkout / "untracked.txt").write_text("uncommitted file\n")
    # The source repository is not clean either: teardown must leave that as it is.
    (source / "local-notes.txt").write_text("not the factory's\n")

    tip = git_out(repo, "rev-parse", f"refs/heads/{_BRANCH}")
    assert tip != base_sha
    set_state(log, handle, "done", keep_process=False)
    return repo, wrapper, log, handle, description


def _worktrees(repo):
    """The real path of every worktree git lists, stale ones included."""
    out = git_out(repo, "worktree", "list", "--porcelain")
    return {
        os.path.realpath(line.removeprefix("worktree "))
        for line in out.splitlines()
        if line.startswith("worktree ")
    }


def _kept(repo):
    """What teardown must not change: branches, the order's branch tip, source status and HEAD."""
    return {
        "branches": branch_names(repo),
        "tip": git_out(repo, "rev-parse", f"refs/heads/{_BRANCH}"),
        "status": git_out(repo, "status", "--porcelain"),
        "head": git_out(repo, "rev-parse", "HEAD"),
    }


def _assert_released(runner, handle, description, what):
    result, raised = _try(runner.release, ORDER_ID, handle, description)
    assert raised is None and result is None, (
        f"{what}: release must return normally, got raised={raised!r} result={result!r}"
    )


def _assert_checkout_gone(base, repo, what):
    checkout = _checkout(base)
    assert not os.path.lexists(checkout), (
        f"{what}: the checkout, uncommitted changes included, must be removed"
    )
    assert os.path.realpath(checkout) not in _worktrees(repo), (
        f"{what}: git must no longer have a worktree entry for the checkout"
    )


def _assert_checkout_kept(base, what):
    left = _checkout(base) / "untracked.txt"
    assert left.is_file() and left.read_text() == "uncommitted file\n", (
        f"{what}: the checkout and its uncommitted work must still be there"
    )


@pytest.mark.parametrize(
    "case", ["one-session", "done-with-idle-process", "two-sessions"]
)
def test_release_removes_sessions_and_checkout_keeps_branch(tmp_path, signals, case):
    """FR-006, FR-007, SC-004: sessions and checkout go; the branch and source repository stay."""
    repo, wrapper, log, handle, description = _launched_with_work(tmp_path)
    if case == "done-with-idle-process":
        # A finished session lists `pid` and `status: idle` until stopped (s7-findings.md Q1).
        (entry,) = _sessions(log)
        _write_sessions(log, [{**entry, "pid": 999999, "status": "idle"}])
    (entry,) = _sessions(log)
    second = "00000000" if handle != "00000000" else "11111111"
    ours = [entry, {**entry, "id": second}] if case == "two-sessions" else [entry]
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    others = [
        {**entry, "id": "bbbbbbbb", "name": f"factory/{_OTHER_ORDER}"},
        {**entry, "id": "cccccccc", "cwd": os.path.realpath(elsewhere)},
    ]
    _write_sessions(log, [*ours, *others])
    receipt = tmp_path / "runner-root" / ORDER_ID / "receipt.json"
    receipt_before = receipt.read_bytes()
    before = _kept(repo)
    runner = _runner(tmp_path, wrapper)

    _assert_released(runner, handle, description, case)

    ran = _stops_and_removals(log)
    for session in ours:
        for_session = [argv for argv in ran if argv[1:] == [session["id"]]]
        assert for_session == [["stop", session["id"]], ["rm", session["id"]]], (
            f"release must run `stop` then `rm` once each for session {session['id']}, "
            f"ran {for_session}"
        )
    assert len(ran) == 2 * len(ours), (
        f"release must stop and remove only this order's sessions, ran {ran}"
    )
    assert _sessions(log) == others, (
        "release must leave 0 sessions of the order listed and every other session as it was"
    )
    _assert_checkout_gone(tmp_path, repo, case)
    assert _kept(repo) == before, (
        "release must keep the branch at the same commit and leave the source repository's "
        "branches, status and HEAD unchanged"
    )
    assert receipt.is_file() and receipt.read_bytes() == receipt_before, (
        "release must keep receipt.json"
    )

    _assert_released(runner, handle, description, "a second release")

    assert _stops_and_removals(log) == ran, (
        "a second release finds no session, so it must stop and remove nothing"
    )
    assert _sessions(log) == others
    assert _kept(repo) == before, "a second release must change nothing"


def test_release_after_checkout_removed_by_hand(tmp_path, signals):
    """FR-006, FR-007, Edge Cases: the session and only this order's stale entry still go."""
    repo, wrapper, log, handle, description = _launched_with_work(tmp_path)
    runner = _runner(tmp_path, wrapper)
    base_sha = description["args"]["base_sha"]
    other_handle = runner.launch(
        _OTHER_ORDER, launch_description(repo, base_sha, order_id=_OTHER_ORDER)
    )
    by_hand = tmp_path / "hand-made-worktree"
    git_out(repo, "worktree", "add", "-q", "-b", "by-hand", str(by_hand), base_sha)
    shutil.rmtree(by_hand)  # a second stale entry, which a `prune` would drop
    checkout = _checkout(tmp_path)
    shutil.rmtree(checkout)
    others = [s for s in _sessions(log) if s["id"] == other_handle]
    before = _kept(repo)
    assert os.path.realpath(checkout) in _worktrees(repo)

    _assert_released(runner, handle, description, "checkout removed by hand")

    assert ["rm", handle] in _stops_and_removals(log) and _sessions(log) == others, (
        "release must still remove this order's session, and no other order's, when the "
        f"checkout was deleted by hand; listed {_sessions(log)}"
    )
    _assert_checkout_gone(tmp_path, repo, "checkout removed by hand")
    assert os.path.realpath(by_hand) in _worktrees(repo), (
        "release must leave another stale worktree entry alone (never prune)"
    )
    sibling = _checkout(tmp_path, _OTHER_ORDER)
    assert sibling.is_dir() and os.path.realpath(sibling) in _worktrees(repo), (
        "release must leave another order's checkout and worktree entry alone"
    )
    assert _kept(repo) == before, (
        "release must keep every branch and leave the source repository unchanged"
    )

    _assert_released(runner, handle, description, "a second release")


@pytest.mark.parametrize(
    "case", ["session-still-listed", "git-file-rewritten", "source-repo-moved"]
)
def test_release_incomplete_raises(tmp_path, signals, case):
    """FR-006, FR-016, SC-003, Edge Cases: incomplete teardown is a bare error and can be retried."""
    repo, wrapper, log, handle, description = _launched_with_work(tmp_path)
    before = _kept(repo)
    claude, repo_now = wrapper, repo

    if case == "session-still-listed":
        claude, faults_file = _faulty_claude(tmp_path, log, {"rm": "canary"})

        def repair():
            faults_file.write_text("{}")

    elif case == "git-file-rewritten":
        decoy = tmp_path / f"{_TEARDOWN_CANARY}-decoy"
        git_out(tmp_path, "init", "-q", str(decoy))
        git_file = _checkout(tmp_path) / ".git"
        original = git_file.read_text()
        git_file.write_text(f"gitdir: {decoy / '.git'}\n")

        def repair():
            git_file.write_text(original)

    else:
        repo_now = str(tmp_path / f"{_TEARDOWN_CANARY}-moved-repo")
        os.rename(repo, repo_now)

        def repair():
            os.rename(repo_now, repo)

    runner = _runner(tmp_path, claude)

    result, raised = _try(runner.release, ORDER_ID, handle, description)

    _assert_bare_runner_error(raised, result, f"release with {case}")
    shown = "".join(traceback.format_exception(raised)) + repr(raised) + str(raised)
    assert _TEARDOWN_CANARY not in shown, (
        "no CLI, git or path text may reach the error or its chain"
    )
    ran = _stops_and_removals(log)
    assert ["stop", handle] in ran and ["rm", handle] in ran, (
        f"release with {case} must have tried to stop and remove the session, ran {ran}"
    )
    listed = [s["id"] for s in _sessions(log)]
    assert listed == ([handle] if case == "session-still-listed" else []), (
        f"release with {case} must remove what it can of the sessions, listed {listed}"
    )
    # With a session still listed nothing else may go; otherwise git could not remove it.
    _assert_checkout_kept(tmp_path, f"release with {case}")
    assert _kept(repo_now) == before, (
        "an incomplete release must keep the branch and leave the source repository unchanged"
    )

    repair()

    _assert_released(runner, handle, description, f"once {case} is repaired")
    assert _sessions(log) == []
    _assert_checkout_gone(tmp_path, repo, f"once {case} is repaired")
    assert _kept(repo) == before


@pytest.mark.parametrize(
    ("states", "keep_process"),
    [
        pytest.param(["working"], True, id="working"),
        pytest.param(["working"], False, id="working-without-process"),
        pytest.param(["blocked"], True, id="blocked"),
        pytest.param(["paused"], False, id="unrecognized"),
        pytest.param(["done", "working"], True, id="one-of-two-working"),
    ],
)
@pytest.mark.parametrize("over", ["done", "stopped", "failed"])
def test_release_refuses_while_running(tmp_path, signals, states, keep_process, over):
    """FR-006: while any session of the order is not over, release touches nothing and raises."""
    repo, wrapper, log, handle, description = _launched_with_work(tmp_path)
    (entry,) = _sessions(log)
    second = "00000000" if handle != "00000000" else "11111111"
    process = {"pid": 999999, "status": "busy"} if keep_process else {}
    sessions = [
        {**entry, **process, "id": session_id, "state": state}
        for session_id, state in zip([handle, second], states)
    ]
    _write_sessions(log, sessions)
    before = _kept(repo)
    runner = _runner(tmp_path, wrapper)

    result, raised = _try(runner.release, ORDER_ID, handle, description)

    _assert_bare_runner_error(raised, result, f"release of a {states} session")
    ran = _stops_and_removals(log)
    assert ran == [], (
        f"release must run neither `stop` nor `rm` while a session is {states}, ran {ran}"
    )
    assert _sessions(log) == sessions
    _assert_checkout_kept(tmp_path, f"release of a {states} session")
    assert os.path.realpath(_checkout(tmp_path)) in _worktrees(repo)
    assert _kept(repo) == before

    # The refusal is about the state alone: the same sessions, once over, are released.
    # Only a `done` session still lists a process (s7-findings.md Q1).
    dropped = () if over == "done" else ("pid", "status")
    _write_sessions(
        log,
        [
            {**{k: v for k, v in s.items() if k not in dropped}, "state": over}
            for s in sessions
        ],
    )

    _assert_released(runner, handle, description, f"once every session is {over}")
    assert _sessions(log) == []
    _assert_checkout_gone(tmp_path, repo, f"once every session is {over}")


@pytest.mark.parametrize("case", [*_SYMLINKS])
def test_release_refuses_symlinks(tmp_path, signals, case):
    """FR-006, FR-007: a linked root, order directory or checkout is refused before any command."""
    repo, wrapper, log, handle, description = _launched_with_work(tmp_path)
    git, git_log = make_git_logger(tmp_path)
    runner = _runner(tmp_path, wrapper, git=str(git))
    # The real directory moves outside and a link takes its place.
    link = _SYMLINKS[case](tmp_path)
    moved = tmp_path / "outside-the-root"
    link.rename(moved)
    link.symlink_to(moved, target_is_directory=True)
    files_before = snapshot(moved)
    listing = _sessions(log)
    # The session lists the checkout where it now resolves, so that a listing made through the
    # link finds it and there is something a late check could stop.
    resolved = os.path.realpath(_checkout(tmp_path))
    _write_sessions(log, [{**entry, "cwd": resolved} for entry in listing])
    sessions_before = _sessions(log)
    entries = tmp_path / "source-repo" / ".git" / "worktrees"
    entries_before = sorted(os.listdir(entries))
    before = _kept(repo)

    result, raised = _try(runner.release, ORDER_ID, handle, description)

    _assert_bare_runner_error(raised, result, f"release with {case}")
    ran = _stops_and_removals(log)
    assert ran == [], f"release with {case} must run no `stop` or `rm`, ran {ran}"
    assert not git_log.exists(), (
        f"release with {case} must run no git command, ran {git_log.read_text()}"
    )
    assert link.is_symlink() and diff(files_before, snapshot(moved)) == {
        "added": [],
        "changed": [],
        "removed": [],
    }, f"release with {case} must change nothing behind the link"
    assert _sessions(log) == sessions_before
    assert sorted(os.listdir(entries)) == entries_before
    assert _kept(repo) == before

    link.unlink()
    moved.rename(link)
    _write_sessions(log, listing)

    _assert_released(runner, handle, description, f"once {case} is repaired")
    assert _sessions(log) == [], "the release after the repair must remove the session"
    assert git_log.exists(), (
        "the release after the repair must remove the worktree with git"
    )
    _assert_checkout_gone(tmp_path, repo, f"once {case} is repaired")
