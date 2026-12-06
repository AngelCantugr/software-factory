"""Launch failures carry no runner text (FR-009, SC-002).

The expected value is fixed by the spec, not by the runner: a canary printed by the CLI and by git
(stdout and stderr) must occur 0 times in a launch failure's message and chain, and in everything the
launch leaves on disk. No order store is opened at launch time (the runner only writes under its own
root), so the on-disk check covers the runner root and the whole per-case temporary tree, file names
and file contents alike; the stand-in executables themselves (which must contain the canary to print
it) live in `bin/` and are the only thing excluded.
"""

import os
import sys
import traceback

from software_factory.runners._proc import RunnerError
from tests.integration._claude_local_helpers import (
    ORDER_ID,
    STUB,
    launch_description,
    make_repo,
    make_runner,
    make_wrapper,
    try_launch,
)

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
    import shutil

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
