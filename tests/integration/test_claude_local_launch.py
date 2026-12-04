"""Launch of a claude-local session: argument vector and environment (FR-005, FR-006, FR-007).

Expected values come from the spec and the task text, not from the runner:

* FR-005: the sealed brief is the prompt and the sealed model is the model.
* FR-006: user/project/local settings and MCP config are excluded (`--setting-sources ""`,
  `--strict-mcp-config`, S4 rows 7, 15, 24) and the session environment is only the allowlist
  `PATH`, `HOME`, `USER`.
* FR-007: the permission mode is the sealed one; no spend cap is passed (A-001, A-008).

The stand-in `claude` records its argv (without the program), its allowlisted environment and its cwd;
the wrapper additionally dumps the environment it was started with.
"""

import json
import os
import stat
import subprocess

from software_factory.runners._proc import RunnerError
from tests.integration._claude_local_helpers import (
    BRIEF,
    MODEL,
    ORDER_ID,
    launch_description,
    make_repo,
    make_runner,
    make_wrapper,
    start_calls,
)


def test_argv_has_isolation_flags_and_brief_after_separator(tmp_path):
    repo, sha = make_repo(tmp_path)
    wrapper, log, _ = make_wrapper(tmp_path)
    env = {"PATH": os.environ["PATH"], "HOME": str(tmp_path), "USER": "tester"}
    runner = make_runner(tmp_path, wrapper, env)

    handle = runner.launch(ORDER_ID, launch_description(repo, sha))

    started = start_calls(log)
    assert len(started) == 1, (
        f"launch must start exactly one --bg session, saw {len(started)}"
    )
    expected_argv = [
        "--bg",
        "--model", MODEL,
        "--permission-mode", "acceptEdits",
        "--setting-sources", "",
        "--strict-mcp-config",
        "-n", f"factory/{ORDER_ID}",
        "--",
        BRIEF,
    ]  # fmt: skip
    assert started[0]["argv"] == expected_argv, (
        "the start call must carry the sealed model and permission mode, exclude settings and MCP "
        "config, name the session factory/<order_id>, and put the brief after `--`"
    )
    assert started[0]["argv"].index("--") == len(expected_argv) - 2, (
        "the brief must be the single argument after the `--` separator, even when it looks like a flag"
    )
    assert not any("budget" in arg for arg in started[0]["argv"][:-1]), (
        "no --max-budget-usd or other budget flag may be passed (FR-007, A-008)"
    )
    worktree = os.path.realpath(tmp_path / "runner-root" / ORDER_ID / "work")
    assert os.path.realpath(started[0]["cwd"]) == worktree, (
        "the session must start with the order's worktree <root>/<order_id>/work as its cwd (FR-004)"
    )
    assert (tmp_path / "wrapper-argv0.txt").read_text() == str(wrapper), (
        "the runner must invoke the claude executable it was given, by its absolute path"
    )
    # Extra guard (FR-003 is not cited by this task): the handle is the started session's id.
    assert isinstance(handle, str) and handle, (
        "launch must return the id the CLI printed"
    )
    printed = json.loads((tmp_path / "stub.log.sessions").read_text())
    assert [s["id"] for s in printed] == [handle], (
        "the returned handle must be the started session's id"
    )


def test_sealed_model_beats_environment_and_env_is_allowlisted(tmp_path, monkeypatch):
    repo, sha = make_repo(tmp_path)
    wrapper, log, envfile = make_wrapper(tmp_path)
    env = {
        "PATH": os.environ["PATH"],
        "HOME": str(tmp_path),
        "USER": "tester",
        "ANTHROPIC_MODEL": "other",
        "ANTHROPIC_API_KEY": "sk-should-not-leak",
        "LOGNAME": "tester",
    }
    for name in ("ANTHROPIC_MODEL", "ANTHROPIC_API_KEY", "LOGNAME"):
        monkeypatch.setenv(
            name, env[name]
        )  # also in the real process, in case the runner reads it
    runner = make_runner(tmp_path, wrapper, env)

    runner.launch(ORDER_ID, launch_description(repo, sha))

    started = start_calls(log)
    assert len(started) == 1, (
        f"launch must start exactly one --bg session, saw {len(started)}"
    )
    argv = started[0]["argv"]
    assert argv[argv.index("--model") + 1] == MODEL, (
        "the sealed model must be passed as --model even when ANTHROPIC_MODEL is set (FR-005)"
    )
    assert started[0]["env"] == {
        "PATH": env["PATH"],
        "HOME": env["HOME"],
        "USER": "tester",
    }, "the stub's recorded environment must hold exactly PATH, HOME, USER (FR-006)"
    received = json.loads(envfile.read_text())
    received.pop(
        "LC_CTYPE", None
    )  # the Python wrapper's own locale coercion, not the runner's
    assert received == {"PATH": env["PATH"], "HOME": env["HOME"], "USER": "tester"}, (
        "the process the runner starts must receive only PATH, HOME, USER; "
        "ANTHROPIC_MODEL, ANTHROPIC_API_KEY and LOGNAME must be absent (FR-006)"
    )


def _git(cwd, *argv):
    env = {"PATH": os.environ["PATH"], "HOME": str(cwd)}
    return subprocess.run(
        ["git", *argv], cwd=cwd, env=env, check=True, capture_output=True, text=True
    ).stdout.strip()


def _mode(path):
    return stat.S_IMODE(os.lstat(path).st_mode)


def test_worktree_and_receipt_layout(tmp_path):
    """FR-004: checkout at base_sha on factory/<order_id> under a 0700 root; receipt per data-model."""
    repo, sha = make_repo(tmp_path)
    wrapper, _, _ = make_wrapper(tmp_path)
    env = {"PATH": os.environ["PATH"], "HOME": str(tmp_path), "USER": "tester"}
    runner = make_runner(tmp_path, wrapper, env)
    old_umask = os.umask(
        0
    )  # a permissive umask: modes must be set explicitly, not inherited
    try:
        handle = runner.launch(ORDER_ID, launch_description(repo, sha))
    finally:
        os.umask(old_umask)

    root = tmp_path / "runner-root"
    order_dir = root / ORDER_ID
    work = order_dir / "work"
    assert work.is_dir() and not work.is_symlink(), (
        "the worktree must be the directory <root>/<order_id>/work (FR-004)"
    )
    assert _git(work, "rev-parse", "HEAD") == sha, (
        "the worktree must be checked out at the sealed base_sha (FR-004)"
    )
    assert _git(work, "symbolic-ref", "--short", "HEAD") == f"factory/{ORDER_ID}", (
        "the worktree must have branch factory/<order_id> checked out (FR-004)"
    )
    assert _mode(root) == 0o700, (
        f"the factory-owned root must be mode 0700, got {_mode(root):04o} (FR-004)"
    )
    assert _mode(order_dir) == 0o700, (
        f"the order directory must be mode 0700, got {_mode(order_dir):04o} (FR-004, data-model)"
    )
    receipt = order_dir / "receipt.json"
    assert receipt.is_file(), (
        "launch must write <root>/<order_id>/receipt.json (FR-004, data-model)"
    )
    assert _mode(receipt) == 0o600, (
        f"receipt.json must be mode 0600, got {_mode(receipt):04o} (data-model)"
    )
    assert json.loads(receipt.read_text()) == {
        "order_id": ORDER_ID,
        "handle": handle,
        "base_sha": sha,
    }, (
        "receipt.json must hold exactly order_id, the returned handle and base_sha (data-model)"
    )


def _symlink_to_victim(case: str, base):
    """Prepare a runner root where one path component is a symlink to `victim`."""
    victim = base / "victim"
    victim.mkdir()
    root = base / "runner-root"
    if case == "root":
        root.symlink_to(victim, target_is_directory=True)
    else:
        root.mkdir(mode=0o700)
        if case == "order_dir":
            (root / ORDER_ID).symlink_to(victim, target_is_directory=True)
        else:
            (root / ORDER_ID).mkdir(mode=0o700)
            (root / ORDER_ID / "work").symlink_to(victim, target_is_directory=True)
    return victim, root


def test_symlinked_paths_refused(tmp_path):
    """FR-011: a symlinked root, order directory or work path is refused, never followed."""
    for case in ("root", "order_dir", "work"):
        base = tmp_path / case
        base.mkdir()
        repo, sha = make_repo(base)
        wrapper, log, _ = make_wrapper(base)
        env = {"PATH": os.environ["PATH"], "HOME": str(base), "USER": "tester"}
        runner = make_runner(base, wrapper, env)
        victim, _root = _symlink_to_victim(case, base)
        branches_before = _git(repo, "branch", "--list")

        caught = None
        try:
            runner.launch(ORDER_ID, launch_description(repo, sha))
        except RunnerError as exc:
            caught = exc
        assert caught is not None, (
            f"a symlinked {case} must be refused with RunnerError, but launch succeeded (FR-011)"
        )
        assert caught.args == () and caught.__cause__ is None, (
            f"the refusal for a symlinked {case} must be a bare RunnerError (FR-011, FR-009)"
        )
        assert list(victim.iterdir()) == [], (
            f"nothing may be created through the symlinked {case}: {list(victim.iterdir())} (FR-011)"
        )
        assert start_calls(log) == [], (
            f"no session may be started for a symlinked {case} (FR-011)"
        )
        assert _git(repo, "branch", "--list") == branches_before, (
            f"the source repository must gain no branch for a symlinked {case} (FR-011)"
        )
