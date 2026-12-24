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
import threading
from concurrent.futures import ThreadPoolExecutor

from software_factory.runners._proc import RunnerError
from tests.integration._claude_local_helpers import (
    BRIEF,
    MODEL,
    ORDER_ID,
    assert_source_repo_untouched,
    branch_names,
    calls,
    git_out,
    launch_description,
    make_git_logger,
    make_repo,
    make_runner,
    make_wrapper,
    mutating_git_calls,
    runner_home_kwargs,
    source_repo_state,
    start_calls,
    try_launch,
)
from tests.support.tree import diff, snapshot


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
    # FR-011 adds one `--settings <file>` pair (its value is pinned in
    # test_launch_env_marker_and_settings_file); every other argument stays as FR-005/006/007 pin it.
    assert "--settings" in started[0]["argv"], (
        "the start call must carry `--settings <order dir>/settings.json` (FR-011)"
    )
    at = started[0]["argv"].index("--settings")
    without_settings = started[0]["argv"][:at] + started[0]["argv"][at + 2 :]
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
    assert without_settings == expected_argv, (
        "the start call must carry the sealed model and permission mode, exclude settings and MCP "
        "config, name the session factory/<order_id>, and put the brief after `--`"
    )
    assert without_settings.index("--") == len(expected_argv) - 2, (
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
    runner_home = str(runner_home_kwargs(tmp_path)["runner_home"])
    assert started[0]["env"] == {
        "PATH": env["PATH"],
        "HOME": runner_home,
        "USER": "tester",
    }, (
        "the stub's recorded environment must hold PATH, USER and HOME=<runner home>, not the "
        "operator's HOME (FR-006, FR-008)"
    )
    received = json.loads(envfile.read_text())
    for interpreter_added in ("LC_CTYPE", "__CF_USER_TEXT_ENCODING"):
        received.pop(
            interpreter_added, None
        )  # added by the Python wrapper's interpreter (locale coercion, macOS), not the runner
    assert received == {
        "PATH": env["PATH"],
        "HOME": runner_home,
        "USER": "tester",
        "SF_RUNNER_CONTEXT": "1",
    }, (
        "the --bg process must receive exactly PATH, USER, HOME=<runner home> and "
        "SF_RUNNER_CONTEXT=1; ANTHROPIC_MODEL, ANTHROPIC_API_KEY and LOGNAME must be absent "
        "(FR-006, FR-008, FR-011; plan-sourced: contracts/runner-hardening.md step 3)"
    )


_RECORDING_CLAUDE = """#!{python}
import json, os, sys
settings = sys.argv[sys.argv.index("--settings") + 1] if "--settings" in sys.argv else None
with open({out!r}, "a") as handle:
    handle.write(json.dumps({{
        "argv": sys.argv[1:],
        "env": dict(os.environ),
        "settings_present_at_call": settings is not None and os.path.exists(settings),
    }}) + "\\n")
os.execv({wrapper!r}, [{wrapper!r}] + sys.argv[1:])
"""

# Canonical JSON (sorted keys, compact separators, as software_factory.hashing writes it) of the
# fixed constant, spelled out here so the expectation never comes from the runner.
_DENIED_TOOLS = ["Bash", "Bash(sf:*)", "Bash(git push:*)", "CronCreate", "Monitor", "ScheduleWakeup"]


def _recording_claude(base, wrapper):
    """A `claude` that records argv and its full environment, then runs the shared stand-in."""
    import sys

    out = base / "claude-calls.jsonl"
    path = base / "recording-bin" / "claude"
    path.parent.mkdir(exist_ok=True)
    path.write_text(
        _RECORDING_CLAUDE.format(python=sys.executable, out=str(out), wrapper=str(wrapper))
    )
    path.chmod(0o755)
    return path, out


def test_launch_env_marker_and_settings_file(tmp_path):
    """FR-008, FR-011: --bg env, the --settings file and its bytes; plan-sourced details marked."""
    from software_factory.runners.claude_local_args import ENV_ALLOWLIST

    repo, sha = make_repo(tmp_path)
    wrapper, log, _ = make_wrapper(tmp_path)
    recorder, recorded = _recording_claude(tmp_path, wrapper)
    env = {
        "PATH": os.environ["PATH"],
        "HOME": str(tmp_path),
        "USER": "tester",
        "SF_RUNNER_CONTEXT": "operator-value",  # an operator's own value must never be passed on
    }
    runner = make_runner(tmp_path, recorder, env)
    old_umask = os.umask(0)  # a permissive umask: the 0600 must be set explicitly
    try:
        runner.launch(ORDER_ID, launch_description(repo, sha))
    finally:
        os.umask(old_umask)

    runner_home = str(runner_home_kwargs(tmp_path)["runner_home"])
    order_dir = tmp_path / "runner-root" / ORDER_ID
    worktree = order_dir / "work"
    seen = [json.loads(line) for line in recorded.read_text().splitlines()]
    bg = [c for c in seen if "--bg" in c["argv"]]
    assert len(bg) == 1, f"launch must start exactly one --bg session, saw {len(bg)} (FR-011)"
    environment = dict(bg[0]["env"])
    for interpreter_added in ("LC_CTYPE", "__CF_USER_TEXT_ENCODING"):
        environment.pop(interpreter_added, None)  # added by the Python stand-in, not the runner
    assert environment == {
        "PATH": env["PATH"],
        "USER": "tester",
        "HOME": runner_home,
        "SF_RUNNER_CONTEXT": "1",
    }, (
        "the --bg call's environment must be exactly PATH, USER, HOME=<runner home> and "
        "SF_RUNNER_CONTEXT=1, the operator's own SF_RUNNER_CONTEXT replaced (FR-008, FR-011; "
        "plan-sourced: contracts/runner-hardening.md launch step 3, research R11)"
    )
    listings = [c for c in seen if c["argv"][:1] == ["agents"]]
    assert listings and all("SF_RUNNER_CONTEXT" not in c["env"] for c in listings), (
        "the marker is set for the --bg call only: the listing call must not carry it "
        "(plan-sourced: contracts/runner-hardening.md step 3, research R11)"
    )
    assert ENV_ALLOWLIST == ("PATH", "HOME", "USER"), (
        "ENV_ALLOWLIST must stay PATH, HOME, USER (plan-sourced: tasks.md T053)"
    )

    argv = bg[0]["argv"]
    assert "--settings" in argv, (
        "the --bg argv must add `--settings <order dir>/settings.json` (FR-011)"
    )
    passed = argv[argv.index("--settings") + 1]
    assert os.path.realpath(passed) == os.path.realpath(order_dir / "settings.json"), (
        f"--settings must name <order dir>/settings.json, got {passed!r} (FR-011)"
    )
    assert bg[0]["settings_present_at_call"] is True, (
        "the settings file must already exist when `claude --bg` starts (FR-011)"
    )
    at = argv.index("--setting-sources")
    assert argv[at + 1] == "", (
        '`--setting-sources ""` must stay in the --bg argv (FR-006; plan-sourced: contract step 4)'
    )

    settings = order_dir / "settings.json"
    info = os.lstat(settings)
    assert stat.S_ISREG(info.st_mode), "settings.json must be a regular file (FR-011)"
    assert stat.S_IMODE(info.st_mode) == 0o600, (
        f"settings.json must be mode 0600, got {stat.S_IMODE(info.st_mode):04o} "
        "(plan-sourced: contracts/runner-hardening.md step 2)"
    )
    real_work = os.path.realpath(worktree)
    real_settings = os.path.realpath(settings)
    assert not (real_settings == real_work or real_settings.startswith(real_work + os.sep)), (
        "settings.json must live outside the worktree (FR-011)"
    )
    written = settings.read_bytes()
    parsed = json.loads(written)
    assert written == json.dumps(parsed, sort_keys=True, separators=(",", ":")).encode(), (
        "settings.json must hold canonical JSON bytes (plan-sourced: contract step 2)"
    )
    assert set(parsed) == {"permissions"} and set(parsed["permissions"]) == {"allow", "deny"}, (
        f"settings.json must set nothing but the two permission lists, got {list(parsed)}"
    )
    assert parsed["permissions"]["allow"] == ["Edit(/work/**)"], (
        "edits are allowed only in the checkout (FR-011)"
    )
    deny = parsed["permissions"]["deny"]
    assert deny[: len(_DENIED_TOOLS)] == _DENIED_TOOLS, (
        "the shell, every `sf` command, `git push` and the self-scheduling tools must be denied "
        f"(FR-011, 009 FR-013), got {deny[: len(_DENIED_TOOLS)]}"
    )
    reads = deny[len(_DENIED_TOOLS) :]
    assert reads and all(rule.startswith("Read(//") for rule in reads), (
        "every other rule is a read denial by absolute path (009 FR-013)"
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


def _env(base):
    return {"PATH": os.environ["PATH"], "HOME": str(base), "USER": "tester"}


def _listings(log):
    return [c for c in calls(log) if c["argv"][:3] == ["agents", "--json", "--all"]]


def test_launch_starts_one_session_and_returns_short_id(tmp_path):
    """FR-003: one start, handle = the printed short id; FR-004/SC-003: source repo untouched."""
    repo, sha = make_repo(tmp_path)
    wrapper, log, _ = make_wrapper(tmp_path)
    runner = make_runner(tmp_path, wrapper, _env(tmp_path))
    before = source_repo_state(repo)

    handle = runner.launch(ORDER_ID, launch_description(repo, sha))

    sessions = json.loads((tmp_path / "stub.log.sessions").read_text())
    assert len(sessions) == 1 and handle == sessions[0]["id"], (
        "launch must return the id of the one session the stand-in started (FR-003)"
    )
    assert len(handle) == 8 and handle == handle.lower(), (
        f"the handle must be the stand-in's short 8-hex id, not a name or session uuid: {handle!r} (FR-003)"
    )
    assert len(start_calls(log)) == 1, (
        f"the stand-in must record exactly one start, saw {len(start_calls(log))} (FR-003)"
    )
    assert_source_repo_untouched(repo, before, [f"factory/{ORDER_ID}"])
    # plan-sourced (contract "Calls made, in order"): the listing is read before the start, which is
    # what makes a repeated launch idempotent.
    order = [
        "list" if c["argv"][:1] == ["agents"] else "start"
        for c in calls(log)
        if c["argv"][:1] == ["agents"] or "--bg" in c["argv"]
    ]
    assert order[:2] == ["list", "start"], (
        f"launch must read `claude agents --json --all` before it starts a session, saw {order} "
        "(FR-003; plan-sourced: contract call order)"
    )


def test_second_launch_starts_nothing(tmp_path):
    """FR-003 / S4 row 23: the CLI does not deduplicate, so launch checks the listing itself."""
    repo, sha = make_repo(tmp_path)
    wrapper, log, _ = make_wrapper(tmp_path)
    runner = make_runner(tmp_path, wrapper, _env(tmp_path))
    before = source_repo_state(repo)
    first = runner.launch(ORDER_ID, launch_description(repo, sha))
    receipt = tmp_path / "runner-root" / ORDER_ID / "receipt.json"
    receipt_before = receipt.read_text()

    second, exc = try_launch(runner, ORDER_ID, launch_description(repo, sha))

    assert exc is None, (
        "a second launch for an order that already has a listed session must return its handle, "
        "not raise (FR-003)"
    )
    assert second == first, (
        f"the second launch must return the existing session's id {first!r}, got {second!r} (FR-003)"
    )
    assert len(start_calls(log)) == 1, (
        f"the second launch must start nothing; the stand-in recorded {len(start_calls(log))} starts "
        "(FR-003, S4 row 23)"
    )
    assert receipt.read_text() == receipt_before, (
        "the second launch must leave receipt.json as it was (FR-003)"
    )
    assert_source_repo_untouched(repo, before, [f"factory/{ORDER_ID}"])


def _session_entry(name, cwd, session_id):
    return {
        "pid": 1, "id": session_id, "cwd": cwd, "kind": "background", "startedAt": 1,
        "sessionId": f"{session_id}-0000", "name": name, "status": "idle", "state": "done",
    }  # fmt: skip


def test_receipt_without_session_and_duplicates_refused(tmp_path):
    """FR-003, FR-008: a receipt with no listed session, or two listed sessions, is refused."""
    # Case 1: a launched order whose session has vanished from the listing.
    base = tmp_path / "vanished"
    base.mkdir()
    repo, sha = make_repo(base)
    wrapper, log, _ = make_wrapper(base)
    runner = make_runner(base, wrapper, _env(base))
    runner.launch(ORDER_ID, launch_description(repo, sha))
    (base / "stub.log.sessions").write_text("[]")
    receipt = base / "runner-root" / ORDER_ID / "receipt.json"
    receipt_before = receipt.read_text()
    vanished_listings_before = len(_listings(log))
    vanished_log = log

    handle, exc = try_launch(runner, ORDER_ID, launch_description(repo, sha))

    assert exc is not None, (
        f"a relaunch with a receipt but no listed session must raise RunnerError, returned {handle!r} "
        "(FR-003)"
    )
    assert len(start_calls(log)) == 1, "that relaunch must start nothing (FR-003)"
    assert receipt.read_text() == receipt_before, (
        "the receipt must be left untouched (FR-003)"
    )

    # Case 2: a receipt exists, nothing else does; refused before anything is created.
    base = tmp_path / "receipt-only"
    base.mkdir()
    repo, sha = make_repo(base)
    wrapper, log, _ = make_wrapper(base)
    runner = make_runner(base, wrapper, _env(base))
    order_dir = base / "runner-root" / ORDER_ID
    order_dir.mkdir(parents=True, mode=0o700)
    (order_dir / "receipt.json").write_text(
        json.dumps({"order_id": ORDER_ID, "handle": "deadbeef", "base_sha": sha})
    )
    before = source_repo_state(repo)

    handle, exc = try_launch(runner, ORDER_ID, launch_description(repo, sha))

    assert exc is not None, (
        f"a launch with a receipt but no listed session must raise RunnerError, returned {handle!r} "
        "(FR-003)"
    )
    assert start_calls(log) == [], "the refused launch must start no session (FR-003)"
    assert not (order_dir / "work").exists(), (
        "the refused launch must not create a checkout (FR-003)"
    )
    assert_source_repo_untouched(repo, before)

    # Case 3: two sessions listed for the order (stand-in mode `dup`); refused, nothing started.
    base = tmp_path / "duplicate"
    base.mkdir()
    repo, sha = make_repo(base)
    wrapper, log, _ = make_wrapper(base, "dup")
    runner = make_runner(base, wrapper, _env(base))
    work = os.path.realpath(base / "runner-root" / ORDER_ID / "work")
    (base / "stub.log.sessions").write_text(
        json.dumps([_session_entry(f"factory/{ORDER_ID}", work, "aaaaaaaa")])
    )
    before = source_repo_state(repo)

    handle, exc = try_launch(runner, ORDER_ID, launch_description(repo, sha))

    assert exc is not None, (
        f"a launch for an order with two listed sessions must raise RunnerError, returned {handle!r} "
        "(FR-003, FR-008)"
    )
    assert start_calls(log) == [], (
        "the duplicate refusal must start no session (FR-008)"
    )
    assert not os.path.lexists(work), (
        "the duplicate refusal must not create a checkout (FR-008)"
    )
    assert_source_repo_untouched(repo, before)
    # Last, because case 1 would otherwise mask the later cases: the vanished-session refusal came
    # from reading the listing (plan-sourced: contract call order), not from a git failure.
    assert len(_listings(vanished_log)) > vanished_listings_before, (
        "the relaunch must consult the listing to learn the session is gone (FR-003)"
    )


def test_existing_checkout_same_sha_is_reused(tmp_path):
    """Edge Cases: an existing checkout with no receipt at the same SHA and branch is reused."""
    repo, sha = make_repo(tmp_path)
    wrapper, log, _ = make_wrapper(tmp_path)
    runner = make_runner(tmp_path, wrapper, _env(tmp_path))
    before = source_repo_state(repo)
    order_dir = tmp_path / "runner-root" / ORDER_ID
    order_dir.mkdir(parents=True, mode=0o700)
    work = order_dir / "work"
    git_out(repo, "worktree", "add", "-b", f"factory/{ORDER_ID}", str(work), sha)

    handle, exc = try_launch(runner, ORDER_ID, launch_description(repo, sha))

    assert exc is None, (
        "an existing checkout at the same SHA on the same branch with no receipt must be reused "
        "and launched, not refused (Edge Cases)"
    )
    started = start_calls(log)
    assert len(started) == 1 and os.path.realpath(
        started[0]["cwd"]
    ) == os.path.realpath(work), (
        "exactly one session must start, in the reused checkout (Edge Cases)"
    )
    assert json.loads((order_dir / "receipt.json").read_text()) == {
        "order_id": ORDER_ID,
        "handle": handle,
        "base_sha": sha,
    }, "the reused launch must write the receipt (Edge Cases, data-model; plan-sourced)"
    assert git_out(work, "rev-parse", "HEAD") == sha
    assert git_out(work, "symbolic-ref", "--short", "HEAD") == f"factory/{ORDER_ID}"
    assert_source_repo_untouched(repo, before, [f"factory/{ORDER_ID}"])


def test_existing_checkout_mismatch_refused(tmp_path):
    """Edge Cases: a checkout at a different SHA or on a different branch is refused, untouched."""
    for case in ("other_sha", "other_branch"):
        base = tmp_path / case
        base.mkdir()
        repo, sha = make_repo(base)
        git_out(repo, "commit", "-q", "--allow-empty", "-m", "second")
        second_sha = git_out(repo, "rev-parse", "HEAD")
        git_out(repo, "reset", "-q", "--hard", sha)
        gitlog_bin, gitlog = make_git_logger(base)
        wrapper, log, _ = make_wrapper(base)
        runner = make_runner(base, wrapper, _env(base), git=gitlog_bin)
        order_dir = base / "runner-root" / ORDER_ID
        order_dir.mkdir(parents=True, mode=0o700)
        work = order_dir / "work"
        if case == "other_sha":
            git_out(
                repo,
                "worktree",
                "add",
                "-b",
                f"factory/{ORDER_ID}",
                str(work),
                second_sha,
            )
        else:
            git_out(repo, "worktree", "add", "-b", "someone-else", str(work), sha)
        before = source_repo_state(repo)
        head_before = git_out(work, "rev-parse", "HEAD")
        branch_before = git_out(work, "symbolic-ref", "--short", "HEAD")
        tree_before = snapshot(work)
        gitlog.unlink(missing_ok=True)

        handle, exc = try_launch(runner, ORDER_ID, launch_description(repo, sha))

        assert exc is not None, (
            f"an existing checkout with {case.replace('_', ' ')} must raise RunnerError, "
            f"returned {handle!r} (Edge Cases)"
        )
        assert start_calls(log) == [], f"no session may start for {case} (Edge Cases)"
        assert not (order_dir / "receipt.json").exists(), (
            f"no receipt may be written for {case} (Edge Cases)"
        )
        # Anchor: contract line 25 ("different -> RunnerError(), touch nothing"). The refusal must be
        # decided by inspecting the checkout: git's own refusal to `worktree add` over an existing path
        # is not guaranteed (it succeeds into an existing EMPTY directory), so an attempt to create
        # over the mismatched checkout is itself a failure to "touch nothing".
        assert mutating_git_calls(gitlog) == [], (
            f"a mismatched checkout ({case}) must be refused by inspecting it, with no git command "
            f"that changes a checkout, branch or ref: {mutating_git_calls(gitlog)} (Edge Cases: touches nothing)"
        )
        assert git_out(work, "rev-parse", "HEAD") == head_before, f"{case}: HEAD moved"
        assert git_out(work, "symbolic-ref", "--short", "HEAD") == branch_before, (
            f"{case}: the checked-out branch changed"
        )
        assert diff(tree_before, snapshot(work)) == {
            "added": [],
            "changed": [],
            "removed": [],
        }, f"{case}: the existing checkout's files must be untouched (Edge Cases)"
        assert_source_repo_untouched(repo, before)


def test_two_orders_same_repo_concurrently(tmp_path):
    """Edge Cases: two orders on one repository launched together get their own checkout and branch."""
    for round_no in range(4):
        base = tmp_path / f"round{round_no}"
        base.mkdir()
        repo, sha = make_repo(base)
        wrapper, log, _ = make_wrapper(base)
        gitlog_bin, _ = make_git_logger(base, rendezvous=2)
        runner = make_runner(base, wrapper, _env(base), git=gitlog_bin)
        orders = ["ord-0001", "ord-0002"]
        before = source_repo_state(repo)
        barrier = threading.Barrier(len(orders))

        def go(order_id, runner=runner, repo=repo, sha=sha, barrier=barrier):
            barrier.wait()
            return try_launch(runner, order_id, launch_description(repo, sha, order_id))

        with ThreadPoolExecutor(len(orders)) as pool:
            results = dict(zip(orders, pool.map(go, orders), strict=True))

        for order_id, (handle, exc) in results.items():
            assert exc is None, (
                f"round {round_no}: launching {order_id} concurrently with another order for the same "
                "repository must succeed, but it raised RunnerError (Edge Cases)"
            )
        handles = {order_id: handle for order_id, (handle, _) in results.items()}
        assert len(set(handles.values())) == 2, (
            f"each order needs its own session: {handles}"
        )
        for order_id in orders:
            work = base / "runner-root" / order_id / "work"
            assert (
                git_out(work, "symbolic-ref", "--short", "HEAD")
                == f"factory/{order_id}"
            ), (
                f"{order_id} must have its own branch factory/{order_id} checked out (Edge Cases)"
            )
            assert git_out(work, "rev-parse", "HEAD") == sha
            receipt = json.loads(
                (base / "runner-root" / order_id / "receipt.json").read_text()
            )
            assert receipt["handle"] == handles[order_id], (
                f"{order_id}: receipt names another session"
            )
            own = [
                c
                for c in start_calls(log)
                if os.path.realpath(c["cwd"]) == os.path.realpath(work)
            ]
            assert len(own) == 1, (
                f"{order_id} must have exactly one session in its own checkout"
            )
        assert len(start_calls(log)) == 2, "exactly two sessions must have been started"
        assert len({os.path.realpath(c["cwd"]) for c in start_calls(log)}) == 2, (
            "the two sessions must run in different checkouts (Edge Cases)"
        )
        assert_source_repo_untouched(repo, before, [f"factory/{o}" for o in orders])
        assert branch_names(repo) == ["factory/ord-0001", "factory/ord-0002", "main"]


def _worktree_count(repo):
    """Number of checkouts git lists for `repo` (the main one plus every linked worktree)."""
    out = git_out(repo, "worktree", "list", "--porcelain")
    return len([line for line in out.splitlines() if line.startswith("worktree ")])


def _assert_nothing_left(base, repo, order_id, what):
    work = base / "runner-root" / order_id / "work"
    assert not os.path.lexists(work), f"{what}: no checkout may exist at {work}"
    assert not (base / "runner-root" / order_id / "receipt.json").exists(), (
        f"{what}: no receipt may exist"
    )
    assert branch_names(repo) == ["main"], (
        f"{what}: `git branch --list` must be unchanged, got {branch_names(repo)}"
    )
    assert _worktree_count(repo) == 1, (
        f"{what}: git must list no linked worktree for the refused launch"
    )


_BAD_LAUNCHES = {
    "bad_mode": ("ord-0001", {"permission_mode": "bypassPermissions"}),
    "unknown_key": ("ord-0001", {"surprise": "x"}),
    "relative_repo": ("ord-0001", {"repo": "source-repo"}),
    "malformed_sha": ("ord-0001", {"base_sha": "abc123"}),
    "wrong_branch": ("ord-0001", {"branch": "factory/other-order"}),
    "unsafe_order_id": ("../escape", {}),
}


def test_refusals_start_nothing_and_leave_no_branch(tmp_path):
    """FR-007, FR-011: an invalid launch raises RunnerError and creates and starts nothing."""
    for case, (order_id, overrides) in _BAD_LAUNCHES.items():
        base = tmp_path / case
        base.mkdir()
        repo, sha = make_repo(base)
        wrapper, log, _ = make_wrapper(base)
        runner = make_runner(base, wrapper, _env(base))
        description = launch_description(repo, sha)
        description["args"].update(overrides)
        if case == "unsafe_order_id":
            description["args"]["branch"] = f"factory/{order_id}"

        handle, exc = try_launch(runner, order_id, description)

        assert exc is not None, (
            f"{case}: an invalid launch must raise RunnerError, returned {handle!r} (FR-007, FR-011)"
        )
        assert start_calls(log) == [], f"{case}: the stub must record 0 starts (FR-007)"
        _assert_nothing_left(base, repo, order_id, case)
        assert (
            not (base / "escape").exists()
            and not (base / "runner-root" / "escape").exists()
        ), (
            f"{case}: nothing may be created outside or beside the order directory (FR-011)"
        )


def test_non_git_repo_refused(tmp_path):
    """FR-004, Edge Cases: an absolute repo that is not a git repository is refused with nothing created."""
    other = tmp_path / "other"
    other.mkdir()
    other_repo, _ = make_repo(other)
    other_branches_before = branch_names(other_repo)
    plain = tmp_path / "plain-dir"
    plain.mkdir()
    _, sha = make_repo(tmp_path)
    wrapper, log, _ = make_wrapper(tmp_path)
    runner = make_runner(tmp_path, wrapper, _env(tmp_path))

    handle, exc = try_launch(runner, ORDER_ID, launch_description(str(plain), sha))

    assert exc is not None, (
        f"a repo that is not a git repository must raise RunnerError, returned {handle!r} (FR-004)"
    )
    assert start_calls(log) == [], "the stub must record 0 starts (FR-004)"
    assert not os.path.lexists(tmp_path / "runner-root" / ORDER_ID / "work"), (
        "no checkout may exist for a non-git repo (FR-004)"
    )
    assert not (tmp_path / "runner-root" / ORDER_ID / "receipt.json").exists(), (
        "no receipt may exist for a non-git repo (FR-004)"
    )
    assert branch_names(other_repo) == other_branches_before, (
        "the branch list of another repository must be unchanged (FR-004)"
    )
    assert not (plain / ".git").exists(), (
        "the refused launch must not initialise the plain directory (FR-004)"
    )


def test_absent_base_sha_refused(tmp_path):
    """FR-004, FR-007, US2 scenario 5: a well-formed 40-hex SHA absent from the repo is refused cleanly."""
    repo, _sha = make_repo(tmp_path)
    absent = "deadbeef" * 5
    wrapper, log, _ = make_wrapper(tmp_path)
    runner = make_runner(tmp_path, wrapper, _env(tmp_path))
    before = source_repo_state(repo)

    handle, exc = try_launch(runner, ORDER_ID, launch_description(repo, absent))

    assert exc is not None, (
        f"a base_sha absent from the repository must raise RunnerError, returned {handle!r} (FR-004)"
    )
    assert exc.args == () and exc.__cause__ is None, (
        "the refusal must be a bare RunnerError (FR-009)"
    )
    assert start_calls(log) == [], "the stub must record 0 starts (FR-007)"
    _assert_nothing_left(tmp_path, repo, ORDER_ID, "absent base_sha")
    assert_source_repo_untouched(repo, before)


_SELF_DISABLING = """#!{python}
import json, os, sys
if sys.argv[1:2] == ["agents"]:
    # after the listing answers, the CLI becomes unusable: the next call cannot start it
    if {action!r} == "remove":
        os.unlink(sys.argv[0])
    else:
        os.chmod(sys.argv[0], 0o644)
os.environ["STUB_MODE"] = "ok"
os.environ["STUB_LOG"] = {log!r}
os.execv({python!r}, [{python!r}, {stub!r}] + sys.argv[1:])
"""


def _self_disabling_claude(base, action):
    import sys

    from tests.integration._claude_local_helpers import STUB

    path = base / "bin" / "claude"
    path.parent.mkdir(exist_ok=True)
    path.write_text(
        _SELF_DISABLING.format(
            python=sys.executable,
            action=action,
            log=str(base / "stub.log"),
            stub=str(STUB),
        )
    )
    path.chmod(0o755)
    return path, base / "stub.log"


def test_missing_cli_cleans_up(tmp_path):
    """Edge Cases: a missing or non-executable `claude` raises RunnerError; what the launch created is removed."""
    # Statically missing and statically non-executable: refused, nothing left behind.
    for case in ("missing", "not_executable"):
        base = tmp_path / case
        base.mkdir()
        repo, sha = make_repo(base)
        claude = base / "bin" / "claude"
        if case == "not_executable":
            claude.parent.mkdir()
            claude.write_text("#!/bin/sh\nexit 0\n")
            claude.chmod(0o644)
        runner = make_runner(base, claude, _env(base))

        handle, exc = try_launch(runner, ORDER_ID, launch_description(repo, sha))

        assert exc is not None, (
            f"a {case.replace('_', ' ')} claude must raise RunnerError, returned {handle!r} (Edge Cases)"
        )
        _assert_nothing_left(base, repo, ORDER_ID, case)

    # The CLI becomes unusable after the listing, i.e. after the launch created its worktree and
    # branch but before the CLI was ever started: both must be removed.
    for action in ("remove", "chmod"):
        base = tmp_path / f"late-{action}"
        base.mkdir()
        repo, sha = make_repo(base)
        claude, log = _self_disabling_claude(base, action)
        runner = make_runner(base, claude, _env(base))

        handle, exc = try_launch(runner, ORDER_ID, launch_description(repo, sha))

        assert exc is not None, (
            f"a claude that cannot be started ({action}) must raise RunnerError, returned {handle!r} "
            "(Edge Cases)"
        )
        assert start_calls(log) == [], (
            f"{action}: the CLI was never started (Edge Cases)"
        )
        _assert_nothing_left(
            base, repo, ORDER_ID, f"claude unusable at start ({action})"
        )


_FAIL_AT_START = """#!{python}
import os, sys
os.environ["STUB_MODE"] = {mode!r} if "--bg" in sys.argv else "ok"
os.environ["STUB_LOG"] = {log!r}
os.execv({python!r}, [{python!r}, {stub!r}] + sys.argv[1:])
"""


def test_cli_failure_after_start_keeps_the_checkout(tmp_path):
    """Edge Cases: a non-zero exit or a timeout from `claude --bg` raises RunnerError; the checkout stays."""
    import sys

    from software_factory.runners.claude_local import ClaudeLocalRunner, Timeouts
    from tests.integration._claude_local_helpers import STUB

    for mode in ("fail", "hang"):
        base = tmp_path / mode
        base.mkdir()
        repo, sha = make_repo(base)
        log = base / "stub.log"
        claude = base / "bin" / "claude"
        claude.parent.mkdir()
        claude.write_text(
            _FAIL_AT_START.format(
                python=sys.executable, mode=mode, log=str(log), stub=str(STUB)
            )
        )
        claude.chmod(0o755)
        runner = ClaudeLocalRunner(
            root=base / "runner-root",
            claude=str(claude),
            env=_env(base),
            timeouts=Timeouts(start=1.5),
            **runner_home_kwargs(base),
        )

        handle, exc = try_launch(runner, ORDER_ID, launch_description(repo, sha))

        assert exc is not None, (
            f"a {mode} from `claude --bg` must raise RunnerError, returned {handle!r} (Edge Cases)"
        )
        assert exc.args == (), f"{mode}: the error must carry no text (FR-009)"
        assert len(start_calls(log)) == 1, (
            f"{mode}: the CLI was invoked once, so the failure is after the start (Edge Cases)"
        )
        work = base / "runner-root" / ORDER_ID / "work"
        assert work.is_dir(), (
            f"{mode}: the checkout must be left in place after the CLI was invoked (Edge Cases)"
        )
        assert git_out(work, "rev-parse", "HEAD") == sha, (
            f"{mode}: the left checkout must still be at base_sha (Edge Cases)"
        )
        assert branch_names(repo) == [f"factory/{ORDER_ID}", "main"], (
            f"{mode}: the order's branch must be left in place too (Edge Cases)"
        )


def test_core_dispatch_records_handle(tmp_path):
    """FR-002, SC-001: the core drives the registered runner to `running`, storing the stub's id."""
    from software_factory.core import OrderCore
    from software_factory.runners.claude_local import RUNNER_ID, ClaudeLocalRunner
    from software_factory.sqlite_store import SqliteStore

    repo, sha = make_repo(tmp_path)
    wrapper, log, _ = make_wrapper(tmp_path)
    runner = ClaudeLocalRunner(
        root=tmp_path / "runner-root",
        claude=str(wrapper),
        env=_env(tmp_path),
        **runner_home_kwargs(tmp_path),
    )
    store_root = tmp_path / "store"
    counter = iter(range(1, 100))
    core = OrderCore(
        store_root,
        {RUNNER_ID: runner},
        ids=lambda: f"{next(counter):016x}",
    )
    order_id = "ord_0000000000000001"  # the first id the sequence above hands out
    fields = {
        "intent": "Add a health endpoint",
        "brief": BRIEF,
        "repo": repo,
        "base_sha": sha,
        "runner_id": RUNNER_ID,
        "launch_description": launch_description(repo, sha, order_id),
        "deliverable_predicate": {
            "branch": f"factory/{order_id}",
            "min_commits_past_base": 1,
            "verify": [{"cmd": "pytest", "expect": "0"}],
            "tasks": ["T1"],
            "pr": "optional",
            "report_path": "report.md",
        },
        "memories": [],
        "conventions": "",
    }

    created = core.create_order("model", fields)
    assert created == order_id, (
        f"the test's id sequence must yield {order_id}, got {created}"
    )
    sealed_hash = core.seal_order("operator", order_id)
    status = core.dispatch("operator", order_id, {"request_hash": sealed_hash, "source": "operator_signal"})

    assert status == "running", (
        f"dispatch of an approved order through the claude@local runner must end running, got {status!r} (FR-002)"
    )
    assert core.get_order("operator", order_id)["status"] == "running", (
        "the stored order must be running after dispatch (FR-002)"
    )
    printed = json.loads((tmp_path / "stub.log.sessions").read_text())
    assert len(printed) == 1, (
        f"the stand-in must have started one session, saw {printed} (SC-001)"
    )
    stored = SqliteStore(store_root).read_order(order_id)["response"]["handle"]
    assert stored == printed[0]["id"], (
        f"the handle stored on the order must be the id the stand-in printed ({printed[0]['id']!r}), "
        f"got {stored!r} (FR-002, SC-001)"
    )
    assert len(start_calls(log)) == 1, (
        f"the stand-in must record exactly one start for the order, saw {len(start_calls(log))} (SC-001)"
    )
