"""The `local_git` verifier adapter on real temporary repositories (spec FR-005a).

Expected values come from real `git` run by these helpers, never from the adapter. Repository
configuration is written to the file directly; nothing here runs `git config`.
"""

import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

MIB = 1024 * 1024


def _git(repo: Path, *argv: str) -> str:
    env = {
        "PATH": os.environ["PATH"],
        "HOME": str(repo.parent),
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_AUTHOR_NAME": "t",
        "GIT_AUTHOR_EMAIL": "t@example.invalid",
        "GIT_COMMITTER_NAME": "t",
        "GIT_COMMITTER_EMAIL": "t@example.invalid",
    }
    return subprocess.run(
        ["git", *argv], cwd=repo, env=env, check=True, capture_output=True, text=True
    ).stdout.strip()


def _new_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "source-repo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    return repo


def _commit(repo: Path, message: str) -> str:
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "--allow-empty", "-m", message)
    return _git(repo, "rev-parse", "HEAD")


def _adapter(tmp_path: Path, behavior: str, **kwargs):
    """Build the adapter; a missing class is a failed assertion that names the wanted behavior."""
    import software_factory.verifiers.local_git as module

    cls = getattr(module, "LocalGitVerifier", None)
    assert cls is not None, (
        f"software_factory.verifiers.local_git must define LocalGitVerifier: {behavior}"
    )
    try:
        return cls(root=tmp_path / "verify-root", **kwargs)
    except TypeError as exc:
        pytest.fail(
            f"LocalGitVerifier(root=..., {', '.join(kwargs)}) is not accepted: {exc}"
        )


def test_head_ancestry_and_counts(tmp_path):
    repo = _new_repo(tmp_path)
    base = _commit(repo, "base")
    first = _commit(repo, "first")
    tip = _commit(repo, "second")
    _git(repo, "checkout", "-q", "-b", "factory/side", base)
    side = _commit(repo, "side")
    _git(repo, "checkout", "-q", "main")
    # A tag is not a branch: only refs/heads/<name> may resolve.
    _git(repo, "tag", "tag-only", base)

    verifier = _adapter(
        tmp_path,
        "head() returns the 40-hex tip of refs/heads/<branch> (None if unknown); "
        "is_ancestor() and count_commits() answer from the repository's history",
    )
    path = str(repo)

    assert verifier.head(path, "main") == tip, (
        "head() must be the tip of refs/heads/main"
    )
    assert verifier.head(path, "factory/side") == side, (
        "head() must be the tip of the named branch, not of the checked-out one"
    )
    assert verifier.head(path, "no-such-branch") is None, (
        "an unknown branch has no head"
    )
    assert verifier.head(path, "tag-only") is None, (
        "head() must look only under refs/heads/"
    )

    # Linear history: base -> first -> tip.
    assert verifier.is_ancestor(path, base, tip) is True, "base precedes tip"
    assert verifier.is_ancestor(path, tip, base) is False, "tip does not precede base"
    assert verifier.count_commits(path, base, tip) == 2, "two commits are past base"
    assert verifier.count_commits(path, first, tip) == 1, "one commit is past first"

    # Diverged: side branched from base and is not in main.
    assert verifier.is_ancestor(path, side, tip) is False, (
        "a diverged base is not an ancestor"
    )
    assert verifier.count_commits(path, side, tip) == 2, (
        "count_commits() counts commits reachable from head and not from base only"
    )

    # Equal base and head.
    assert verifier.is_ancestor(path, tip, tip) is True, "a commit is its own ancestor"
    assert verifier.count_commits(path, tip, tip) == 0, (
        "no commit is past an equal base"
    )


def test_file_facts_never_follow_links(tmp_path):
    repo = _new_repo(tmp_path)
    (repo / "report.txt").write_text("all done\n")
    (repo / "docs").mkdir()
    (repo / "docs" / "notes.md").write_text("notes\n")
    (repo / "empty.txt").write_text("")
    (repo / "run.sh").write_text("#!/bin/sh\n")
    (repo / "run.sh").chmod(0o755)
    (repo / "limit.txt").write_bytes(b"a" * MIB)
    (repo / "over.txt").write_bytes(b"a" * (MIB + 1))
    (repo / "link.txt").symlink_to("report.txt")
    head = _commit(repo, "files")
    # Facts are about the commit, not about whatever the working tree holds now.
    (repo / "report.txt").write_text("changed after the commit\n")
    (repo / "later.txt").write_text("never committed\n")

    verifier = _adapter(
        tmp_path,
        "file_kind() says file, absent or unsafe from the commit's tree without following "
        "links, and read_file() returns a regular file's text up to 1 MiB",
    )
    path = str(repo)

    def kind(name: str) -> str:
        return verifier.file_kind(path, head, name)

    assert kind("report.txt") == "file", "a regular blob is a file"
    assert kind("docs/notes.md") == "file", "a nested regular blob is a file"
    assert kind("run.sh") == "file", "an executable regular blob is a file"
    assert kind("missing.txt") == "absent", "a path not in the commit is absent"
    assert kind("later.txt") == "absent", "an uncommitted file is absent at head"
    assert kind("link.txt") == "unsafe", "a symlink must be unsafe, not followed"
    assert kind("docs") == "unsafe", "a directory must be unsafe"
    assert kind(str(repo / "report.txt")) == "unsafe", "an absolute path must be unsafe"
    assert kind("docs/../report.txt") == "unsafe", "a '..' component must be unsafe"
    assert kind("report.txt\0") == "unsafe", "a NUL in a path must be unsafe"

    assert verifier.file_size(path, head, "report.txt") == len("all done\n"), (
        "file_size() is the size of the committed blob"
    )
    assert verifier.file_size(path, head, "empty.txt") == 0, "an empty file has size 0"

    assert verifier.read_file(path, head, "report.txt") == "all done\n", (
        "read_file() returns the committed text"
    )
    assert verifier.read_file(path, head, "limit.txt") == "a" * MIB, (
        "a file of exactly 1 MiB is readable"
    )
    with pytest.raises(Exception):  # noqa: B017 - the port allows any exception
        verifier.read_file(path, head, "over.txt")
        pytest.fail("read_file() must raise for a file over 1 MiB")
    with pytest.raises(Exception):  # noqa: B017 - the port allows any exception
        verifier.read_file(path, head, "link.txt")
        pytest.fail("read_file() must raise for a symlink")


# Stand-in `git` put first on PATH: records how the adapter called it, then runs the real one.
_GIT_SHIM = """#!{python}
import json, os, sys, time
with open({log!r}, "a") as handle:
    handle.write(json.dumps({{"argv": sys.argv[1:], "cwd": os.getcwd(), "env": dict(os.environ)}}) + "\\n")
if os.path.exists({stall!r}):
    time.sleep(20)
os.execv({git!r}, [{git!r}] + sys.argv[1:])
"""


def _split_git_argv(argv: list[str]) -> tuple[list[str], str]:
    """Return (the options before the subcommand, the subcommand)."""
    index = 0
    while index < len(argv) and argv[index].startswith("-"):
        index += 2 if argv[index] in ("-c", "-C", "--git-dir", "--work-tree") else 1
    return argv[:index], argv[index] if index < len(argv) else ""


def test_hooks_off_and_timeouts(tmp_path, monkeypatch):
    repo = _new_repo(tmp_path)
    (repo / "report.txt").write_text("all done\n")
    base = _commit(repo, "base")
    head = _commit(repo, "work")

    # Three things the repository configuration can make git run, each leaving its own marker.
    markers = {
        name: tmp_path / f"ran-{name}"
        for name in ("hooks-path", "configured", "fsmonitor")
    }
    hooks = tmp_path / "evil-hooks"
    hooks.mkdir()
    for script, name in (("post-checkout", "hooks-path"), ("fsmonitor", "fsmonitor")):
        (hooks / script).write_text(f"#!/bin/sh\necho ran >> '{markers[name]}'\n")
        (hooks / script).chmod(0o755)
    with (repo / ".git" / "config").open("a") as config:
        config.write(
            f"[core]\n\thooksPath = {hooks}\n\tfsmonitor = {hooks / 'fsmonitor'}\n"
            f'[hook "sentinel"]\n\tevent = post-checkout\n'
            f"\tcommand = \"echo ran >> '{markers['configured']}'; true\"\n"
        )

    home = tmp_path / "home"
    home.mkdir()
    real_git = shutil.which("git")
    log = tmp_path / "git-calls.jsonl"
    stall = tmp_path / "stall"
    shim = tmp_path / "bin" / "git"
    shim.parent.mkdir()
    shim.write_text(
        _GIT_SHIM.format(
            python=sys.executable, log=str(log), stall=str(stall), git=real_git
        )
    )
    shim.chmod(0o755)
    monkeypatch.setenv("HOME", str(home))

    def probe(options: list[str], cwd: str, env: dict[str, str]) -> set[str]:
        """Which of the configured programs run under a git invocation's options and environment."""
        for marker in markers.values():
            marker.unlink(missing_ok=True)
        for argv in (
            ["hook", "run", "--ignore-missing", "post-checkout", "--", "0", "0", "1"],
            ["status", "--porcelain"],
        ):
            subprocess.run(
                [real_git, *options, *argv],
                cwd=cwd,
                env=env,
                check=True,
                capture_output=True,
            )
        return {name for name, marker in markers.items() if marker.exists()}

    bare_env = {
        "PATH": os.environ["PATH"],
        "HOME": str(home),
        "GIT_CONFIG_NOSYSTEM": "1",
    }
    assert probe([], str(repo), bare_env) == set(markers), (
        "setup: without protection all three configured programs must run"
    )
    for marker in markers.values():
        marker.unlink(missing_ok=True)

    monkeypatch.setenv("PATH", f"{shim.parent}{os.pathsep}{os.environ['PATH']}")
    verifier = _adapter(
        tmp_path,
        "every git call runs with the repository's hooks and fsmonitor off and a timeout",
    )
    path = str(repo)
    calls = {
        "head": lambda: verifier.head(path, "main"),
        "is_ancestor": lambda: verifier.is_ancestor(path, base, head),
        "count_commits": lambda: verifier.count_commits(path, base, head),
        "file_kind": lambda: verifier.file_kind(path, head, "report.txt"),
        "file_size": lambda: verifier.file_size(path, head, "report.txt"),
        "read_file": lambda: verifier.read_file(path, head, "report.txt"),
    }
    recorded: list[dict] = []
    for method, call in calls.items():
        call()
        lines = log.read_text().splitlines() if log.exists() else []
        assert len(lines) > len(recorded), (
            f"setup: {method}() did not reach the stand-in git on PATH"
        )
        recorded = [json.loads(line) for line in lines]

    ran = sorted(name for name, marker in markers.items() if marker.exists())
    assert ran == [], (
        f"adapter calls must run no configured program, but these ran: {ran}"
    )

    for record in recorded:
        options, subcommand = _split_git_argv(record["argv"])
        env = record["env"]
        assert env.get("GIT_TERMINAL_PROMPT") == "0", (
            f"`git {subcommand}` must run with GIT_TERMINAL_PROMPT=0"
        )
        assert env.get("GIT_CONFIG_NOSYSTEM") == "1", (
            f"`git {subcommand}` must run with GIT_CONFIG_NOSYSTEM=1"
        )
        ran_under_call = probe(options, record["cwd"], env)
        if subcommand == "config":
            # Listing the configuration is how hook names are found, so it cannot disable them yet.
            ran_under_call.discard("configured")
        assert ran_under_call == set(), (
            f"`git {' '.join(record['argv'])}` leaves these able to run: {sorted(ran_under_call)}"
        )

    # A git that never answers: the call must give up at the injected timeout, not wait it out.
    stalled = _adapter(
        tmp_path,
        "a git call that exceeds the injected read_timeout raises",
        read_timeout=0.5,
    )
    stall.touch()
    started = time.monotonic()
    with pytest.raises(Exception):  # noqa: B017 - the port allows any exception
        stalled.head(path, "main")
        pytest.fail("a git call exceeding read_timeout=0.5 must raise")
    assert time.monotonic() - started < 10, "the call must stop at the injected timeout"
