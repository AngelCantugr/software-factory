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


def make_runner(tmp_path: Path, claude: Path, env: dict[str, str]):
    """Build a ClaudeLocalRunner under tmp_path; a missing class is a failed assertion."""
    import software_factory.runners.claude_local as module

    cls = getattr(module, "ClaudeLocalRunner", None)
    assert cls is not None, (
        "software_factory.runners.claude_local must define ClaudeLocalRunner"
    )
    return cls(root=tmp_path / "runner-root", claude=str(claude), env=env)


def calls(log: Path) -> list[dict]:
    """Every recorded stub invocation, in order."""
    if not log.exists():
        return []
    return [json.loads(line) for line in log.read_text().splitlines() if line]


def start_calls(log: Path) -> list[dict]:
    """The recorded invocations that started a background session."""
    return [c for c in calls(log) if "--bg" in c["argv"]]
