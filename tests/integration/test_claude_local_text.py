"""Launch failures carry no runner text (FR-009, SC-002).

The expected value is fixed by the spec, not by the runner: a canary printed by the CLI and by git
(stdout and stderr) must occur 0 times in a launch failure's message and chain, and in everything the
launch leaves on disk. No order store is opened at launch time (the runner only writes under its own
root), so the on-disk check covers the runner root and the whole per-case temporary tree, file names
and file contents alike; the stand-in executables themselves (which must contain the canary to print
it) live in `bin/` and are the only thing excluded.
"""

import json
import os
import shutil
import subprocess
import sys
import traceback

import pytest

from software_factory.runner import Outputs, Poll
from software_factory.runners import claude_local_control
from software_factory.runners._proc import RunnerError
from tests.integration._claude_local_helpers import (
    ORDER_ID,
    STUB,
    calls,
    launch_description,
    make_repo,
    make_runner,
    make_wrapper,
    runner_home_kwargs,
    git_out,
    try_launch,
)
from tests.support import signal_guard

CANARY = "CANARY-7f3a9c1e-never-leak"

# `claude` stand-in: only `--bg` calls misbehave (listings answer normally, so the launch reaches the
# start). It prints the canary on stdout and stderr, then fails or hangs.
_CLAUDE = """#!{python}
import os, sys
if "--bg" in sys.argv:
    print({canary!r}); print({canary!r}, file=sys.stderr); sys.stdout.flush()
    os.environ["STUB_MODE"] = {mode!r}
else:
    os.environ["STUB_MODE"] = "ok"
os.environ["STUB_LOG"] = {log!r}
os.environ["STUB_CANARY"] = {canary!r}
os.execv({python!r}, [{python!r}, {stub!r}] + sys.argv[1:])
"""

# `git` stand-in: runs the real git, writes the canary to stderr always and to stdout when git fails.
_GIT = """#!{python}
import subprocess, sys
rc = subprocess.run([{git!r}] + sys.argv[1:]).returncode
print({canary!r}, file=sys.stderr)
if rc != 0:
    print({canary!r})
sys.exit(rc)
"""


def _claude_that_fails_at_start(base, mode):
    path = base / "bin" / "claude"
    path.parent.mkdir(exist_ok=True)
    path.write_text(
        _CLAUDE.format(
            python=sys.executable,
            canary=CANARY,
            mode=mode,
            log=str(base / "stub.log"),
            stub=str(STUB),
        )
    )
    path.chmod(0o755)
    return path


def _canary_git(base):
    path = base / "bin" / "git"
    path.parent.mkdir(exist_ok=True)
    path.write_text(
        _GIT.format(python=sys.executable, git=shutil.which("git"), canary=CANARY)
    )
    path.chmod(0o755)
    return path


def _chain(exc):
    seen, todo = [], [exc]
    while todo:
        item = todo.pop()
        if item is None or any(item is s for s in seen):
            continue
        seen.append(item)
        todo += [item.__cause__, item.__context__]
    return seen


def _exception_text(exc):
    parts = []
    for item in _chain(exc):
        parts += [str(item), repr(item), repr(item.args)]
        parts += [str(arg) for arg in item.args]
        parts += traceback.format_exception(item)
    return "\n".join(parts)


def _disk_text(base):
    """Every file name and file content under `base`, except the stand-in executables in bin/."""
    found = []
    for dirpath, dirnames, filenames in os.walk(base):
        if dirpath == str(base):
            dirnames[:] = [d for d in dirnames if d != "bin"]
        for name in dirnames + filenames:
            found.append(name.encode())
            path = os.path.join(dirpath, name)
            if name in filenames and os.path.isfile(path) and not os.path.islink(path):
                with open(path, "rb") as handle:
                    found.append(handle.read())
    return b"\n".join(found)


def _case_setup(base, case):
    repo, sha = make_repo(base)
    env = {"PATH": os.environ["PATH"], "HOME": str(base), "USER": "tester"}
    git = _canary_git(base)
    if case == "missing_executable":
        # the OS error for a missing file names the path, so the canary in it would leak with the text
        claude = base / "bin" / f"absent-{CANARY}"
    elif case == "bad_base_sha":
        claude, _, _ = make_wrapper(base)
        sha = "deadbeef" * 5
    else:
        claude = _claude_that_fails_at_start(
            base, "canary" if case == "non_zero_exit" else "hang"
        )
    if case == "hang":
        from software_factory.runners.claude_local import ClaudeLocalRunner, Timeouts

        runner = ClaudeLocalRunner(
            root=base / "runner-root",
            claude=str(claude),
            env=env,
            git=str(git),
            timeouts=Timeouts(start=1.5),
            **runner_home_kwargs(base),
        )
    else:
        runner = make_runner(base, claude, env, git=git)
    return runner, launch_description(repo, sha)


def test_launch_failures_never_carry_runner_text(tmp_path):
    """FR-009, SC-002: 0 canary occurrences in the exception and chain and in what the launch leaves."""
    for case in ("missing_executable", "non_zero_exit", "hang", "bad_base_sha"):
        base = tmp_path / case
        base.mkdir()
        runner, description = _case_setup(base, case)

        handle, exc = try_launch(runner, ORDER_ID, description)

        assert exc is not None and isinstance(exc, RunnerError), (
            f"{case}: the launch must fail with RunnerError, returned {handle!r} (FR-009)"
        )
        text = _exception_text(exc)
        assert text.count(CANARY) == 0, (
            f"{case}: the canary printed by the CLI and git must occur 0 times in the exception "
            f"message, args, cause, context and traceback (FR-009, SC-002); found {text.count(CANARY)}"
        )
        assert exc.args == (), (
            f"{case}: the failure must be a bare exception carrying no runner text (FR-009)"
        )
        assert _disk_text(base).count(CANARY.encode()) == 0, (
            f"{case}: the canary must occur 0 times in the runner root and the temporary tree, "
            "file names and contents (FR-009, SC-002; no order store is opened at launch)"
        )


# `claude` stand-in for lookup: every call runs the shared stub (sharing the launched sessions through
# `log`) in `mode`; a listing additionally carries the canary on stderr and inside its stdout, so the
# text the runner reads back is the canary-bearing text FR-009 says must never leave the runner.
_LISTING_CLAUDE = """#!{python}
import json, subprocess, sys
env = {{"PATH": {path!r}, "HOME": {home!r}, "USER": "tester",
       "STUB_MODE": {mode!r}, "STUB_LOG": {log!r}}}
done = subprocess.run([{python!r}, {stub!r}] + sys.argv[1:], env=env, capture_output=True, text=True)
out = done.stdout
if sys.argv[1:2] == ["agents"]:
    print({canary!r}, file=sys.stderr)
    if {mode!r} == "badjson":
        out = {canary!r} + "\\n" + out
    else:
        out = json.dumps([{{**e, "note": {canary!r}}} for e in json.loads(out)])
sys.stdout.write(out)
sys.stderr.write(done.stderr)
sys.exit(done.returncode)
"""


def _lookup_claude(base, log, mode):
    path = base / "lookup-bin" / "claude"
    path.parent.mkdir(exist_ok=True)
    path.write_text(
        _LISTING_CLAUDE.format(
            python=sys.executable,
            path=os.environ["PATH"],
            home=str(base),
            mode=mode,
            log=str(log),
            stub=str(STUB),
            canary=CANARY,
        )
    )
    path.chmod(0o755)
    return path


def test_lookup_failures_never_carry_runner_text(tmp_path):
    """FR-009, SC-002: 0 canary occurrences in a lookup failure's exception, chain and leftovers.

    No order store is opened by `lookup` (it only reads the runner root and the CLI listing), so the
    store directory and its export are not involved; the on-disk check covers the runner root and the
    whole per-case temporary tree, file names and contents alike (stand-ins in `bin/` and
    `lookup-bin/` excluded, as they must hold the canary to print it).
    """
    import json

    from software_factory.runners.claude_local import ClaudeLocalRunner

    for case, mode in (("invalid_listing", "badjson"), ("two_sessions", "dup")):
        base = tmp_path / case
        base.mkdir()
        repo, sha = make_repo(base)
        env = {"PATH": os.environ["PATH"], "HOME": str(base), "USER": "tester"}
        wrapper, log, _ = make_wrapper(base)
        make_runner(base, wrapper, env).launch(ORDER_ID, launch_description(repo, sha))
        assert len(json.loads((base / "stub.log.sessions").read_text())) == 1
        runner = ClaudeLocalRunner(
            root=base / "runner-root",
            claude=str(_lookup_claude(base, log, mode)),
            env=env,
            sleep=lambda _seconds: None,
            **runner_home_kwargs(base),
        )

        try:
            handle, exc = runner.lookup(ORDER_ID), None
        except Exception as raised:  # noqa: BLE001 - the test inspects what was raised
            handle, exc = None, raised

        assert exc is not None and isinstance(exc, RunnerError), (
            f"{case}: lookup must fail with RunnerError, returned {handle!r} (FR-009)"
        )
        text = _exception_text(exc)
        assert text.count(CANARY) == 0, (
            f"{case}: the canary in the listing must occur 0 times in the exception message, args, "
            f"cause, context and traceback (FR-009, SC-002); found {text.count(CANARY)}"
        )
        assert exc.args == (), (
            f"{case}: the failure must be a bare exception carrying no runner text (FR-009)"
        )

        leaked = [
            p
            for p in _walk_files(base)
            if CANARY.encode() in p[0] or CANARY.encode() in p[1]
        ]
        assert leaked == [], (
            f"{case}: the canary must occur 0 times in the runner root and the temporary tree, file "
            "names and contents (FR-009, SC-002; lookup opens no order store)"
        )


def _walk_files(base):
    """(name, content) of every entry under `base` except the stand-in executable directories."""
    found = []
    for dirpath, dirnames, filenames in os.walk(base):
        if dirpath == str(base):
            dirnames[:] = [d for d in dirnames if d not in ("bin", "lookup-bin")]
        for name in dirnames + filenames:
            path = os.path.join(dirpath, name)
            content = b""
            if name in filenames and os.path.isfile(path) and not os.path.islink(path):
                with open(path, "rb") as handle:
                    content = handle.read()
            found.append((name.encode(), content))
    return found


# `claude` stand-in for observation of a launched run (005). Each call appends the environment it
# received to `envs`, writes the canary to stderr, and runs the shared stub with the mode `modes` gives
# that command; a failing command carries the canary on stdout too, ahead of whatever the stub prints.
_OBSERVED_CLAUDE = """#!{python}
import json, os, sys
with open({envs!r}, "a") as handle:
    handle.write(json.dumps(dict(os.environ)) + "\\n")
command = sys.argv[1]
modes = {modes!r}
mode = modes.get(command, "ok")
# "relisting" is the mode of a listing made after the sessions were stopped (cancel) or removed
# (release): `after` names the command whose log entry marks that point.
if command == "agents" and os.path.exists({log!r}) and '["{after}",' in open({log!r}).read():
    mode = modes.get("relisting", mode)
print({canary!r}, file=sys.stderr)
if mode != "ok":
    print({canary!r})
    os.environ["STUB_" + command.upper() + "_MODE"] = mode
sys.stdout.flush()
sys.stderr.flush()
os.environ["STUB_MODE"] = "ok"
os.environ["STUB_LOG"] = {log!r}
os.environ["STUB_CANARY"] = {canary!r}
os.execv({python!r}, [{python!r}, {stub!r}] + sys.argv[1:])
"""

# `lsof` stand-in: records that it ran, then misbehaves as `fault` says with the canary in its output.
# `{caller}` is the test process, which a working scan always lists.
_OBSERVED_LSOF = """#!{python}
import sys, time
with open({ran!r}, "a") as handle:
    handle.write("ran\\n")
canary, fault = {canary!r}, {fault!r}
print(canary, file=sys.stderr)
if fault == "elsewhere":
    print("p{caller}\\nfcwd\\nn/" + canary)
elif fault == "oversized":
    print("p{caller}\\nfcwd\\nn/" + canary * 100000)
elif fault == "caller-missing":
    print("p1\\nfcwd\\nn/" + canary)
elif fault == "unparseable":
    print(canary)
else:
    print(canary, flush=True)
    if fault == "hang":
        time.sleep(60)
    sys.exit(1)
"""

# `git` stand-in for observation: records its argv and environment, writes the canary to stderr, then
# runs the real git unless `faults` has "git:<subcommand>": "exit" and "hang" print the canary and
# fail or stall, "lie" prints the canary in place of the answer and succeeds.
_OBSERVED_GIT = """#!{python}
import json, os, sys, time
argv = sys.argv[1:]
with open({log!r}, "a") as handle:
    handle.write(json.dumps(argv) + "\\n")
with open({envs!r}, "a") as handle:
    handle.write(json.dumps(dict(os.environ)) + "\\n")
i = 0
while argv[i].startswith("-"):
    i += 2 if argv[i] in ("-c", "-C") else 1
name = " ".join(argv[i : i + 2]) if argv[i] == "worktree" else argv[i]
fault = {faults!r}.get("git:" + name)
print({canary!r}, file=sys.stderr, flush=True)
if fault:
    print({canary!r}, flush=True)
    if fault == "hang":
        time.sleep(60)
    sys.exit(0 if fault == "lie" else 1)
os.execv({git!r}, [{git!r}] + argv)
"""

# The observation operations under test: name -> call on a launched order.
_OPERATIONS = {
    "poll": lambda runner, handle, description: runner.poll(ORDER_ID, handle),
    "cancel": lambda runner, handle, description: runner.cancel(ORDER_ID, handle),
    "collect": lambda runner, handle, description: runner.collect(
        ORDER_ID, handle, description
    ),
    "release": lambda runner, handle, description: runner.release(
        ORDER_ID, handle, description
    ),
}

# The commands each operation runs on a launched order (`lsof` on macOS only; Linux reads /proc).
_COMMANDS = {
    "poll": {"agents"},
    "cancel": {"agents", "stop"}  # stop only; `rm` runs in release (FR-013, research R10)
    | ({"lsof"} if sys.platform == "darwin" else set()),
    "collect": {
        f"git {name}"
        for name in ("rev-parse", "config", "symbolic-ref", "status", "add", "commit")
    },
    # `worktree list` runs only when the checkout is already gone, as on a second release.
    "release": {
        "agents",
        "stop",
        "rm",
        "git config",
        "git worktree remove",
        "git worktree list",
    },
}

# Stands for the `Outputs` of the launched order, whose checkout path is only known per test.
_COLLECTED = object()

# `lsof` is the process scan on macOS only. Elsewhere these cases are left out, not skipped:
# the suite fails on any skip it does not expect.
_LSOF_FAULTS = (
    ("non-zero-exit", "hang", "unparseable", "oversized", "caller-missing", "elsewhere")
    if sys.platform == "darwin"
    else ()
)

# (operation, case, faults, fields overwritten in the listed session, expected)
# `faults` gives the stand-in's mode by command ("git:<subcommand>" for git), "relisting" for the
# listing after removal, "scan" for the process scan and "work" for what the checkout holds.
# `expected` is RunnerError, or the value the operation must return despite the canary it was shown.
_OBSERVED_OUTPUTS = [
    ("poll", "non-zero-exit", {"agents": "canary"}, {}, RunnerError),
    ("poll", "hang", {"agents": "hang"}, {}, RunnerError),
    ("poll", "invalid-listing", {"agents": "badjson"}, {}, RunnerError),
    ("poll", "malformed-id", {}, {"id": CANARY}, RunnerError),
    ("poll", "missing-executable", {}, {}, RunnerError),
    ("poll", "unrecognized-state", {}, {"state": CANARY}, Poll("unknown", None)),
    ("poll", "malformed-session-id", {}, {"sessionId": CANARY}, Poll("finished", None)),
    ("poll", "extra-field", {}, {"note": CANARY}, Poll("finished", None)),
    ("cancel", "listing-non-zero-exit", {"agents": "canary"}, {}, RunnerError),
    ("cancel", "listing-hang", {"agents": "hang"}, {}, RunnerError),
    ("cancel", "invalid-listing", {"agents": "badjson"}, {}, RunnerError),
    ("cancel", "malformed-id", {}, {"id": CANARY}, RunnerError),
    ("cancel", "missing-executable", {}, {}, RunnerError),
    ("cancel", "relisting-non-zero-exit", {"relisting": "canary"}, {}, RunnerError),
    ("cancel", "relisting-hang", {"relisting": "hang"}, {}, RunnerError),
    ("cancel", "invalid-relisting", {"relisting": "badjson"}, {}, RunnerError),
    # `cancel` runs `stop` only (FR-013, research R10; `rm` is release's, covered below): a failed
    # `stop` leaves the listed session with its process, so the stop is unconfirmed.
    ("cancel", "stop-fails", {"stop": "canary"}, {"state": CANARY}, RunnerError),
    ("cancel", "stop-hang", {"stop": "hang"}, {}, RunnerError),
    ("cancel", "extra-field", {}, {"note": CANARY}, None),
    ("cancel", "scan-os-error", {"scan": "os-error"}, {}, RunnerError),
    ("cancel", "process-survives", {"scan": "survivor"}, {}, RunnerError),
    *[
        (
            "cancel",
            f"scan-{fault}",
            {"scan": fault},
            {},
            None if fault == "elsewhere" else RunnerError,
        )
        for fault in _LSOF_FAULTS
    ],
    *[
        (
            "collect",
            f"git-{name}-{fault}",
            {f"git:{name}": fault},
            {},
            RunnerError,
        )
        for name in ("rev-parse", "config", "symbolic-ref", "status", "add", "commit")
        for fault in ("exit", "hang")
    ],
    # The canary as git's answer: a path that does not exist, then another branch.
    ("collect", "git-rev-parse-lie", {"git:rev-parse": "lie"}, {}, RunnerError),
    ("collect", "git-symbolic-ref-lie", {"git:symbolic-ref": "lie"}, {}, RunnerError),
    # The canary as the list of configuration names, which defines no hook.
    ("collect", "git-config-lie", {"git:config": "lie"}, {}, _COLLECTED),
    ("collect", "git-status-lie", {"git:status": "lie"}, {}, _COLLECTED),
    ("collect", "canary-in-work", {}, {}, _COLLECTED),
    ("collect", "missing-git", {}, {}, RunnerError),
    ("collect", "nested-git", {"work": "nested-git"}, {}, RunnerError),
    ("collect", "unreadable-directory", {"work": "unreadable"}, {}, RunnerError),
    ("collect", "malformed-handle", {}, {}, RunnerError),
    ("release", "listing-non-zero-exit", {"agents": "canary"}, {}, RunnerError),
    ("release", "listing-hang", {"agents": "hang"}, {}, RunnerError),
    ("release", "invalid-listing", {"agents": "badjson"}, {}, RunnerError),
    ("release", "malformed-id", {}, {"id": CANARY}, RunnerError),
    ("release", "missing-executable", {}, {}, RunnerError),
    ("release", "session-not-over", {}, {"state": CANARY}, RunnerError),
    ("release", "relisting-non-zero-exit", {"relisting": "canary"}, {}, RunnerError),
    ("release", "relisting-hang", {"relisting": "hang"}, {}, RunnerError),
    ("release", "invalid-relisting", {"relisting": "badjson"}, {}, RunnerError),
    # `rm` removes the session whatever `stop` did; without `rm` it stays listed.
    ("release", "stop-fails", {"stop": "canary"}, {}, None),
    ("release", "stop-hang", {"stop": "hang"}, {}, None),
    ("release", "rm-fails", {"rm": "canary"}, {}, RunnerError),
    ("release", "rm-hang", {"rm": "hang"}, {}, RunnerError),
    ("release", "extra-field", {}, {"note": CANARY}, None),
    *[
        (
            "release",
            f"git-{name.replace(' ', '-')}-{fault}",
            {f"git:{name}": fault, **work},
            {},
            RunnerError,
        )
        for name, work in (
            ("config", {}),
            ("worktree remove", {}),
            ("worktree list", {"work": "absent"}),
        )
        for fault in ("exit", "hang")
    ],
    # The canary as the list of configuration names, then as the list of worktrees.
    ("release", "git-config-lie", {"git:config": "lie"}, {}, None),
    (
        "release",
        "git-worktree-list-lie",
        {"git:worktree list": "lie", "work": "absent"},
        {},
        None,
    ),
    ("release", "missing-git", {}, {}, RunnerError),
    ("release", "malformed-handle", {}, {}, RunnerError),
]


def _observed_claude(base, modes, after="rm"):
    path = base / "bin" / "claude"
    path.parent.mkdir(exist_ok=True)
    path.write_text(
        _OBSERVED_CLAUDE.format(
            python=sys.executable,
            envs=str(base / "envs.jsonl"),
            modes=modes,
            after=after,
            log=str(base / "stub.log"),
            stub=str(STUB),
            canary=CANARY,
        )
    )
    path.chmod(0o755)
    return path


def _observed_git(base, faults):
    path = base / "bin" / "git"
    path.write_text(
        _OBSERVED_GIT.format(
            python=sys.executable,
            log=str(base / "git.log"),
            envs=str(base / "envs.jsonl"),
            faults=faults,
            canary=CANARY,
            git=shutil.which("git"),
        )
    )
    path.chmod(0o755)
    return path


def _git_subcommand(argv):
    i = 0
    while argv[i].startswith("-"):
        i += 2 if argv[i] in ("-c", "-C") else 1
    return " ".join(argv[i : i + 2]) if argv[i] == "worktree" else argv[i]


def _leave_work(base):
    """Leave the checkout dirty, with the canary in git's own output; return the checkout."""
    # A throwaway HOME, so the commit needs an identity of its own.
    (base / ".gitconfig").write_text(
        "[user]\n\tname = t\n\temail = t@example.invalid\n"
    )
    checkout = base / "runner-root" / ORDER_ID / "work"
    (checkout / CANARY).write_text(CANARY)
    return checkout


def _faulty_scan(base, monkeypatch, fault):
    """Make the process scan fail with the canary in what it reads; return the "it ran" marker."""
    ran = base / "scan-ran"
    if fault == "os-error":

        def scan(*_args):
            ran.touch()
            raise OSError(CANARY)

        monkeypatch.setattr(claude_local_control, "_lsof_directories", scan)
        monkeypatch.setattr(claude_local_control, "_proc_directories", scan)
        return ran
    path = base / "bin" / "lsof"
    path.write_text(
        _OBSERVED_LSOF.format(
            python=sys.executable,
            ran=str(ran),
            canary=CANARY,
            fault=fault,
            caller=os.getpid(),
        )
    )
    path.chmod(0o755)
    monkeypatch.setattr(claude_local_control, "_LSOF", str(path))
    if fault == "hang":
        monkeypatch.setattr(claude_local_control, "_SCAN_TIMEOUT", 1.5)
    return ran


def _launched_order(base, env):
    """Launch one order with a well-behaved stand-in; return (handle, launch description)."""
    repo, sha = make_repo(base)
    description = launch_description(repo, sha)
    runner = make_runner(base, _observed_claude(base, {}), env)
    return runner.launch(ORDER_ID, description), description


@pytest.mark.parametrize(
    ("operation", "case", "faults", "session_fields", "expected"),
    _OBSERVED_OUTPUTS,
    ids=[
        "-".join(row[:2] if isinstance(row[0], str) else row.values[:2])
        for row in _OBSERVED_OUTPUTS
    ],
)
def test_observation_failures_never_carry_runner_text(
    tmp_path, monkeypatch, operation, case, faults, session_fields, expected
):
    """005 FR-016: 0 canary occurrences in what an observation returns or raises."""
    from software_factory.runners.claude_local import ClaudeLocalRunner, Timeouts

    guard = signal_guard.install(monkeypatch)  # `cancel` sends real signals
    env = {"PATH": os.environ["PATH"], "HOME": str(tmp_path), "USER": "tester"}
    handle, description = _launched_order(tmp_path, env)
    sessions_file = tmp_path / "stub.log.sessions"
    sessions = [{**s, **session_fields} for s in json.loads(sessions_file.read_text())]
    sessions_file.write_text(json.dumps(sessions))
    claude = _observed_claude(
        tmp_path, faults, after="stop" if operation == "cancel" else "rm"
    )
    if case == "missing-executable":
        claude = tmp_path / "bin" / f"absent-{CANARY}"
    git = _observed_git(tmp_path, faults)
    if case == "missing-git":
        git = tmp_path / "bin" / f"absent-{CANARY}"
    runner = ClaudeLocalRunner(
        root=tmp_path / "runner-root",
        claude=str(claude),
        git=str(git),
        env=env,
        **runner_home_kwargs(tmp_path),
        timeouts=Timeouts(
            start=1.5, stop=1.5, git=1.5 if "hang" in faults.values() else 20.0
        ),
    )
    unreadable = None
    if operation in ("collect", "release"):
        checkout = _leave_work(tmp_path)
        if faults.get("work") == "absent":
            checkout.rename(tmp_path / "moved-away")
        if expected is _COLLECTED:
            expected = Outputs(f"factory/{ORDER_ID}", str(checkout), settings_unchanged=True)
        if faults.get("work") == "nested-git":
            (checkout / f"{CANARY}-nested" / ".git").mkdir(parents=True)
        if faults.get("work") == "unreadable":
            unreadable = checkout / f"{CANARY}-closed"
            unreadable.mkdir(mode=0o000)
    if case == "malformed-handle":
        handle = CANARY
    scan = faults.get("scan")
    survivor = None
    if scan == "survivor":
        # A real process in the checkout whose kill is dropped, so the scan keeps reading its path.
        workdir = tmp_path / "runner-root" / ORDER_ID / "work" / CANARY
        workdir.mkdir()
        survivor = subprocess.Popen(["sleep", "60"], cwd=workdir)
        guard.swallow.add(survivor.pid)
    elif scan:
        scan_ran = _faulty_scan(tmp_path, monkeypatch, scan)
    before = len(calls(tmp_path / "stub.log"))

    try:
        result, exc = _OPERATIONS[operation](runner, handle, description), None
    except Exception as raised:  # noqa: BLE001 - the test inspects what was raised
        result, exc = None, raised
    finally:
        if unreadable is not None:
            unreadable.chmod(0o700)
        if survivor is not None:
            guard.swallow.clear()
            survivor.kill()
            survivor.wait()

    assert guard.refused == [], "no process outside the test's own may be signalled"
    # The canary must really have been shown to the runner.
    ran = [call["argv"][0] for call in calls(tmp_path / "stub.log")[before:]]
    git_log = tmp_path / "git.log"
    git_ran = (
        [_git_subcommand(json.loads(line)) for line in git_log.read_text().splitlines()]
        if git_log.exists()
        else []
    )
    if case == "malformed-handle":
        assert ran == [] and git_ran == [], "a malformed handle must run nothing"
    else:
        if operation != "collect" and case != "missing-executable":
            assert "agents" in ran and set(faults) & {"stop", "rm"} <= set(ran), ran
        for name in (k.removeprefix("git:") for k in faults if k.startswith("git:")):
            if expected is RunnerError:
                # The faulty command is the one that ended the operation: no git runs after it.
                assert git_ran[-1] == name, git_ran
            else:
                assert name in git_ran, git_ran
    if "relisting" in faults:
        assert ran.count("agents") == 2, ran
    if survivor is not None:
        assert guard.sent_to(survivor.pid), "the scan must have found the process"
    elif scan:
        assert scan_ran.exists(), "the faulty scan must have run"
    if expected is RunnerError:
        assert type(exc) is RunnerError, (
            f"{operation} must raise RunnerError, got raised={exc!r} result={result!r}"
        )
        text = _exception_text(exc)
    else:
        assert exc is None, f"{operation} must return, raised {exc!r}"
        text = f"{result!s}\n{result!r}"
    assert text.count(CANARY) == 0, (
        "the canary must occur 0 times in the return value, or in the exception message, args, "
        f"repr, cause, context and traceback (FR-016); found {text.count(CANARY)}"
    )
    if expected is RunnerError:
        assert exc.args == () and _chain(exc) == [exc], (
            "the failure must be one argument-less error with no chain (FR-016)"
        )
    else:
        assert result == expected


@pytest.mark.parametrize("operation", list(_OPERATIONS))
def test_observation_commands_use_the_allowlist(tmp_path, monkeypatch, operation):
    """005 FR-016: list-form commands, no shell, only PATH, HOME, USER, no spend cap."""
    guard = signal_guard.install(monkeypatch)  # `cancel` sends real signals
    allowed = {"PATH": os.environ["PATH"], "HOME": str(tmp_path), "USER": "tester"}
    extra = {"ANTHROPIC_API_KEY": "sk-should-not-leak", "LOGNAME": "tester"}
    for name, value in extra.items():  # also real, in case the runner reads them
        monkeypatch.setenv(name, value)
    handle, description = _launched_order(tmp_path, allowed)
    runner_home = runner_home_kwargs(tmp_path)["runner_home"]
    runner = make_runner(
        tmp_path,
        tmp_path / "bin" / "claude",
        {**allowed, **extra},
        git=_observed_git(tmp_path, {}),
    )
    if operation in ("collect", "release"):
        _leave_work(tmp_path)
    envs = tmp_path / "envs.jsonl"
    envs.unlink()
    started = []

    class RecordingPopen(subprocess.Popen):
        def __init__(self, args, *rest, **kwargs):
            started.append((args, kwargs))
            super().__init__(args, *rest, **kwargs)

    monkeypatch.setattr(subprocess, "Popen", RecordingPopen)

    _OPERATIONS[operation](runner, handle, description)
    if operation == "release":
        _OPERATIONS[operation](runner, handle, description)

    assert guard.refused == [], "no process outside the test's own may be signalled"
    ran = {
        f"git {_git_subcommand(args[1:])}"
        if args[0] == str(tmp_path / "bin" / "git")
        else "lsof"
        if args[0] == "/usr/sbin/lsof"
        else args[1]
        for args, _kwargs in started
    }
    assert ran == _COMMANDS[operation], f"{operation} ran {ran}"
    # 009 FR-010: the leftover commit's git also takes no user or system setting and fetches nothing.
    git_env = dict(allowed)
    if operation == "collect":
        git_env.update(
            GIT_CONFIG_GLOBAL="/dev/null",
            GIT_CONFIG_NOSYSTEM="1",
            GIT_ATTR_NOSYSTEM="1",
            GIT_NO_LAZY_FETCH="1",
        )
    for args, kwargs in started:
        assert isinstance(args, list) and not kwargs.get("shell"), (
            f"commands take a list of arguments and no shell (FR-016): {args!r}"
        )
        # FR-008 (plan-sourced: research R11): `claude` runs with HOME=<runner home>, everything
        # else (the factory's git, the macOS scan) keeps the operator HOME; PATH and USER unchanged.
        expected_env = (
            {**allowed, "HOME": str(runner_home)}
            if args[0] == str(tmp_path / "bin" / "claude")
            else git_env
        )
        assert kwargs.get("env") == expected_env, (
            f"{args!r} must get exactly PATH, HOME, USER, with HOME the runner home for `claude` "
            "and the operator HOME for git, plus the leftover commit's git variables (FR-016, FR-008)"
        )
        assert not any("budget" in str(arg) for arg in args), (
            f"no spend cap may be passed (FR-016): {args!r}"
        )
    received = [json.loads(line) for line in envs.read_text().splitlines()]
    assert received, "the stand-in must have recorded the environment it received"
    for environment in received:
        # added by the Python stand-in's own interpreter (locale coercion, macOS), not the runner
        environment.pop("LC_CTYPE", None)
        environment.pop("__CF_USER_TEXT_ENCODING", None)
        assert environment in (git_env, {**allowed, "HOME": str(runner_home)}), (
            "every process must receive exactly PATH, HOME, USER, the HOME being the runner home "
            f"(claude) or the operator home (git), got {environment} (FR-016, FR-008)"
        )
    assert operation == "collect" or {**allowed, "HOME": str(runner_home)} in received, (
        "the `claude` stand-in must have received HOME=<runner home> (FR-008)"
    )


def _git_runs_configured_hooks():
    """Hooks defined in configuration (`hook.<name>.command`) arrived in git 2.54."""
    version = subprocess.run(
        ["git", "--version"], check=True, capture_output=True, text=True
    ).stdout.split()[2]
    return tuple(int(part) for part in version.split(".")[:2]) >= (2, 54)


@pytest.mark.parametrize(
    "hook_name", ["x", f"{CANARY}=b"], ids=["plain-name", "name-with-equals"]
)
def test_collect_runs_no_configured_hook(tmp_path, hook_name):
    """005 FR-005: neither core.hooksPath nor --no-verify reaches a hook defined in configuration.

    A name containing "=" cannot be disabled with `-c`, so collect must refuse and commit nothing.
    """
    env = {"PATH": os.environ["PATH"], "HOME": str(tmp_path), "USER": "tester"}
    handle, description = _launched_order(tmp_path, env)
    runner = make_runner(tmp_path, tmp_path / "bin" / "claude", env)
    checkout = _leave_work(tmp_path)
    marker = tmp_path / "hook-ran"
    script = tmp_path / "bin" / "hook"
    script.write_text(f'#!/bin/sh\necho ran >> "{marker}"\n')
    script.chmod(0o755)
    # Written after the launch, whose own `git worktree add` is not under test.
    with (tmp_path / "source-repo" / ".git" / "config").open("a") as config:
        config.write(
            f'[hook "{hook_name}"]\n\tcommand = "{script}"\n'
            "\tevent = post-commit\n\tevent = prepare-commit-msg\n"
            "\tevent = post-index-change\n"
        )
    base = description["args"]["base_sha"]

    try:
        result, exc = runner.collect(ORDER_ID, handle, description), None
    except RunnerError as raised:
        result, exc = None, raised

    assert not marker.exists(), "collect must run no hook defined in configuration"
    commits = int(git_out(checkout, "rev-list", "--count", f"{base}..HEAD"))
    if "=" in hook_name:
        assert exc is not None, f"collect must refuse the name, returned {result!r}"
        assert exc.args == () and _chain(exc) == [exc]
        assert _exception_text(exc).count(CANARY) == 0
        assert commits == 0, "a refused collect must commit nothing"
    else:
        assert exc is None and result == Outputs(f"factory/{ORDER_ID}", str(checkout), settings_unchanged=True)
        assert commits == 1, "collect must commit what the run left"

    # Control: the same configuration does run its hook under plain git. An older git ignores
    # configured hooks, so there is nothing to control for there.
    if _git_runs_configured_hooks():
        git_out(checkout, "commit", "-q", "--allow-empty", "-m", "control")
        assert marker.exists(), "the hook is not set up to run, so the check above is empty"


def _release_order(base, git_faults=None):
    """A launched order with work left in its checkout; return what a release needs."""
    env = {"PATH": os.environ["PATH"], "HOME": str(base), "USER": "tester"}
    handle, description = _launched_order(base, env)
    runner = make_runner(
        base, base / "bin" / "claude", env, git=_observed_git(base, git_faults or {})
    )
    return env, runner, handle, description, _leave_work(base)


def _git_calls(base):
    log = base / "git.log"
    if not log.exists():
        return []
    return [json.loads(line) for line in log.read_text().splitlines()]


def test_release_removes_the_worktree_with_configured_hooks_disabled(tmp_path):
    """005 FR-006: `git worktree remove` gets every configuration-defined hook switched off.

    git 2.56 fires no hook on `worktree remove --force`, so no marker can show the difference there;
    the marker covers a git that does, and the arguments are what pins the behaviour today.
    """
    _env, runner, handle, description, checkout = _release_order(tmp_path)
    marker = tmp_path / "hook-ran"
    script = tmp_path / "bin" / "hook"
    script.write_text(f'#!/bin/sh\necho ran >> "{marker}"\n')
    script.chmod(0o755)
    # Written after the launch, whose own `git worktree add` is not under test.
    with (tmp_path / "source-repo" / ".git" / "config").open("a") as config:
        config.write(
            f'[hook "x"]\n\tcommand = "{script}"\n'
            "\tevent = post-checkout\n\tevent = post-index-change\n"
            "\tevent = reference-transaction\n"
        )

    runner.release(ORDER_ID, handle, description)

    assert not checkout.exists(), "release must remove the checkout"
    assert not marker.exists(), "release must run no hook defined in configuration"
    removals = [
        argv
        for argv in _git_calls(tmp_path)
        if _git_subcommand(argv) == "worktree remove"
    ]
    assert len(removals) == 1, removals
    before_command = removals[0][: removals[0].index("worktree")]
    assert ("-c", "hook.x.enabled=false") in zip(before_command, before_command[1:]), (
        f"`git worktree remove` must disable the configured hook: {removals[0]}"
    )


# `claude` stand-in for a session that, while it is being removed, moves its checkout aside and leaves
# a symlink to `target` (holding a copy of the checkout's `.git` file) in its place.
_SWAPPING_CLAUDE = """#!{python}
import os, shutil, sys
if sys.argv[1] == "rm":
    shutil.copy({checkout!r} + "/.git", {target!r} + "/.git")
    os.rename({checkout!r}, {aside!r})
    os.symlink({target!r}, {checkout!r})
os.environ["STUB_MODE"] = "ok"
os.environ["STUB_LOG"] = {log!r}
os.execv({python!r}, [{python!r}, {stub!r}] + sys.argv[1:])
"""


def test_release_refuses_a_checkout_swapped_for_a_symlink_while_stopping(tmp_path):
    """005 FR-007: the checkout is checked again just before removal, so no link is followed."""
    _env, runner, handle, description, checkout = _release_order(tmp_path)
    target = tmp_path / "not-the-factorys"
    target.mkdir()
    (target / "keep.txt").write_text("mine\n")
    claude = tmp_path / "bin" / "claude"
    claude.write_text(
        _SWAPPING_CLAUDE.format(
            python=sys.executable,
            checkout=str(checkout),
            target=str(target),
            aside=str(tmp_path / "moved-away"),
            log=str(tmp_path / "stub.log"),
            stub=str(STUB),
        )
    )

    try:
        result, exc = runner.release(ORDER_ID, handle, description), None
    except RunnerError as raised:
        result, exc = None, raised

    assert checkout.is_symlink(), "the stand-in must have swapped the checkout"
    assert exc is not None, f"release must refuse the symlink, returned {result!r}"
    assert exc.args == () and _chain(exc) == [exc]
    assert sorted(p.name for p in target.iterdir()) == [".git", "keep.txt"], (
        "the symlink's target must be left alone"
    )
    assert (target / "keep.txt").read_text() == "mine\n"
    assert "worktree remove" not in map(_git_subcommand, _git_calls(tmp_path))


@pytest.mark.parametrize("lock", ["order", "repository"])
def test_release_waits_for_the_order_and_repository_locks(tmp_path, lock):
    """005 FR-016: release removes nothing while another holder has either lock, then gives up."""
    from software_factory.runners.claude_local import ClaudeLocalRunner, Timeouts

    env, holder, handle, description, checkout = _release_order(tmp_path)
    runner = ClaudeLocalRunner(
        root=tmp_path / "runner-root",
        claude=str(tmp_path / "bin" / "claude"),
        git=str(tmp_path / "bin" / "git"),
        env=env,
        timeouts=Timeouts(lock=0.2),
        **runner_home_kwargs(tmp_path),
    )
    held = (
        holder._order_lock(ORDER_ID)
        if lock == "order"
        else holder._repo_lock(description["args"]["repo"])
    )

    with held:
        try:
            result, exc = runner.release(ORDER_ID, handle, description), None
        except RunnerError as raised:
            result, exc = None, raised

    assert exc is not None, f"release must give up on the {lock} lock, got {result!r}"
    assert exc.args == () and _chain(exc) == [exc]
    assert (checkout / CANARY).exists(), "the checkout must be left in place"
    assert "worktree remove" not in map(_git_subcommand, _git_calls(tmp_path))
    # Control: with the lock free the same release goes through.
    runner.release(ORDER_ID, handle, description)
    assert not checkout.exists()


# What was done to `<order dir>/settings.json` after the launch. The four tamper kinds are
# plan-sourced: contracts/runner-hardening.md "Collect" and tasks.md T061; the spec (FR-011) states
# only "still present with exactly the constant's SHA-256; a missing file counts as changed".
def _tamper_edit(settings):
    settings.write_bytes(b'{"permissions":{"deny":[]}}')


def _tamper_symlink(settings):
    # The target holds the very bytes of the constant, so only refusing the link can say "changed".
    target = settings.with_name("elsewhere.json")
    target.write_bytes(settings.read_bytes())
    settings.unlink()
    settings.symlink_to(target)


def _tamper_unreadable(settings):
    settings.chmod(0)
    try:
        settings.read_bytes()
    except OSError:
        return
    # Root reads through mode 0, so make the path unreadable by being no file at all.
    settings.chmod(0o600)
    settings.unlink()
    settings.mkdir()


_SETTINGS_CASES = [
    pytest.param(None, True, id="untouched"),
    pytest.param(_tamper_edit, False, id="edited"),
    pytest.param(_tamper_symlink, False, id="symlink"),
    pytest.param(_tamper_unreadable, False, id="unreadable"),
    pytest.param(lambda settings: settings.unlink(), False, id="deleted"),
]


@pytest.mark.parametrize(("tamper", "expected"), _SETTINGS_CASES)
def test_collect_reports_settings_unchanged(tmp_path, tamper, expected):
    """007 FR-011: collect reports whether the settings file still has the constant's SHA-256."""
    env = {"PATH": os.environ["PATH"], "HOME": str(tmp_path), "USER": "tester"}
    handle, description = _launched_order(tmp_path, env)
    runner = make_runner(tmp_path, tmp_path / "bin" / "claude", env)
    _leave_work(tmp_path)
    settings = tmp_path / "runner-root" / ORDER_ID / "settings.json"
    assert settings.is_file(), "setup: the launch must have written settings.json"
    if tamper is not None:
        tamper(settings)

    try:
        result = runner.collect(ORDER_ID, handle, description)
    except RunnerError as exc:
        pytest.fail(f"collect must report a changed settings file, not refuse (FR-011): {exc!r}")

    reported = getattr(result, "settings_unchanged", "<no such field>")
    assert reported is expected, (
        f"collect must report Outputs.settings_unchanged={expected!r} "
        f"({'untouched' if tamper is None else 'tampered'} settings file), got {reported!r} (FR-011)"
    )
