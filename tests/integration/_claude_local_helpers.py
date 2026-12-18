"""Shared helpers for the claude-local launch tests (spec FR-012).

The runner clears the environment to PATH/HOME/USER, so the stand-in `claude` is reached through a
per-test wrapper script: it records the environment it received, sets the ``STUB_*`` variables, then
execs ``tests/fakes/claude_stub.py`` with an absolute interpreter.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

STUB = Path(__file__).resolve().parent.parent / "fakes" / "claude_stub.py"
ORDER_ID = "ord-0001"
BRIEF = "--permission-mode=bypassPermissions do the work; then stop"
MODEL = "claude-haiku-5-5"

_WRAPPER = """#!{python}
import json, os, sys
with open({envfile!r}, "w") as handle:
    json.dump(dict(os.environ), handle)
with open({argv0file!r}, "w") as handle:
    handle.write(sys.argv[0])
os.environ["STUB_MODE"] = {mode!r}
os.environ["STUB_LOG"] = {log!r}
os.execv({python!r}, [{python!r}, {stub!r}] + sys.argv[1:])
"""


def make_wrapper(tmp_path: Path, mode: str = "ok") -> tuple[Path, Path, Path]:
    """Write an executable wrapper; return (wrapper, stub call log, received-environment dump)."""
    log = tmp_path / "stub.log"
    envfile = tmp_path / "wrapper-env.json"
    wrapper = tmp_path / "bin" / "claude"
    wrapper.parent.mkdir(exist_ok=True)
    wrapper.write_text(
        _WRAPPER.format(
            python=sys.executable,
            envfile=str(envfile),
            argv0file=str(tmp_path / "wrapper-argv0.txt"),
            mode=mode,
            log=str(log),
            stub=str(STUB),
        )
    )
    wrapper.chmod(0o755)
    return wrapper, log, envfile


def make_repo(tmp_path: Path) -> tuple[str, str]:
    """Create a git repository with one commit; return (absolute path, commit sha)."""
    repo = tmp_path / "source-repo"
    repo.mkdir()
    env = {
        "PATH": os.environ["PATH"],
        "HOME": str(tmp_path),
        "GIT_AUTHOR_NAME": "t",
        "GIT_AUTHOR_EMAIL": "t@example.invalid",
        "GIT_COMMITTER_NAME": "t",
        "GIT_COMMITTER_EMAIL": "t@example.invalid",
    }
    for cmd in (
        ["git", "init", "-q", "-b", "main"],
        ["git", "commit", "-q", "--allow-empty", "-m", "base"],
    ):
        subprocess.run(cmd, cwd=repo, env=env, check=True)
    sha = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=repo,
        env=env,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    return str(repo), sha


def launch_description(
    repo: str, sha: str, order_id: str = ORDER_ID, **overrides
) -> dict:
    """A sealed launch description as the data model defines it (model + the five args)."""
    args = {
        "brief": BRIEF,
        "repo": repo,
        "base_sha": sha,
        "branch": f"factory/{order_id}",
        "permission_mode": "acceptEdits",
    }
    return {"model": MODEL, "args": {**args, **overrides}}


def make_runner(
    tmp_path: Path, claude: Path, env: dict[str, str], git: Path | None = None
):
    """Build a ClaudeLocalRunner under tmp_path; a missing class is a failed assertion."""
    import software_factory.runners.claude_local as module

    cls = getattr(module, "ClaudeLocalRunner", None)
    assert cls is not None, (
        "software_factory.runners.claude_local must define ClaudeLocalRunner"
    )
    extra = {} if git is None else {"git": str(git)}
    return cls(
        root=tmp_path / "runner-root",
        claude=str(claude),
        env=env,
        **runner_home_kwargs(tmp_path),
        **extra,
    )


def calls(log: Path) -> list[dict]:
    """Every recorded stub invocation, in order."""
    if not log.exists():
        return []
    return [json.loads(line) for line in log.read_text().splitlines() if line]


def start_calls(log: Path) -> list[dict]:
    """The recorded invocations that started a background session."""
    return [c for c in calls(log) if "--bg" in c["argv"]]


def try_launch(runner, order_id: str, description: dict):
    """Run `launch`; return (handle, None) or (None, the RunnerError) so a test can assert on either."""
    from software_factory.runners._proc import RunnerError

    try:
        return runner.launch(order_id, description), None
    except RunnerError as exc:
        return None, exc


def git_out(cwd, *argv: str) -> str:
    """Run a real git command with a minimal environment and return its stripped stdout."""
    env = {
        "PATH": os.environ["PATH"],
        "HOME": str(cwd),
        "GIT_AUTHOR_NAME": "t",
        "GIT_AUTHOR_EMAIL": "t@example.invalid",
        "GIT_COMMITTER_NAME": "t",
        "GIT_COMMITTER_EMAIL": "t@example.invalid",
    }
    return subprocess.run(
        ["git", *argv], cwd=cwd, env=env, check=True, capture_output=True, text=True
    ).stdout.strip()


def branch_names(repo: str) -> list[str]:
    """Sorted local branch names of `repo` (the content of `git branch --list`, markers removed)."""
    out = git_out(repo, "branch", "--list", "--format=%(refname:short)")
    return sorted(line for line in out.splitlines() if line)


def source_repo_state(repo: str) -> dict:
    """What SC-003 says a launch must leave alone: porcelain status, HEAD, tree snapshot, branches."""
    from tests.support.tree import snapshot

    return {
        "status": git_out(repo, "status", "--porcelain"),
        "head": git_out(repo, "rev-parse", "HEAD"),
        "tree": snapshot(repo),
        "branches": branch_names(repo),
    }


def assert_source_repo_untouched(repo: str, before: dict, added_branches=()) -> None:
    """The one shared SC-003 check used by every launching test (FR-004).

    The source repository's `git status --porcelain`, `git rev-parse HEAD` and tree snapshot equal
    `before`, and its branch list equals the prior list plus exactly `added_branches`.
    """
    from tests.support.tree import diff

    after = source_repo_state(repo)
    assert after["status"] == before["status"], (
        "the source repository's `git status --porcelain` must be unchanged (SC-003)"
    )
    assert after["head"] == before["head"], (
        "the source repository's `git rev-parse HEAD` must be unchanged (SC-003)"
    )
    assert diff(before["tree"], after["tree"]) == {
        "added": [],
        "changed": [],
        "removed": [],
    }, "the source repository's working tree must be unchanged (SC-003)"
    assert after["branches"] == sorted([*before["branches"], *added_branches]), (
        f"`git branch --list` must equal the prior list plus exactly {sorted(added_branches)} "
        f"(SC-003, FR-004), got {after['branches']}"
    )


_GIT_LOGGER = """#!{python}
import json, os, sys, time
with open({log!r}, "a") as handle:
    handle.write(json.dumps(sys.argv[1:]) + "\\n")
if {rendezvous} and "worktree" in sys.argv and "add" in sys.argv:
    gate = {gate!r}
    os.makedirs(gate, exist_ok=True)
    open(os.path.join(gate, str(os.getpid())), "w").close()
    deadline = time.monotonic() + 0.25
    while len(os.listdir(gate)) < {rendezvous} and time.monotonic() < deadline:
        time.sleep(0.005)
os.execv({git!r}, [{git!r}] + sys.argv[1:])
"""


def make_git_logger(tmp_path: Path, rendezvous: int = 0) -> tuple[Path, Path]:
    """A `git` stand-in that records its argv then runs the real git; return (executable, log).

    With `rendezvous=N`, each `git worktree add` waits (at most 0.25 s) until N such calls have arrived,
    so N concurrent launches really do reach git at the same moment.
    """
    import shutil

    log = tmp_path / "git-calls.jsonl"
    script = tmp_path / "bin" / "git"
    script.parent.mkdir(exist_ok=True)
    script.write_text(
        _GIT_LOGGER.format(
            python=sys.executable,
            log=str(log),
            git=shutil.which("git"),
            rendezvous=rendezvous,
            gate=str(tmp_path / "git-gate"),
        )
    )
    script.chmod(0o755)
    return script, log


def mutating_git_calls(log: Path) -> list[list[str]]:
    """The recorded git calls that could change a checkout, a branch or a ref."""
    if not log.exists():
        return []
    found = []
    for line in log.read_text().splitlines():
        argv = json.loads(line)
        i = 0
        while i < len(argv) and argv[i] in ("-c", "-C"):
            i += 2
        sub, rest = (argv[i], argv[i + 1 :]) if i < len(argv) else ("", [])
        if sub == "worktree":
            mutating = bool(rest) and rest[0] != "list"
        elif sub == "branch":
            # read-only only when listing/showing; any edit flag makes it mutating, and so does
            # a bare `branch <name> [<start>]` (creation)
            edits = (
                "-d",
                "-D",
                "-m",
                "-M",
                "-c",
                "-C",
                "-f",
                "-b",
                "--delete",
                "--move",
                "--copy",
            )
            listing = any(a in ("--list", "-l", "--show-current") for a in rest)
            mutating = any(a in edits for a in rest) or not listing
        else:
            mutating = sub in {
                "checkout", "switch", "reset", "clean", "restore", "stash", "update-ref",
                "commit", "merge", "rebase", "fetch", "gc", "init", "add", "rm", "mv",
            }  # fmt: skip
        if mutating:
            found.append(argv)
    return found


def runner_home_kwargs(base: Path) -> dict[str, Path]:
    """The ``runner_home``/``artefact_root`` a ClaudeLocalRunner now requires (007 FR-008..010).

    The home holds a 0600 credentials file and none of the forbidden locations; both directories
    are created on first use and reused after.
    """
    from software_factory.runner_home import CREDENTIALS_RELATIVE

    home = Path(base) / "launch-runner-home"
    creds = home / CREDENTIALS_RELATIVE
    if not creds.exists():
        creds.parent.mkdir(parents=True, exist_ok=True)
        creds.write_text("{}")
        creds.chmod(0o600)
    return {"runner_home": home, "artefact_root": Path(base) / "launch-artefacts"}
