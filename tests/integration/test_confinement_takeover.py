"""A takeover after `sf` was killed mid-command (009 FR-011).

Uses the real CLI composition, so it needs the real ``sandbox-exec`` and must run outside any other
sandbox. Only processes started by this test are looked up or signalled: the killed `sf`, its
verification command and that command's child.
"""

import os
import shlex
import signal
import subprocess
import sys
import time
from contextlib import suppress
from pathlib import Path

import pytest

from software_factory import cli, confinement
from software_factory.runner import Outputs, Poll
from tests.fakes.runner import FakeRunner
from tests.integration.test_local_git_verifier import _commit, _git, _new_repo, _still_alive

pytestmark = pytest.mark.macos

ROOT = Path(__file__).resolve().parents[2]

# `sf order status` in its own process, with the stand-in runner reporting a finished run.
_VICTIM = """
import sys
from software_factory import cli
from software_factory.runner import Outputs, Poll
from tests.fakes.runner import FakeRunner
log, repo, order_id = sys.argv[1:]
runner = FakeRunner(log)
runner.poll_returns(Poll("finished", None))
runner.collect_returns(Outputs("factory/x", repo))
cli._runners = lambda data_dir, settings: {"stub": runner}
sys.exit(cli.main(["order", "status", order_id]))
"""

# Until `linger_until`: start a child that leaves the group and session, and stay. Afterwards exit
# at once, so the takeover's own run of the command is quick.
_LINGERING_COMMAND = """
use POSIX;
exit 0 if time() >= {linger_until};
if (fork() == 0) {{ POSIX::setsid(); exec "/bin/sleep", "120"; }}
sleep 120;
"""


def _wait_for(what, probe, seconds=15):
    deadline = time.monotonic() + seconds
    while True:
        value = probe()
        if value:
            return value
        assert time.monotonic() < deadline, f"setup: no {what} within {seconds} s"
        time.sleep(0.05)


def _escaped_child(leader: int) -> int | None:
    """The child of `leader` that has made its own session, once there is one."""
    found = subprocess.run(
        ["/usr/bin/pgrep", "-P", str(leader)], capture_output=True, text=True, check=False
    )
    for pid in map(int, found.stdout.split()):
        with suppress(ProcessLookupError):
            if os.getpgid(pid) == pid:
                return pid
    return None


def test_takeover_sweeps_old_marker(tmp_path, monkeypatch, capsys):
    """FR-011: the processes of a crashed run are gone once the next status call has taken over."""
    for name in ("SF_RUNNER_CONTEXT", "SF_RUNNER_ROOT"):
        monkeypatch.delenv(name, raising=False)
    home = tmp_path / "operator-home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("SF_HOME", str(tmp_path / "data"))
    repo = _new_repo(tmp_path)
    (repo / "report.md").write_text("base\n")
    base = _commit(repo, "base")
    _git(repo, "checkout", "-q", "-b", "factory/x")
    (repo / "report.md").write_text("done\n")
    _commit(repo, "work")
    _git(repo, "checkout", "-q", "main")

    log = tmp_path / "runner.jsonl"
    log.touch()
    runner = FakeRunner(log)
    runner.poll_returns(Poll("finished", None))
    runner.collect_returns(Outputs("factory/x", str(repo)))
    monkeypatch.setattr(cli, "_runners", lambda data_dir, settings: {"stub": runner})
    core = cli._core()
    linger_until = int(time.time()) + 15
    command = ["/usr/bin/perl", "-e", _LINGERING_COMMAND.format(linger_until=linger_until)]
    order_id = core.create_order(
        "operator",
        {
            "intent": "Write the report",
            "brief": "Write report.md.",
            "repo": str(repo),
            "base_sha": base,
            "runner_id": "stub",
            "launch_description": {"model": "model-x", "args": []},
            "deliverable_predicate": {
                "branch": "factory/x",
                "min_commits_past_base": 1,
                "verify": [{"cmd": shlex.join(command), "expect": "0"}],
                "tasks": [],
                "pr": "optional",
                "report_path": "report.md",
            },
            "memories": [],
            "conventions": "",
        },
    )
    request_hash = core.seal_order("operator", order_id)
    core.dispatch("operator", order_id, {"request_hash": request_hash, "source": "operator_signal"})

    victim_env = {**os.environ, "PYTHONPATH": os.pathsep.join((str(ROOT / "src"), str(ROOT)))}
    victim = subprocess.Popen(
        [sys.executable, "-c", _VICTIM, str(log), str(repo), order_id],
        cwd=ROOT,
        env=victim_env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    started = {}
    try:
        def command_pid():
            claim = core._store.read_claim(order_id)
            return claim and claim["command_pgid"]

        leader = _wait_for("running verification command", command_pid)
        started[leader] = confinement._start_time(leader)
        child = _wait_for("escaped child of the command", lambda: _escaped_child(leader))
        started[child] = confinement._start_time(child)

        victim.kill()
        victim.wait()
        assert _still_alive([leader]) == [leader] and _still_alive([child]) == [child], (
            "setup: the command and its child must outlive the killed sf"
        )
        time.sleep(max(0.0, linger_until + 1 - time.time()))

        cli.main(["order", "status", order_id])
        out = capsys.readouterr().out

        alive = _still_alive([leader, child])
        assert alive == [], (
            f"FR-011: the status call that takes over must sweep the crashed run's processes; "
            f"command {leader} and escaped child {child}, still alive: {alive}; printed {out!r}"
        )
    finally:
        if victim.poll() is None:
            victim.kill()
            victim.wait()
        for pid, start in started.items():
            if start is not None and confinement._start_time(pid) == start:
                with suppress(ProcessLookupError):
                    os.kill(pid, signal.SIGKILL)
