"""`sf order dispatch`: the gate that runs before the core is called (007 FR-004, FR-009, SC-002).

Seams assumed for the implementer (plan-sourced: contracts/cli.md "`order dispatch` checks, in this
order", tasks.md T126-T137):

* Everything is driven through ``cli.main(["order", "dispatch", ID])``; the tests bind no function of
  ``cli_dispatch`` itself, so its internal API is the implementer's choice. The gate must read
  ``sys.stdin`` / ``sys.stdout`` and ``os.environ`` at call time (not at import) and may use ``input()``.
* The runner marker walk calls ``claude_local_control._parent_pid`` and ``_proc_directories`` /
  ``_lsof_directories`` through the module (``claude_local_control._parent_pid(...)``), so patching
  those names takes effect. The runner root is ``<data dir>/runners`` (``runner_home.RUNNERS_DIR_NAME``).
* The password-database home is ``config.pw_home()`` (``pwd.getpwuid``), never ``HOME``.
* The probe is the real ``runner_home.probe``; the tests replace only ``subprocess.run`` for a ``claude``
  argv (never the real binary) and let every other command (git) through.
* ``cli._runners(data_dir, settings)`` is the runner-building seam; it is replaced by the fake runner.
* Output is ``key=value`` lines; a refusal prints ``code=<CODE>`` and exits 2.
"""

import io
import json
import os
import subprocess
import sys
from types import SimpleNamespace

import pytest

from software_factory import cli, runner_home
from software_factory.core import OrderCore
from software_factory.runners import claude_local_control
from software_factory.runners._proc import RunnerError
from tests.fakes.runner import FakeRunner
from tests.support.raw_db import raw

RUNNER_ID = "claude@local"
_REAL_RUNNERS = cli._runners  # captured at import, before any fixture replaces it
ASK = "Bash(sf order dispatch:*)"
ORDER_ID_RE = r"ord_[0-9a-f]{16}"


def _git(cwd, *argv):
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com",
        "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.com",
        "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_SYSTEM": "/dev/null",
    }
    done = subprocess.run(
        ["git", "-c", "commit.gpgsign=false", *argv], cwd=cwd, env=env, check=True, capture_output=True, text=True
    )
    return done.stdout.strip()


class Stdin:
    """A stdin double: counts reads, and remembers what had been printed when the first read came."""

    def __init__(self, text, tty, out):
        self.text, self.tty, self.out = text, tty, out
        self.reads = 0
        self.printed_before_read = None

    def isatty(self):
        return self.tty

    def _read(self):
        self.reads += 1
        if self.printed_before_read is None:
            self.printed_before_read = self.out.getvalue()
        return self.text + "\n"

    def readline(self, *args):
        return self._read()

    def read(self, *args):
        return self._read()

    def __iter__(self):
        return iter([self._read()])


class Stdout(io.StringIO):
    def __init__(self, tty):
        super().__init__()
        self.tty = tty

    def isatty(self):
        return self.tty


def _fields(text):
    out = {}
    for line in text.splitlines():
        key, sep, value = line.partition("=")
        if sep and key.isidentifier() and key.islower() and " " not in value:
            out[key] = value
    return out


def _squash(text):
    return " ".join(text.split())


@pytest.fixture
def world(tmp_path, monkeypatch, capsys):
    """A repo (cwd), a data dir with config, a fake pw home, the fake runner, a fake `claude`, one sealed order."""
    for name in ("SF_RUNNER_CONTEXT", "CLAUDECODE", "SF_RUNNER_ROOT"):
        monkeypatch.delenv(name, raising=False)
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q")
    (repo / "README.md").write_text("hello\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "c")
    home = tmp_path / "sfhome"
    home.mkdir()
    pw_home = tmp_path / "pwhome"
    (pw_home / ".claude").mkdir(parents=True)
    runner = home / "runner-home"
    (runner / ".claude").mkdir(parents=True)
    creds = runner / ".claude" / ".credentials.json"
    creds.write_text("{}")
    creds.chmod(0o600)
    (home / "config.json").write_text(
        json.dumps({"default_model": "model-x", "runner_home": str(runner), "artefact_root": str(home / "artefacts")})
    )
    (pw_home / ".claude" / "settings.json").write_text(json.dumps({"permissions": {"ask": [ASK]}}))
    monkeypatch.setenv("SF_HOME", str(home))
    monkeypatch.setenv("HOME", str(pw_home))
    monkeypatch.setattr("pwd.getpwuid", lambda uid: SimpleNamespace(pw_dir=str(pw_home), pw_name="sfuser"))
    monkeypatch.chdir(repo)

    log = tmp_path / "runner.jsonl"
    log.touch()
    fake = FakeRunner(log)
    monkeypatch.setattr(cli, "_runners", lambda data_dir, settings: {RUNNER_ID: fake})

    w = SimpleNamespace(
        repo=repo, home=home, pw_home=pw_home, runner=runner, fake=fake, log=log, tmp=tmp_path,
        capsys=capsys, runner_root=home / "runners", claude=SimpleNamespace(mode="ready", calls=[]), monkeypatch=monkeypatch,
    )

    real_run = subprocess.run

    def run(cmd, *args, **kwargs):
        if isinstance(cmd, (list, tuple)) and cmd and cmd[0] == "claude":
            w.claude.calls.append(list(cmd))
            if w.claude.mode == "timeout":
                raise subprocess.TimeoutExpired(cmd, 60)
            if w.claude.mode == "401":
                return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="API Error: 401 invalid credentials")
            return subprocess.CompletedProcess(cmd, 0, stdout="READY\n", stderr="")
        return real_run(cmd, *args, **kwargs)

    monkeypatch.setattr(subprocess, "run", run)
    set_ancestry(w)
    w.order_id, w.hash = new_order(w, seal=True)
    return w


def set_ancestry(w, *, under_root=False, parent_error=None, directories_error=None):
    """Replace the process-ancestry reads: a fixed chain of ancestors, one optionally working under the runner root."""
    me, parent = os.getpid(), os.getppid()
    chain = {me: parent, parent: 4_000_001, 4_000_001: 4_000_002, 4_000_002: None}
    elsewhere = str(w.tmp / "elsewhere")
    directories = {
        me: elsewhere, parent: elsewhere, 4_000_001: elsewhere,
        4_000_002: str(w.runner_root / "ord_0000000000000009" / "checkout") if under_root else elsewhere,
        # Not an ancestor: working under the runner root proves nothing about this process.
        9_000_001: str(w.runner_root / "ord_000000000000000a"),
    }

    def parent_pid(pid):
        if parent_error is not None:
            raise parent_error
        return chain.get(pid)

    def proc_directories():
        if directories_error is not None:
            raise directories_error
        return dict(directories)

    mp = w.monkeypatch
    mp.setattr(claude_local_control, "_parent_pid", parent_pid)
    mp.setattr(claude_local_control, "_proc_directories", proc_directories)
    mp.setattr(claude_local_control, "_lsof_directories", lambda env: proc_directories())


def new_order(w, *, seal):
    """`order new` (and `order seal`) through the CLI; returns (order_id, sealed request hash or None)."""
    assert cli.main(["order", "new", "--intent", "T", "--brief", "B", "--verify", "V", "--report", "report.md", "--json"]) == 0
    order_id = None
    for line in reversed(_stdout_lines(w)):
        order_id = line.get("order_id") or order_id
        if order_id:
            break
    request_hash = None
    if seal:
        assert cli.main(["order", "seal", order_id, "--json"]) == 0
        request_hash = [line for line in _stdout_lines(w) if "request_hash" in line][-1]["request_hash"]
    return order_id, request_hash


def _stdout_lines(w):
    text = w.capsys.readouterr().out
    return [json.loads(line) for line in text.splitlines() if line.startswith("{")]


def state(w):
    """Everything a refused dispatch must leave alone: statuses, event rows, approvals, runner calls."""
    with raw(w.home) as conn:
        statuses = dict(conn.execute("SELECT order_id, status FROM orders").fetchall())
        events = conn.execute("SELECT order_id, seq, type, reason FROM events ORDER BY order_id, seq").fetchall()
    core = OrderCore(w.home, {RUNNER_ID: w.fake})
    approvals = {oid: core._store.read_order(oid)["approval"] for oid in statuses}
    core._store.close()
    return SimpleNamespace(statuses=statuses, events=events, approvals=approvals, runner_log=w.log.read_text())


def dispatch(w, order_id=None, *, env=None, stdin_text="", stdin_tty=False, stdout_tty=False):
    """Run `sf order dispatch` with the given environment and terminal doubles; returns the observed result."""
    for name, value in (env or {}).items():
        w.monkeypatch.setenv(name, value)
    out = Stdout(stdout_tty)
    stdin = Stdin(stdin_text, stdin_tty, out)
    original = sys.stdout
    w.monkeypatch.setattr(sys, "stdin", stdin)
    w.monkeypatch.setattr(sys, "stdout", out)
    try:
        status = cli.main(["order", "dispatch", order_id or w.order_id])
    finally:
        w.monkeypatch.setattr(sys, "stdout", original)
    err = w.capsys.readouterr().err
    text = out.getvalue()
    assert "Traceback" not in text + err, "FR-007: no traceback"
    return SimpleNamespace(status=status, text=text, err=err, fields=_fields(text), stdin=stdin)


def assert_refused(w, result, code, why):
    assert result.status == 2, f"{why}: must exit 2, got {result.status}: {result.text!r}"
    assert result.fields.get("code") == code, f"{why}: must print code={code}; got {result.text!r}"
    assert w.fake.launch_count(w.order_id) == 0, f"{why}: 0 launches"


def assert_untouched(w, before, why):
    after = state(w)
    assert after.statuses == before.statuses, f"{why}: 0 status changes; {before.statuses} -> {after.statuses}"
    assert after.events == before.events, f"{why}: nothing recorded (no event rows added); got {after.events}"
    assert after.approvals == before.approvals, f"{why}: the approval must not be consumed; got {after.approvals}"
    assert after.runner_log == before.runner_log, f"{why}: the runner is not called at all"


CLAUDE_CODE = {"CLAUDECODE": "1"}


# --- T126 -------------------------------------------------------------------------------------------


@pytest.mark.parametrize("marker", ["env", "home", "ancestor"])
def test_runner_markers_refuse(world, marker):
    # FR-004, SC-002; US2 scenario 5 (plan-sourced: contracts/cli.md step 1).
    # Every other check would pass (Claude Code path, rule installed, probe ready), so only the marker refuses.
    env = dict(CLAUDE_CODE)
    if marker == "env":
        env["SF_RUNNER_CONTEXT"] = "1"
    elif marker == "home":
        env["HOME"] = str(world.tmp / "runner-like-home")
    else:
        set_ancestry(world, under_root=True)
    before = state(world)

    result = dispatch(world, env=env)

    why = f"FR-004/SC-002: marker {marker}"
    assert_refused(world, result, "RUNNER_CONTEXT", why)
    assert_untouched(world, before, why)
    assert world.claude.calls == [], f"{why}: the marker check runs before the probe, so claude is never started"
    assert result.stdin.reads == 0, f"{why}: nothing is read from stdin"


@pytest.mark.parametrize(
    "ancestry",
    [
        {"parent_error": PermissionError(13, "denied")},
        {"directories_error": RunnerError()},
        {"directories_error": OSError(5, "io")},
    ],
    ids=["parent-unreadable", "scan-failed", "scan-oserror"],
)
def test_unreadable_ancestry_is_not_a_marker(world, ancestry):
    # FR-004 (contracts/cli.md step 1: "an unreadable ancestry is not a marker"): dispatch goes ahead.
    set_ancestry(world, **ancestry)

    result = dispatch(world, env=CLAUDE_CODE)

    assert result.status == 0, f"FR-004: an unreadable ancestry must not refuse; got {result.status}: {result.text!r}"
    assert result.fields.get("status") == "running", f"FR-004: the order must launch; got {result.text!r}"
    assert world.fake.launch_count(world.order_id) == 1, "FR-004: exactly one launch"


# --- T128 -------------------------------------------------------------------------------------------


def _unset(w):
    cfg = json.loads((w.home / "config.json").read_text())
    del cfg["runner_home"]
    (w.home / "config.json").write_text(json.dumps(cfg))


@pytest.mark.parametrize(
    ("case", "code"),
    [
        ("unset", "RUNNER_HOME_UNSET"),
        ("unsafe", "RUNNER_HOME_UNSAFE"),
        ("401", "RUNNER_AUTH_MISSING"),
        ("timeout", "RUNNER_PROBE_FAILED"),
    ],
)
def test_runner_home_and_probe_prechecks(world, case, code):
    # FR-004, FR-009; edge case "login has lapsed" (plan-sourced: contracts/cli.md step 2).
    if case == "unset":
        _unset(world)
    elif case == "unsafe":
        (world.runner / ".ssh").mkdir()
    else:
        world.claude.mode = case
    before = state(world)

    # A terminal that would approve: any prompt would succeed, so a refusal here proves none was shown.
    result = dispatch(world, env={}, stdin_text=world.order_id, stdin_tty=True, stdout_tty=True)

    why = f"FR-004/FR-009: {case}"
    assert_refused(world, result, code, why)
    assert_untouched(world, before, why)
    assert result.stdin.reads == 0, f"{why}: refused before any prompt, so nothing is read from stdin"
    assert world.order_id not in result.text.replace(f"order_id={world.order_id}", ""), (
        f"{why}: no prompt text showing the order id may be printed; got {result.text!r}"
    )
    if case in ("unset", "unsafe"):
        assert world.claude.calls == [], f"{why}: the probe never runs against an unset or unsafe home"
    else:
        assert len(world.claude.calls) == 1, f"{why}: the real probe runs once; got {world.claude.calls}"
    if case == "401":
        sign_in = _squash(runner_home.SIGN_IN_TEMPLATE.format(home=world.runner))
        assert sign_in in _squash(result.text), (
            f"FR-009: RUNNER_AUTH_MISSING must print the sign-in step for the runner home; got {result.text!r}"
        )


# --- T130 -------------------------------------------------------------------------------------------


def test_operator_prompt_source_and_rule_checks(world):
    # FR-004, SC-002; US1 scenarios 3 and 11 (plan-sourced: contracts/cli.md step 3).
    # An unrelated process under the runner root (not an ancestor) is no marker.
    result = dispatch(world, env=CLAUDE_CODE, stdin_text=world.order_id, stdin_tty=True, stdout_tty=True)
    assert result.status == 0, f"FR-004: ask rule present, no conflict: must dispatch; got {result.status}: {result.text!r}"
    assert result.fields.get("approval_source") == "operator_prompt", f"FR-004: source operator_prompt; got {result.text!r}"
    assert result.fields.get("order_id") == world.order_id and result.fields.get("status") == "running", result.text
    assert result.stdin.reads == 0, "FR-004: on the Claude Code path nothing is read from stdin"
    assert state(world).approvals[world.order_id]["source"] == "operator_prompt", "FR-004: the stored source"

    ask = {"permissions": {"ask": [ASK]}}
    cases = {
        "ask rule missing": ("user", {"permissions": {"ask": []}}),
        "user allow": ("user", {"permissions": {"ask": [ASK], "allow": ["Bash(uv run:*)"]}}),
        "repo settings allow": ("repo", {"permissions": {"allow": ["Bash"]}}),
        "repo local allow": ("local", {"permissions": {"allow": ["Bash(sf order:*)"]}}),
    }
    for name, (scope, content) in cases.items():
        order_id, _ = new_order(world, seal=True)
        user_file = world.pw_home / ".claude" / "settings.json"
        user_file.write_text(json.dumps(ask))
        repo_dir = world.repo / ".claude"
        repo_dir.mkdir(exist_ok=True)
        for leftover in repo_dir.iterdir():
            leftover.unlink()
        target = {
            "user": user_file,
            "repo": repo_dir / "settings.json",
            "local": repo_dir / "settings.local.json",
        }[scope]
        target.write_text(json.dumps(content))
        before = state(world)

        refused = dispatch(world, order_id, env=CLAUDE_CODE, stdin_text=order_id, stdin_tty=True, stdout_tty=True)

        why = f"FR-004/SC-002: {name}"
        assert refused.status == 2, f"{why}: must exit 2, got {refused.status}: {refused.text!r}"
        assert refused.fields.get("code") == "PROMPT_RULE_MISSING", f"{why}: must print PROMPT_RULE_MISSING; got {refused.text!r}"
        assert_untouched(world, before, why)
        assert world.fake.launch_count(order_id) == 0, f"{why}: 0 launches"
        assert refused.stdin.reads == 0, f"{why}: nothing is read from stdin"


# --- T132 -------------------------------------------------------------------------------------------


def test_operator_terminal_source(world):
    # FR-004, SC-002; US1 scenario 6 (plan-sourced: contracts/cli.md step 4).
    # No CLAUDECODE: the ask rule is not consulted, so a missing one must not matter here.
    (world.pw_home / ".claude" / "settings.json").write_text("{}")
    before = state(world)

    for name, text, stdin_tty, stdout_tty in [
        ("typed text differs", "yes", True, True),
        ("typed text is another order's id", "ord_ffffffffffffffff", True, True),
        ("stdin not a terminal", world.order_id, False, True),
        ("stdout not a terminal", world.order_id, True, False),
    ]:
        refused = dispatch(world, None, env={}, stdin_text=text, stdin_tty=stdin_tty, stdout_tty=stdout_tty)
        why = f"FR-004/SC-002: {name}"
        assert refused.status == 2, f"{why}: must exit 2, got {refused.status}: {refused.text!r}"
        assert refused.fields.get("code") == "PROMPT_REQUIRED", f"{why}: must print PROMPT_REQUIRED; got {refused.text!r}"
        assert_untouched(world, before, why)
        assert world.fake.launch_count(world.order_id) == 0, f"{why}: 0 launches"

    result = dispatch(world, env={}, stdin_text=world.order_id, stdin_tty=True, stdout_tty=True)

    assert result.status == 0, f"FR-004: the typed order id approves; got {result.status}: {result.text!r}"
    assert result.fields.get("approval_source") == "operator_terminal", f"FR-004: source operator_terminal; got {result.text!r}"
    assert result.fields.get("status") == "running", f"FR-004: the order launches; got {result.text!r}"
    assert result.stdin.reads == 1, f"FR-004: exactly one line is read; got {result.stdin.reads}"
    prompt = result.stdin.printed_before_read
    assert prompt is not None and world.order_id in prompt, (
        f"FR-004: the prompt must show the order id before reading; got {prompt!r}"
    )
    hex12 = world.hash.rpartition(":")[2][:12]  # the sealed hash is "sha256:<64 hex>"; the prompt shows hex only
    assert len(hex12) == 12 and hex12 in prompt, (
        f"FR-004: the prompt must show the first 12 hex characters {hex12!r} of the sealed hash; got {prompt!r}"
    )
    assert state(world).approvals[world.order_id]["source"] == "operator_terminal", "FR-004: the stored source"


# --- T134 -------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("case", "code"),
    [("second", "ALREADY_DISPATCHED"), ("draft", "NOT_SEALED"), ("cancelled", "ORDER_CANCELLED")],
)
def test_non_sealed_order_gets_the_core_refusal(world, case, code):
    # FR-004; US1 scenario 5 (plan-sourced: contracts/cli.md step 0).
    launches = 0
    if case == "second":
        first = dispatch(world, env=CLAUDE_CODE)
        assert first.status == 0, f"test setup: first dispatch must work; got {first.text!r}"
        order_id, launches = world.order_id, 1
    elif case == "draft":
        order_id, _ = new_order(world, seal=False)
    else:
        order_id, _ = new_order(world, seal=True)
        core = OrderCore(world.home, {RUNNER_ID: world.fake})
        core.cancel_order("operator", order_id)
        core._store.close()
    world.claude.mode = "401"  # steps 2-4 would each refuse differently if they ran
    world.claude.calls.clear()
    before = state(world)

    result = dispatch(world, order_id, env={}, stdin_text="", stdin_tty=False)

    why = f"FR-004: {case}"
    assert result.status == 2, f"{why}: must exit 2, got {result.status}: {result.text!r}"
    assert result.fields.get("code") == code, f"{why}: must print the core's {code}, not a gate code; got {result.text!r}"
    assert result.stdin.reads == 0, f"{why}: no prompt is read"
    assert world.claude.calls == [], f"{why}: step 2 (the probe) is skipped"
    assert world.fake.launch_count(order_id) == launches, f"{why}: nothing new launched"
    after = state(world)
    assert after.statuses == before.statuses, f"{why}: status unchanged"
    assert after.approvals == before.approvals, f"{why}: approval unchanged"
    added = [row[2:] for row in after.events if row not in before.events and row[0] == order_id]
    assert added == [("dispatch_refused", code)], f"{why}: the core's one dispatch_refused({code}) event; got {added}"


def test_marker_check_runs_before_the_core_refusal(world):
    # FR-004 (contracts/cli.md step 0: "Step 1 still runs first"): a draft under a runner marker is
    # RUNNER_CONTEXT and the core is never asked, so no dispatch_refused event appears.
    order_id, _ = new_order(world, seal=False)
    before = state(world)

    result = dispatch(world, order_id, env={"SF_RUNNER_CONTEXT": "1"})

    assert result.status == 2 and result.fields.get("code") == "RUNNER_CONTEXT", (
        f"FR-004: the marker check must refuse first; got {result.status}: {result.text!r}"
    )
    assert state(world).events == before.events, "FR-004: no dispatch_refused event when the marker refuses"


# --- T196 -------------------------------------------------------------------------------------------


@pytest.mark.parametrize("case", ["runner-root", "subdirectory", "unset-home"])
def test_gate_follow_ups(world, case):
    # FR-004 (plan-sourced: contracts/cli.md step 1 and step 3 "the current repository's
    # .claude/settings.json").
    if case == "runner-root":
        from software_factory import config

        settings = config.load(world.home)
        runner = _REAL_RUNNERS(world.home, settings)[RUNNER_ID]
        assert runner._root == world.runner_root, (
            f"FR-004: the real runner's root must be <data dir>/runners, the directory the marker check "
            f"watches; got {runner._root}"
        )
        return

    before = state(world)
    if case == "subdirectory":
        (world.repo / ".claude").mkdir()
        (world.repo / ".claude" / "settings.json").write_text(json.dumps({"permissions": {"allow": ["Bash(uv run:*)"]}}))
        sub = world.repo / "sub"
        sub.mkdir()
        world.monkeypatch.chdir(sub)
        result = dispatch(world, env=CLAUDE_CODE)
        code = "PROMPT_RULE_MISSING"
    else:
        world.monkeypatch.delenv("HOME")
        result = dispatch(world, env=CLAUDE_CODE)
        code = "RUNNER_CONTEXT"

    why = f"FR-004: {case}"
    assert result.status == 2, f"{why}: must exit 2, got {result.status}: {result.text!r}"
    assert result.fields.get("code") == code, f"{why}: must print code={code}; got {result.text!r}"
    assert_untouched(world, before, why)
    assert world.fake.launch_count(world.order_id) == 0, f"{why}: 0 launches"


# --- T198 -------------------------------------------------------------------------------------------

_DUBIOUS = subprocess.CalledProcessError(128, ["git"], stderr="fatal: detected dubious ownership in repository")
_NOT_A_REPO = subprocess.CalledProcessError(
    128, ["git"], stderr="fatal: not a git repository (or any of the parent directories): .git"
)


def _git_fails(w, error):
    """Make `git rev-parse --show-toplevel` raise ``error``; every other command (the claude probe too) is untouched."""
    inner = subprocess.run

    def run(cmd, *args, **kwargs):
        if isinstance(cmd, (list, tuple)) and cmd and cmd[0] == "git":
            raise error
        return inner(cmd, *args, **kwargs)

    w.monkeypatch.setattr(subprocess, "run", run)


@pytest.mark.parametrize(
    ("case", "error", "in_repo", "conflict", "outcome"),
    [
        ("dubious ownership", _DUBIOUS, True, True, "refused"),
        ("git times out", subprocess.TimeoutExpired(["git"], 5), True, True, "refused"),
        ("git missing", FileNotFoundError(2, "No such file", "git"), True, True, "refused"),
        ("git fails, clean repo", _DUBIOUS, True, False, "refused"),
        ("git says not a repository, conflict in cwd", _NOT_A_REPO, False, True, "refused"),
        ("git says not a repository, clean cwd", _NOT_A_REPO, False, False, "dispatched"),
        ("real non-git directory, conflict in cwd", None, False, True, "refused"),
        ("real non-git directory, clean cwd", None, False, False, "dispatched"),
    ],
)
def test_repository_root_failures(world, case, error, in_repo, conflict, outcome):
    # FR-004 (plan-sourced: contracts/cli.md step 3, "the current repository's .claude/settings.json"):
    # a git failure other than "not a git repository" must not let an unscanned repository through; outside
    # any repository the working directory is the scanned scope.
    allow = json.dumps({"permissions": {"allow": ["Bash(uv run:*)"]}})
    if in_repo:
        (world.repo / ".claude").mkdir()
        (world.repo / ".claude" / "settings.json").write_text(allow)
        cwd = world.repo / "sub"
    else:
        cwd = world.tmp / "plain"
        if conflict:
            (cwd / ".claude").mkdir(parents=True)
            (cwd / ".claude" / "settings.json").write_text(allow)
    cwd.mkdir(parents=True, exist_ok=True)
    world.monkeypatch.chdir(cwd)
    if error is not None:
        _git_fails(world, error)
    before = state(world)

    result = dispatch(world, env=CLAUDE_CODE)

    why = f"FR-004: {case}"
    if outcome == "refused":
        assert result.status == 2, f"{why}: must exit 2, got {result.status}: {result.text!r}"
        assert result.fields.get("code") == "PROMPT_RULE_MISSING", f"{why}: must print PROMPT_RULE_MISSING; got {result.text!r}"
        assert_untouched(world, before, why)
        assert world.fake.launch_count(world.order_id) == 0, f"{why}: 0 launches"
    else:
        assert result.status == 0, f"{why}: must dispatch; got {result.status}: {result.text!r}"
        assert result.fields.get("approval_source") == "operator_prompt", f"{why}: source operator_prompt; got {result.text!r}"
        assert world.fake.launch_count(world.order_id) == 1, f"{why}: one launch"
