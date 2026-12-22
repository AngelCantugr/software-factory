"""`ClaudeLocalRunner` observation: the shared input check and `poll` (spec FR-002, FR-003).

Expected states come from research.md R1 as confirmed by s7-findings.md Q1, and the transcript path
from s7-findings.md Q2; neither is read from the runner.
"""

import json
import os
import re
import subprocess
import sys
from datetime import datetime, timedelta, timezone

import pytest

from software_factory.runner import Poll
from software_factory.runners._proc import RunnerError
from tests.fakes.claude_stub import set_state
from tests.integration._claude_local_helpers import (
    ORDER_ID,
    STUB,
    calls,
    launch_description,
    make_git_logger,
    make_repo,
    make_runner,
    make_wrapper,
    runner_home_kwargs,
)

_AGENTS_MODE_CLAUDE = """#!{python}
import os, sys
os.environ["STUB_MODE"] = "ok"
os.environ["STUB_AGENTS_MODE"] = {mode!r}
os.environ["STUB_LOG"] = {log!r}
os.execv({python!r}, [{python!r}, {stub!r}] + sys.argv[1:])
"""

_WELL_FORMED_HANDLE = "abcdef12"


def _env(home):
    return {"PATH": os.environ["PATH"], "HOME": str(home), "USER": "tester"}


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


_BAD_INPUTS = {
    "handle-none": (ORDER_ID, None),
    "handle-empty": (ORDER_ID, ""),
    "handle-int": (ORDER_ID, 123),
    "handle-uppercase": (ORDER_ID, "ABCDEF12"),
    "handle-7-chars": (ORDER_ID, "abcdef1"),
    "handle-9-chars": (ORDER_ID, "abcdef123"),
    "handle-path": (ORDER_ID, "../abcde"),
    "handle-trailing-newline": (ORDER_ID, "abcdef12\n"),
    "unsafe-order-id": ("../escape", _WELL_FORMED_HANDLE),
}


@pytest.mark.parametrize("case", list(_BAD_INPUTS))
@pytest.mark.parametrize("method", ["poll", "cancel", "collect", "release"])
def test_bad_handle_or_order_id_runs_no_command(tmp_path, method, case):
    """FR-002: a malformed handle or unsafe order id is a bare RunnerError and runs nothing."""
    order_id, handle = _BAD_INPUTS[case]
    repo, sha = make_repo(tmp_path)
    wrapper, log, _ = make_wrapper(tmp_path)
    git, git_log = make_git_logger(tmp_path)
    runner = make_runner(tmp_path, wrapper, _env(tmp_path), git=git)
    args = [order_id, handle]
    if method in ("collect", "release"):
        args.append(launch_description(repo, sha, order_id=order_id))

    result, raised = _try(lambda: getattr(runner, method)(*args))

    _assert_bare_runner_error(raised, result, f"{method} with {case}")
    assert calls(log) == [], f"{method} with {case} must run no claude command"
    assert not git_log.exists(), f"{method} with {case} must run no git command"


def _launched(base, home=None, root_name="runner-root"):
    """Launch one order with the ok stub; return (runner arguments, call log, handle)."""
    from software_factory.runners.claude_local import ClaudeLocalRunner

    repo, sha = make_repo(base)
    wrapper, log, _ = make_wrapper(base)
    kwargs = {
        "root": base / root_name,
        "env": _env(home or base),
        **runner_home_kwargs(base),
    }
    handle = ClaudeLocalRunner(claude=str(wrapper), **kwargs).launch(
        ORDER_ID, launch_description(repo, sha)
    )
    return {**kwargs, "claude": str(wrapper)}, log, handle


def _observer(base, kwargs, **extra):
    """A second runner over the same root whose git calls are logged from zero."""
    from software_factory.runners.claude_local import ClaudeLocalRunner

    git, git_log = make_git_logger(base)
    return ClaudeLocalRunner(git=str(git), **{**kwargs, **extra}), git_log


def _sessions_file(log):
    return log.with_name(log.name + ".sessions")


def _edit_sessions(log, edit):
    """Rewrite the stand-in's listing state; ``edit`` takes and returns the list of entries."""
    path = _sessions_file(log)
    path.write_text(json.dumps(edit(json.loads(path.read_text()))))


_MISSING = object()


@pytest.mark.parametrize(
    ("listed_state", "keep_process", "expected"),
    [
        pytest.param("working", True, "running", id="working"),
        pytest.param("working", False, "running", id="working-killed"),
        pytest.param("blocked", True, "waiting", id="blocked"),
        pytest.param("done", True, "finished", id="done-live"),
        pytest.param("done", False, "finished", id="done-after-stop"),
        pytest.param("stopped", False, "finished", id="stopped"),
        pytest.param("failed", False, "failed", id="failed"),
        pytest.param("paused", True, "unknown", id="other-value"),
        pytest.param("Done", True, "unknown", id="wrong-case"),
        pytest.param(["done"], True, "unknown", id="not-a-string"),
        pytest.param(_MISSING, True, "unknown", id="missing"),
    ],
)
def test_state_mapping(tmp_path, listed_state, keep_process, expected):
    """FR-003: the listed state of the handle's session maps to one of five poll states."""
    kwargs, log, handle = _launched(tmp_path)
    if listed_state is _MISSING:
        set_state(log, handle, "unused", keep_process=keep_process)
        _edit_sessions(
            log, lambda entries: [{k: v for k, v in entries[0].items() if k != "state"}]
        )
    else:
        set_state(log, handle, listed_state, keep_process=keep_process)
    runner, git_log = _observer(tmp_path, kwargs)
    sessions_before = _sessions_file(log).read_text()
    calls_before = len(calls(log))

    result, raised = _try(lambda: runner.poll(ORDER_ID, handle))

    shown = "no state key" if listed_state is _MISSING else f"state {listed_state!r}"
    assert result == Poll(expected, None), (
        f"poll of a session with {shown} and no transcript must return "
        f"Poll({expected!r}, None), got result={result!r} raised={raised!r}"
    )
    commands = [c["argv"][:1] for c in calls(log)[calls_before:]]
    assert commands and all(c == ["agents"] for c in commands), (
        f"poll may only list sessions, ran {commands}"
    )
    assert _sessions_file(log).read_text() == sessions_before, (
        "poll must leave the sessions as they were"
    )
    assert not git_log.exists(), "poll must run no git command"


def _no_session(entries):
    return []


def _two_sessions(entries):
    return [*entries, {**entries[0], "id": _other_id(entries[0]["id"])}]


def _other_session_id(entries):
    return [{**entries[0], "id": _other_id(entries[0]["id"])}]


def _other_name(entries):
    return [{**entries[0], "name": "factory/ord-9999"}]


def _other_id(session_id):
    return "00000000" if session_id != "00000000" else "11111111"


@pytest.mark.parametrize(
    ("listing", "mode", "expected"),
    [
        pytest.param(_no_session, "ok", "unknown", id="no-session"),
        pytest.param(_two_sessions, "ok", "unknown", id="two-sessions"),
        pytest.param(_other_session_id, "ok", "unknown", id="other-id"),
        pytest.param(_other_name, "ok", "unknown", id="other-order-name"),
        pytest.param(None, "hang", RunnerError, id="listing-times-out"),
        pytest.param(None, "fail", RunnerError, id="listing-exits-non-zero"),
        pytest.param(None, "badjson", RunnerError, id="listing-invalid-json"),
    ],
)
def test_unknown_is_distinct_from_unreadable(tmp_path, listing, mode, expected):
    """FR-003, Edge Cases: an absent or ambiguous session is unknown; an unreadable listing raises."""
    from software_factory.runners.claude_local import Timeouts

    kwargs, log, handle = _launched(tmp_path)
    # "done" throughout, so reading the wrong entry or swallowing the failure is visible
    set_state(log, handle, "done", keep_process=True)
    if listing is not None:
        _edit_sessions(log, listing)
    claude = tmp_path / "mode-bin" / "claude"
    claude.parent.mkdir()
    claude.write_text(
        _AGENTS_MODE_CLAUDE.format(
            python=sys.executable, mode=mode, log=str(log), stub=str(STUB)
        )
    )
    claude.chmod(0o755)
    extra = {"claude": str(claude)}
    if mode == "hang":
        extra["timeouts"] = Timeouts(start=2.0)
    runner, git_log = _observer(tmp_path, kwargs, **extra)
    calls_before = len(calls(log))

    result, raised = _try(lambda: runner.poll(ORDER_ID, handle))

    if expected is RunnerError:
        _assert_bare_runner_error(raised, result, f"poll when the listing mode is {mode}")
    else:
        assert result == Poll(expected, None), (
            f"poll must return Poll({expected!r}, None) when no single session has the "
            f"handle, got result={result!r} raised={raised!r}"
        )
    commands = [c["argv"][:1] for c in calls(log)[calls_before:]]
    assert commands and all(c == ["agents"] for c in commands), (
        f"poll may only list sessions (never stop or rm), ran {commands}"
    )
    assert not git_log.exists(), "poll must run no git command"


_TRANSCRIPT_TIME = datetime(2026, 3, 4, 5, 6, 7, tzinfo=timezone.utc)


def _write_with_mtime(path):
    path.write_text("{}\n")
    mtime = _TRANSCRIPT_TIME.timestamp()
    # a different access time, so reading the wrong timestamp is visible
    os.utime(path, (mtime - 86400, mtime))


@pytest.mark.parametrize(
    "case",
    [
        "regular-file",
        "missing",
        "symlink",
        "directory",
        "session-id-not-a-uuid",
        "session-id-not-a-string",
    ],
)
def test_last_activity_from_transcript_mtime(tmp_path, case):
    """FR-003: last_activity is the transcript file's mtime in aware UTC, otherwise none."""
    home = tmp_path / "home"
    home.mkdir()
    # "." and "_" in the root, so each character the CLI mangles occurs in the checkout path
    kwargs, log, handle = _launched(tmp_path, home=home, root_name="run.ner_root")
    set_state(log, handle, "done", keep_process=True)
    if case == "session-id-not-a-uuid":
        _edit_sessions(log, lambda e: [{**e[0], "sessionId": "not-a-uuid"}])
    elif case == "session-id-not-a-string":
        _edit_sessions(log, lambda e: [{**e[0], "sessionId": 12345}])
    session_id = json.loads(_sessions_file(log).read_text())[0]["sessionId"]

    checkout = os.path.realpath(tmp_path / "run.ner_root" / ORDER_ID / "work")
    runner_home = runner_home_kwargs(tmp_path)["runner_home"]  # the runner reads HOME from here
    project = runner_home / ".claude" / "projects" / re.sub(r"[/._]", "-", checkout)
    project.mkdir(parents=True)
    transcript = project / f"{session_id}.jsonl"
    if case == "symlink":
        target = tmp_path / "elsewhere.jsonl"
        _write_with_mtime(target)
        transcript.symlink_to(target)
    elif case == "directory":
        transcript.mkdir()
    elif case != "missing":
        _write_with_mtime(transcript)
    runner, _ = _observer(tmp_path, kwargs)

    result, raised = _try(lambda: runner.poll(ORDER_ID, handle))

    expected = _TRANSCRIPT_TIME if case == "regular-file" else None
    assert result == Poll("finished", expected), (
        f"{case}: poll must return Poll('finished', {expected!r}), "
        f"got result={result!r} raised={raised!r}"
    )
    if expected is not None:
        assert result.last_activity.utcoffset() == timedelta(0), (
            "last_activity must be a timezone-aware UTC time"
        )


# A finished session whose label is stuck: Claude Code labels a session with a separate model call after
# each turn, and keeps `working` when that call's reply is unusable (specs/005-claude-local-observation/idle-findings.md).
_IDLE = {"state": "working", "status": "idle"}


@pytest.mark.parametrize(
    ("listed", "transcript_age", "subagent_age", "expected"),
    [
        pytest.param(_IDLE, 301, None, "finished", id="idle-and-quiet"),
        pytest.param(_IDLE, 301, 301, "finished", id="idle-and-quiet-subagent"),
        pytest.param(_IDLE, 240, None, "running", id="idle-but-recent"),
        pytest.param(_IDLE, 301, 240, "running", id="idle-but-a-subagent-writes"),
        pytest.param(_IDLE, None, None, "running", id="idle-without-transcript"),
        pytest.param(_IDLE, -3600, None, "running", id="idle-transcript-in-the-future"),
        pytest.param({**_IDLE, "status": "busy"}, 3600, None, "running", id="busy"),
        pytest.param({**_IDLE, "status": ["idle"]}, 3600, None, "running", id="status-not-a-string"),
        pytest.param({**_IDLE, "state": "blocked"}, 301, None, "finished", id="blocked-idle-and-quiet"),
        pytest.param({**_IDLE, "state": "blocked"}, 240, None, "waiting", id="blocked-idle-but-recent"),
        pytest.param({"state": "blocked", "status": "waiting"}, 3600, None, "waiting", id="at-a-prompt"),
        pytest.param({"state": "working", "status": None}, 301, None, "finished", id="process-ended"),
        pytest.param({"state": "working", "status": None}, 240, None, "running", id="process-ended-recently"),
        pytest.param({**_IDLE, "state": "paused"}, 3600, None, "unknown", id="other-label"),
    ],
)
def test_idle_working_session(tmp_path, listed, transcript_age, subagent_age, expected):
    """005 FR-003: `working` with an idle process and 5 quiet minutes is a finished run."""
    kwargs, log, handle = _launched(tmp_path)
    dropped = ("pid", "status") if listed.get("status", "") is None else ()
    _edit_sessions(
        log, lambda entries: [{k: v for k, v in {**entries[0], **listed}.items() if k not in dropped}]
    )
    session_id = json.loads(_sessions_file(log).read_text())[0]["sessionId"]
    checkout = os.path.realpath(tmp_path / "runner-root" / ORDER_ID / "work")
    runner_home = runner_home_kwargs(tmp_path)["runner_home"]
    project = runner_home / ".claude" / "projects" / re.sub(r"[/._]", "-", checkout)
    now = datetime.now(timezone.utc).timestamp()
    for path, age in (
        (project / f"{session_id}.jsonl", transcript_age),
        (project / session_id / "subagents" / "agent-a1.jsonl", subagent_age),
    ):
        if age is not None:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("{}\n")
            os.utime(path, (now - age, now - age))
    runner, _ = _observer(tmp_path, kwargs)

    result, raised = _try(lambda: runner.poll(ORDER_ID, handle))

    assert raised is None and result.state == expected, (
        f"listed {listed}, transcript {transcript_age} s old, subagent {subagent_age} s old: "
        f"poll must read {expected!r}, got result={result!r} raised={raised!r}"
    )


def test_a_subagent_file_going_away_is_activity(tmp_path, monkeypatch):
    """005 FR-003: a transcript that vanishes between listing and reading must not read as quiet."""
    kwargs, log, handle = _launched(tmp_path)
    _edit_sessions(log, lambda entries: [{**entries[0], **_IDLE}])
    session_id = json.loads(_sessions_file(log).read_text())[0]["sessionId"]
    checkout = os.path.realpath(tmp_path / "runner-root" / ORDER_ID / "work")
    project = (
        runner_home_kwargs(tmp_path)["runner_home"] / ".claude" / "projects" / re.sub(r"[/._]", "-", checkout)
    )
    (project / session_id).mkdir(parents=True)
    old = datetime.now(timezone.utc).timestamp() - 3600
    for path in (project / f"{session_id}.jsonl", project / session_id / "gone.tmp"):
        path.write_text("{}\n")
        os.utime(path, (old, old))
    real = os.lstat

    def lstat(path, *args, **kw):
        if os.fspath(path).endswith("gone.tmp"):
            raise FileNotFoundError(path)
        return real(path, *args, **kw)

    monkeypatch.setattr(os, "lstat", lstat)
    runner, _ = _observer(tmp_path, kwargs)

    assert runner.poll(ORDER_ID, handle).state == "running"


def test_idle_finished_session_can_be_released(tmp_path):
    """005 FR-007: teardown accepts the session poll called finished, and still refuses a recent one."""
    kwargs, log, handle = _launched(tmp_path)
    _edit_sessions(log, lambda entries: [{**entries[0], **_IDLE}])
    session_id = json.loads(_sessions_file(log).read_text())[0]["sessionId"]
    work = tmp_path / "runner-root" / ORDER_ID / "work"
    runner_home = runner_home_kwargs(tmp_path)["runner_home"]
    transcript = (
        runner_home / ".claude" / "projects" / re.sub(r"[/._]", "-", os.path.realpath(work)) / f"{session_id}.jsonl"
    )
    transcript.parent.mkdir(parents=True)
    transcript.write_text("{}\n")
    from software_factory.runners.claude_local import ClaudeLocalRunner

    runner = ClaudeLocalRunner(**kwargs)
    common, sha = subprocess.run(
        ["git", "-C", str(work), "rev-parse", "--path-format=absolute", "--git-common-dir", "HEAD"],
        check=True, capture_output=True, text=True,
    ).stdout.split()  # fmt: skip
    description = launch_description(os.path.dirname(common), sha)

    result, raised = _try(lambda: runner.release(ORDER_ID, handle, description))
    _assert_bare_runner_error(raised, result, "release of an idle session that wrote just now")
    assert work.is_dir(), "a refused release keeps the checkout"

    old = datetime.now(timezone.utc).timestamp() - 301
    os.utime(transcript, (old, old))
    result, raised = _try(lambda: runner.release(ORDER_ID, handle, description))
    assert raised is None, f"release of an idle, quiet session must succeed, raised {raised!r}"
    assert not work.exists() and json.loads(_sessions_file(log).read_text()) == [], (
        "release removes the session and its checkout"
    )
