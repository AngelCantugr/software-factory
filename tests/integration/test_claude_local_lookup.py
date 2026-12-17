"""`ClaudeLocalRunner.lookup` over the bounded session listing (spec FR-008; contract lookup table)."""

import json
import sys

import pytest

from tests.integration._claude_local_helpers import (
    ORDER_ID,
    STUB,
    calls,
    launch_description,
    make_repo,
    make_runner,
    make_wrapper,
    runner_home_kwargs,
    start_calls,
)

_MODE_CLAUDE = """#!{python}
import os, sys
os.environ["STUB_MODE"] = {mode!r}
os.environ["STUB_DELAY"] = {delay!r}
os.environ["STUB_LOG"] = {log!r}
os.execv({python!r}, [{python!r}, {stub!r}] + sys.argv[1:])
"""


def _env(base):
    import os

    return {"PATH": os.environ["PATH"], "HOME": str(base), "USER": "tester"}


def _listings(log):
    return [c for c in calls(log) if c["argv"][:1] == ["agents"]]


def _claude_in_mode(base, log, mode, delay=0):
    """A `claude` stand-in that shares `log` (and so the sessions) with the launching wrapper."""
    path = base / "mode-bin" / "claude"
    path.parent.mkdir(exist_ok=True)
    path.write_text(
        _MODE_CLAUDE.format(
            python=sys.executable,
            mode=mode,
            delay=str(delay),
            log=str(log),
            stub=str(STUB),
        )
    )
    path.chmod(0o755)
    return path


def _lookup_runner(base, claude, sleeps, **extra):
    from software_factory.runners.claude_local import ClaudeLocalRunner

    return ClaudeLocalRunner(
        root=base / "runner-root",
        claude=str(claude),
        env=_env(base),
        sleep=sleeps.append,
        **runner_home_kwargs(base),
        **extra,
    )


def _try_lookup(runner, order_id):
    """(handle, None) or (None, the exception) so a test can assert on either."""
    try:
        return runner.lookup(order_id), None
    except Exception as exc:  # noqa: BLE001 - the test inspects what was raised
        return None, exc


def _launched(base):
    """Launch one order with the ok stub; return (log, the id of the one started session)."""
    repo, sha = make_repo(base)
    wrapper, log, _ = make_wrapper(base)
    make_runner(base, wrapper, _env(base)).launch(
        ORDER_ID, launch_description(repo, sha)
    )
    sessions = json.loads((base / "stub.log.sessions").read_text())
    assert len(sessions) == 1
    # the next lookup must count its own listings from zero, as a fresh stub session would
    (base / "stub.log.listings").unlink()
    return log, sessions[0]["id"]


def test_unknown_order_returns_none(tmp_path):
    """FR-008, Edge Cases: no receipt, no checkout, empty listing -> None, only listing calls."""
    wrapper, log, _ = make_wrapper(tmp_path)
    sleeps = []
    runner = _lookup_runner(tmp_path, wrapper, sleeps)

    handle, exc = _try_lookup(runner, ORDER_ID)

    assert exc is None, (
        f"lookup of an order with no receipt, no checkout and an empty listing must return None, "
        f"raised {exc!r} (FR-008)"
    )
    assert handle is None, (
        f"lookup of an unknown order must return None, got {handle!r} (FR-008)"
    )
    assert len(_listings(log)) == 1, (
        "lookup must read the session listing once to learn that no session exists; "
        f"saw {len(_listings(log))} listing calls (FR-008)"
    )
    assert len(calls(log)) == len(_listings(log)), (
        "lookup must issue only listing calls and nothing else to the CLI, "
        f"saw {[c['argv'] for c in calls(log)]} (FR-008: lookup never starts or modifies a session)"
    )
    assert sleeps == [], (
        f"with no receipt there is nothing to wait for, so no retry sleep, saw {sleeps} "
        "(contract: retry only when a receipt is present)"
    )
    assert not (tmp_path / "runner-root" / ORDER_ID).exists(), (
        "lookup must not create any checkout or receipt for the order (FR-008)"
    )


def test_slow_listing_is_retried_then_none(tmp_path):
    """FR-008, plan Risks: with a receipt, 3 listing tries 1 s apart, then the handle or None."""
    # Listing empty for two calls: the third try returns the handle.
    slow = tmp_path / "slow"
    slow.mkdir()
    log, session_id = _launched(slow)
    before = len(_listings(log))
    sleeps = []
    runner = _lookup_runner(slow, _claude_in_mode(slow, log, "delay", 2), sleeps)

    handle, exc = _try_lookup(runner, ORDER_ID)

    assert exc is None, (
        f"a session that shows up on the third listing must be returned, lookup raised {exc!r} "
        "(FR-008, plan Risks)"
    )
    assert handle == session_id, (
        f"lookup must return the listed id {session_id!r} on the third try, got {handle!r} "
        "(FR-008)"
    )
    assert len(_listings(log)) - before == 3, (
        f"two empty listings then a hit is exactly 3 listing calls, saw "
        f"{len(_listings(log)) - before} (plan Risks: 3 tries)"
    )
    assert sleeps == [1, 1], (
        f"lookup must sleep 1 s before each of the two retries, injected sleeps were {sleeps} "
        "(contract: retry 3 times, 1 s, injectable sleep)"
    )

    # Listing empty on every try: None after exactly 3 listings and 2 sleeps.
    gone = tmp_path / "gone"
    gone.mkdir()
    log, _ = _launched(gone)
    before = len(_listings(log))
    sleeps = []
    runner = _lookup_runner(gone, _claude_in_mode(gone, log, "delay", 3), sleeps)

    handle, exc = _try_lookup(runner, ORDER_ID)

    assert exc is None, (
        f"a receipt with a listing empty on all tries must end in None, lookup raised {exc!r} "
        "(FR-008, contract)"
    )
    assert handle is None, (
        f"a listing empty on all 3 tries must give None, got {handle!r} (contract)"
    )
    assert len(_listings(log)) - before == 3, (
        f"lookup must try the listing exactly 3 times, saw {len(_listings(log)) - before} "
        "(plan Risks: 3 tries)"
    )
    assert sleeps == [1, 1], (
        f"lookup must sleep exactly twice, 1 s each, between 3 tries; injected sleeps were {sleeps} "
        "(contract)"
    )
    assert len(start_calls(log)) == 1, (
        "lookup must never start a session; only the launch's one start may be recorded (FR-008)"
    )


@pytest.mark.parametrize(
    "case", ["timeout", "nonzero_exit", "invalid_json", "two_entries"]
)
def test_unreadable_or_ambiguous_listing_is_inconclusive(tmp_path, case):
    """FR-008: an unreadable, invalid or ambiguous listing raises a bare RunnerError."""
    from software_factory.runners._proc import RunnerError
    from software_factory.runners.claude_local import Timeouts

    mode = {
        "timeout": "hang",
        "nonzero_exit": "fail",
        "invalid_json": "badjson",
        "two_entries": "dup",
    }[case]
    log, _ = _launched(tmp_path)
    before = len(_listings(log))
    sleeps = []
    extra = {"timeouts": Timeouts(start=1.0)} if case == "timeout" else {}
    runner = _lookup_runner(
        tmp_path, _claude_in_mode(tmp_path, log, mode), sleeps, **extra
    )

    handle, exc = _try_lookup(runner, ORDER_ID)

    assert exc is not None, (
        f"{case}: lookup must raise RunnerError for this listing, returned {handle!r} (FR-008)"
    )
    assert type(exc) is RunnerError, (
        f"{case}: lookup must raise RunnerError, raised {exc!r} (FR-008)"
    )
    assert exc.args == (), (
        f"{case}: the RunnerError must carry no text, args were {exc.args!r} (FR-008, FR-009)"
    )
    assert exc.__cause__ is None, (
        f"{case}: the RunnerError must not chain a cause, got {exc.__cause__!r} (FR-009)"
    )
    assert len(_listings(log)) - before >= 1, (
        f"{case}: lookup must have read the session listing before giving up (FR-008)"
    )
    assert len(start_calls(log)) == 1, (
        f"{case}: lookup must never start a session; only the launch's start may be recorded (FR-008)"
    )


def test_lookup_refuses_unsafe_order_ids_without_touching_the_cli(tmp_path):
    """Edge Cases: lookup refuses an unsafe order id like launch does, before any path or CLI use."""
    import os

    from software_factory.runners._proc import RunnerError
    from tests.integration._claude_local_helpers import (
        calls,
        make_runner,
        make_wrapper,
    )

    wrapper, log, _ = make_wrapper(tmp_path)
    runner = make_runner(
        tmp_path,
        wrapper,
        {"PATH": os.environ["PATH"], "HOME": str(tmp_path), "USER": "tester"},
    )
    for bad in ("../outside", "/abs/path", "", ".hidden", "a/b", "-x", "a\x00b"):
        with pytest.raises(RunnerError):
            runner.lookup(bad)
    assert calls(log) == [], "an unsafe id must be refused before the CLI is invoked"


_HOME_RECORDING_GIT = """#!{python}
import json, os, sys
with open({out!r}, "a") as handle:
    handle.write(json.dumps({{"argv": sys.argv[1:], "home": os.environ.get("HOME")}}) + "\\n")
os.execv({git!r}, [{git!r}] + sys.argv[1:])
"""


def test_claude_subprocesses_use_runner_home(tmp_path, monkeypatch):
    """FR-008, research R11: claude calls and `_last_activity` use the runner home; factory git keeps the operator home."""
    import os
    import re
    import shutil
    from datetime import datetime, timezone

    from software_factory.runners._proc import RunnerError
    from tests.fakes.claude_stub import set_state
    from tests.support import signal_guard

    guard = signal_guard.install(monkeypatch)  # `cancel` signals real processes in the checkout
    operator_home = str(tmp_path)
    runner_home = runner_home_kwargs(tmp_path)["runner_home"]
    git_out_path = tmp_path / "git-homes.jsonl"
    git_bin = tmp_path / "bin" / "git"
    git_bin.parent.mkdir(exist_ok=True)
    git_bin.write_text(
        _HOME_RECORDING_GIT.format(
            python=sys.executable, out=str(git_out_path), git=shutil.which("git")
        )
    )
    git_bin.chmod(0o755)
    repo, sha = make_repo(tmp_path)
    wrapper, log, _ = make_wrapper(tmp_path)
    runner = make_runner(tmp_path, wrapper, _env(tmp_path), git=git_bin)
    description = launch_description(repo, sha)

    handle = runner.launch(ORDER_ID, description)
    set_state(log, handle, "done", keep_process=False)
    checkout = tmp_path / "runner-root" / ORDER_ID / "work"
    (checkout / "left-by-the-run.txt").write_text("uncommitted\n")
    session_id = json.loads((tmp_path / "stub.log.sessions").read_text())[0]["sessionId"]
    project = re.sub(r"[/._]", "-", os.path.realpath(checkout))  # research R5
    wanted, decoy = 1_700_000_000, 1_600_000_000
    for home, mtime in ((runner_home, wanted), (tmp_path, decoy)):
        transcript = home / ".claude" / "projects" / project / f"{session_id}.jsonl"
        transcript.parent.mkdir(parents=True, exist_ok=True)
        transcript.write_text("{}\n")
        os.utime(transcript, (mtime, mtime))

    looked_up = runner.lookup(ORDER_ID)
    polled = runner.poll(ORDER_ID, handle)
    runner.cancel(ORDER_ID, handle)
    try:
        runner.collect(ORDER_ID, handle, description)
        collect_error = None
    except RunnerError as exc:
        collect_error = exc
    runner.release(ORDER_ID, handle, description)

    assert looked_up == handle, "lookup must still find the launched session (FR-008)"
    assert guard.refused == [], "no foreign process may be signalled"
    homes: dict[str, set[str]] = {}
    for call in calls(log):
        homes.setdefault(call["argv"][0], set()).add(call["env"]["HOME"])
    assert {"agents", "stop", "rm"} <= set(homes), (
        f"the sequence must have run `agents`, `stop` and `rm`, saw {sorted(homes)}"
    )
    for command in ("agents", "stop", "rm"):
        assert homes[command] == {str(runner_home)}, (
            f"`claude {command}` must run with HOME=<runner home> {str(runner_home)!r}, "
            f"got {sorted(homes[command])} (FR-008; plan-sourced: research R11)"
        )
    started = [c for c in calls(log) if "--bg" in c["argv"]]
    assert [c["env"]["HOME"] for c in started] == [str(runner_home)], (
        "`claude --bg` must run with HOME=<runner home> (FR-008)"
    )
    assert polled.last_activity == datetime.fromtimestamp(wanted, timezone.utc), (
        "`_last_activity` must read the transcript under the runner home's .claude/projects, "
        f"not the operator home's; poll returned {polled.last_activity!r} "
        "(FR-008; plan-sourced: research R11)"
    )

    git_calls = [
        json.loads(line) for line in git_out_path.read_text().splitlines() if line
    ]
    assert git_calls, "the factory's own git calls must have been recorded"
    assert {c["home"] for c in git_calls} == {operator_home}, (
        "the factory's git calls (worktree, branch reads, leftovers commit) must keep the operator "
        f"HOME {operator_home!r}, saw {sorted({c['home'] for c in git_calls})} "
        "(FR-008; plan-sourced: research R11)"
    )
    commits = [c["argv"] for c in git_calls if "commit" in c["argv"]]
    assert collect_error is None, (
        "collect must commit the leftovers although the operator HOME holds no git identity: the "
        f"identity is passed with -c (research R11); it raised {collect_error!r}"
    )
    assert commits, "collect must have committed the leftovers with a git commit call"
    for argv in commits:
        config = [argv[i + 1] for i, a in enumerate(argv[:-1]) if a == "-c"]
        assert any(c.startswith("user.name=") for c in config) and any(
            c.startswith("user.email=") for c in config
        ), (
            "the leftovers commit must pass its identity explicitly with `-c user.name=` and "
            f"`-c user.email=`, got {argv} (plan-sourced: research R11, tasks.md T057)"
        )
