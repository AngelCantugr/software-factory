"""A takeover after `sf` was killed mid-command, and what else must hold around it (009 FR-011).

The takeover test uses the real CLI composition, so it needs the real ``sandbox-exec`` and must run
outside any other sandbox. Only processes started by that test are looked up or signalled: the
killed `sf`, its verification command and that command's child. The other tests start no command.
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
from software_factory.errors import FactoryError, ReasonCode
from software_factory.runner import Outputs, Poll
from software_factory.verifiers import local_git
from tests.fakes.runner import FakeRunner
from tests.fakes.verifier import PassthroughConfinement
from tests.integration.test_local_git_verifier import (
    _adapter,
    _commit,
    _git,
    _new_repo,
    _still_alive,
)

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


def _dispatched_order(tmp_path, monkeypatch, command: list[str]):
    """A dispatched order of the real composition with a stand-in runner that reports it finished."""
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
    return core, order_id, repo, log


def test_takeover_sweeps_old_marker(tmp_path, monkeypatch, capsys):
    """FR-011: a crashed run's processes are gone before the next status call runs the command."""
    linger_until = int(time.time()) + 15
    command = ["/usr/bin/perl", "-e", _LINGERING_COMMAND.format(linger_until=linger_until)]
    core, order_id, repo, log = _dispatched_order(tmp_path, monkeypatch, command)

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

        # Looked at as the rerun's command is built: its own sweep has not happened yet.
        alive_at_rerun = []
        real_build_argv = confinement.build_argv

        def build_argv(argv, **paths):
            # A run's marker, not the self-test's, which is built the same way.
            if Path(paths["marker"]).name.startswith("marker-"):
                alive_at_rerun.append(_still_alive([leader, child]))
            return real_build_argv(argv, **paths)

        monkeypatch.setattr(confinement, "build_argv", build_argv)
        cli.main(["order", "status", order_id])
        out = capsys.readouterr().out

        assert alive_at_rerun == [[]], (
            f"FR-011: the crashed run's processes must be gone before the rerun's command starts; "
            f"alive at each rerun command: {alive_at_rerun}; printed {out!r}"
        )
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


class _UnavailableConfinement(PassthroughConfinement):
    """A self-test that fails, as inside another sandbox; records what is swept nonetheless."""

    def __init__(self) -> None:
        super().__init__()
        self.swept: list[str] = []

    def self_test(self) -> None:
        raise FactoryError(ReasonCode.CONFINEMENT_UNAVAILABLE)

    def sweep(self, marker) -> None:
        self.swept.append(str(marker))


def test_clean_sweeps_nothing_under_a_failing_self_test(tmp_path):
    """FR-011: where a sweep cannot find processes, clean() makes none and keeps every marker."""
    root = tmp_path / "verify-root"
    root.mkdir(mode=0o700)
    markers = [root / order_id / "marker-old" for order_id in ("order-1", "order-2")]
    for marker in markers:
        marker.parent.mkdir(mode=0o700)
        marker.touch()
        Path(f"{marker}.not").touch()
    unavailable = _UnavailableConfinement()
    verifier = _adapter(tmp_path, "clean() needs a passing self-test", confinement=unavailable)

    # Its own order refuses; another order's leftovers are passed over without a refusal.
    with pytest.raises(FactoryError) as refused:
        verifier.clean("order-1")
    assert refused.value.code is ReasonCode.CONFINEMENT_UNAVAILABLE
    verifier.clean("order-3")

    assert unavailable.swept == [], "nothing may be swept under a failing self-test"
    assert all(marker.is_file() for marker in markers), "every marker must be kept for later"


def test_another_factory_error_of_the_verifier_is_outputs_unavailable(tmp_path, monkeypatch):
    """FR-011: only the two confinement refusals of the verifier reach the caller as their own."""
    core, order_id, _repo, _log = _dispatched_order(tmp_path, monkeypatch, ["/usr/bin/true"])
    core.observe_order(cli.CORE, order_id)
    cleaned = []

    def clean(self, order_id):
        cleaned.append(order_id)
        raise FactoryError(ReasonCode.INVALID_TRANSITION)

    monkeypatch.setattr(local_git.LocalGitVerifier, "clean", clean)

    with pytest.raises(FactoryError) as refused:
        core.verify_order(cli.CORE, order_id)

    assert cleaned == [order_id], "setup: the refusal must come from the verifier"
    assert refused.value.code is ReasonCode.OUTPUTS_UNAVAILABLE
    assert core.get_verification(cli.CORE, order_id)["verification"] is None


def test_leftover_directory_of_another_uid_is_left_alone(tmp_path, monkeypatch):
    """FR-011: a command directory is removed only when the caller owns it."""
    scratch = tmp_path / "scratch-parent"
    leftover = scratch / "sf-prefix-left"
    (leftover / "work").mkdir(parents=True)
    monkeypatch.setattr(local_git, "_SCRATCH_PARENT", str(scratch))

    # Without privileges a directory cannot be given away, so the caller's uid changes instead.
    with monkeypatch.context() as patched:
        other_uid = os.getuid() + 1
        patched.setattr(os, "getuid", lambda: other_uid)
        local_git._remove_scratch("sf-prefix-")
    assert (leftover / "work").is_dir(), "another user's directory must be left as it is"

    local_git._remove_scratch("sf-prefix-")
    assert not leftover.exists(), "setup: the caller's own directory of that name is removed"
