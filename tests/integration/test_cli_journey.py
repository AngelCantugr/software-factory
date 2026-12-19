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

    status, new, text = _sf(capsys, "order", "new", "--intent", "Add health", "--brief", "Do it", "--verify", "pytest")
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
