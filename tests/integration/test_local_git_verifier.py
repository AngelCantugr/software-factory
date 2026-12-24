"""The `local_git` verifier adapter on real temporary repositories (spec FR-005a).

Expected values come from real `git` run by these helpers, never from the adapter. Repository
configuration is written to the file directly; nothing here runs `git config`.
"""

import json
import logging
import os
import pwd
import random
import shlex
import shutil
import subprocess
import sys
import threading
import time
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from software_factory.verification_checks import evaluate
from software_factory.verifier import Change, CommandResult, VerifyLimits
from tests.fakes.verifier import FakeVerifier, PassthroughConfinement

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
    # plan-sourced: contracts/runner-hardening.md "Construction" (`LocalGitVerifier(root, runner_home=...)`).
    if "runner_home" not in kwargs:
        default_home = tmp_path / "runner-home"
        default_home.mkdir(exist_ok=True)
        kwargs["runner_home"] = default_home
    kwargs.setdefault("confinement", PassthroughConfinement())
    try:
        return cls(root=tmp_path / "verify-root", **kwargs)
    except TypeError as exc:
        pytest.fail(
            f"LocalGitVerifier(root=..., {', '.join(kwargs)}) is not accepted: {exc}"
        )


def test_constructing_without_runner_home_is_a_type_error(tmp_path):
    """FR-008: the runner home is required; there is no default, so omitting it is a TypeError."""
    from software_factory.verifiers.local_git import LocalGitVerifier

    with pytest.raises(TypeError, match="runner_home"):
        LocalGitVerifier(tmp_path / "verify-root")  # type: ignore[call-arg]
    with pytest.raises(TypeError, match="runner_home"):
        LocalGitVerifier(root=tmp_path / "verify-root")  # type: ignore[call-arg]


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
    assert callable(getattr(verifier, "changes", None)), (
        "LocalGitVerifier must define changes(), run with hooks and fsmonitor off like "
        "every other git read"
    )
    calls = {
        "changes": lambda: verifier.changes(path, base, head),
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


# Commands for run_commands. Every long wait ends on a release file or after 30 s, so a test
# never has to signal a process and nothing it starts outlives it for long.
_WAIT_FOR = """
import os, sys, time
end = time.monotonic() + 30
while not os.path.exists(sys.argv[1]) and time.monotonic() < end:
    time.sleep(0.05)
"""

# argv: release file, pid file. Starts a background child, then waits like the child does.
_PARENT_AND_CHILD = f"""
import json, os, subprocess, sys
child = subprocess.Popen([sys.executable, "-c", {_WAIT_FOR!r}, sys.argv[1]])
with open(sys.argv[2], "w") as handle:
    json.dump([os.getpid(), child.pid], handle)
{_WAIT_FOR}
"""

# argv: release file, pid file. Starts a background child and exits 0 at once.
_LEAVE_CHILD = f"""
import json, subprocess, sys
child = subprocess.Popen([sys.executable, "-c", {_WAIT_FOR!r}, sys.argv[1]])
with open(sys.argv[2], "w") as handle:
    json.dump([child.pid], handle)
"""


def _py(code: str, *args) -> list[str]:
    return [sys.executable, "-c", code, *map(str, args)]


def _runner(tmp_path: Path, behavior: str, **kwargs):
    """An adapter that has run_commands, over an existing private root."""
    (tmp_path / "verify-root").mkdir(mode=0o700, exist_ok=True)
    verifier = _adapter(tmp_path, behavior, **kwargs)
    assert callable(getattr(verifier, "run_commands", None)), (
        f"LocalGitVerifier must define run_commands(): {behavior}"
    )
    return verifier


def _run_commands(
    verifier,
    repo: Path,
    head: str,
    argvs: list[list[str]],
    *,
    token: str = "token-1",
    command_seconds: float = 20,
    seconds_left: float = 60,
    on_group=lambda pgid, started_at: None,
):
    from software_factory.verifier import VerifyLimits

    return verifier.run_commands(
        str(repo),
        head,
        "order-1",
        token,
        argvs,
        VerifyLimits(command_seconds=command_seconds),
        seconds_left,
        on_group,
    )


def _outcomes(results) -> list[tuple[str, int | None]]:
    return [(result.state, result.exit_code) for result in results]


def _private_home(tmp_path: Path, monkeypatch) -> Path:
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    return home


def _repo_with_work(tmp_path: Path) -> tuple[Path, str]:
    repo = _new_repo(tmp_path)
    (repo / "report.txt").write_text("at head\n")
    return repo, _commit(repo, "work")


def _still_alive(pids: list[int]) -> list[int]:
    """The pids that are still there after a short grace for the kernel to reap them."""
    deadline = time.monotonic() + 3
    while True:
        alive = []
        for pid in pids:
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                continue
            alive.append(pid)
        if not alive or time.monotonic() >= deadline:
            return alive
        time.sleep(0.05)


def test_checkout_is_exact_and_always_removed(tmp_path, monkeypatch):
    repo = _new_repo(tmp_path)
    (repo / "report.txt").write_text("at head\n")
    head = _commit(repo, "work")
    # The branch moves on: a checkout of the tip would not be a checkout of `head`.
    (repo / "report.txt").write_text("after head\n")
    _commit(repo, "later")

    # The user's own settings define hooks: the factory's git takes none of them (009 FR-010).
    home = _private_home(tmp_path, monkeypatch)
    runner_home = tmp_path / "runner-home"
    runner_home.mkdir()
    hooks = tmp_path / "user-hooks"
    hooks.mkdir()
    markers = {name: tmp_path / f"ran-{name}" for name in ("hooks-path", "configured")}
    (hooks / "post-checkout").write_text(
        f"#!/bin/sh\necho ran >> '{markers['hooks-path']}'\n"
    )
    (hooks / "post-checkout").chmod(0o755)
    (home / ".gitconfig").write_text(
        f"[core]\n\thooksPath = {hooks}\n"
        f'[hook "sentinel"]\n\tevent = post-checkout\n'
        f"\tcommand = \"echo ran >> '{markers['configured']}'; true\"\n"
    )
    control = tmp_path / "control-clone"
    env = {"PATH": os.environ["PATH"], "HOME": str(home), "GIT_CONFIG_NOSYSTEM": "1"}
    for argv, cwd in (
        (["clone", "-q", "--shared", "--no-checkout", str(repo), str(control)], repo),
        (["checkout", "-q", "--detach", head], control),
    ):
        subprocess.run(["git", *argv], cwd=cwd, env=env, check=True)
    assert all(marker.exists() for marker in markers.values()), (
        "setup: an unprotected clone and checkout must run both hooks"
    )
    for marker in markers.values():
        marker.unlink()

    verifier = _runner(
        tmp_path,
        "it runs every argv in a repository of its own, detached at head, and removes it on "
        "success, timeout and exception",
        runner_home=runner_home,
    )
    order_dir = tmp_path / "verify-root" / "order-1"
    seen = tmp_path / "seen.jsonl"
    observe = """
import json, os, sys
alternates = ".git/objects/info/alternates"
with open(sys.argv[1], "a") as handle:
    handle.write(json.dumps({
        "cwd": os.path.realpath(os.getcwd()),
        "HOME": os.environ.get("HOME"),
        "HEAD": open(".git/HEAD").read().strip(),
        "TMPDIR": os.environ.get("TMPDIR"),
        "report": open("report.txt").read(),
        "alternates": open(alternates).read().split() if os.path.exists(alternates) else [],
    }) + "\\n")
"""

    results = _run_commands(verifier, repo, head, [_py(observe, seen)] * 2)

    assert _outcomes(results) == [("ran", 0), ("ran", 0)], "one result per argv"
    records = [json.loads(line) for line in seen.read_text().splitlines()]
    assert len(records) == 2, "every argv must run"
    verify_root = os.path.realpath(tmp_path / "verify-root")
    for record in records:
        assert os.path.commonpath([record["cwd"], verify_root]) != verify_root, (
            "a command's checkout must be outside the verification root"
        )
        assert record["HOME"] != str(runner_home), (
            "a command's HOME must be its own, not the runner home (009 FR-011)"
        )
        assert record["HEAD"] == head, "the checkout must be detached at exactly head"
        assert record["report"] == "at head\n", "the working tree must be head's"
        assert record["alternates"] == [], "the checkout must borrow no objects from the source"
    for name in ("cwd", "HOME", "TMPDIR"):
        first, second = (record[name] for record in records)
        assert first != second, f"each command must get its own {name}"
        assert not os.path.exists(first) and not os.path.exists(second), (
            f"each command's {name} must be removed"
        )
    ran = sorted(name for name, marker in markers.items() if marker.exists())
    assert ran == [], f"clone and checkout must run no hook, but these ran: {ran}"
    assert not order_dir.exists(), "an empty <order_id> parent must be removed"

    # A directory that is not this run's keeps the parent from being empty.
    other = order_dir / "other-token"
    other.mkdir(parents=True)
    _run_commands(verifier, repo, head, [_py("pass")])
    assert [path.name for path in order_dir.iterdir()] == ["other-token"], (
        "the run's own files must be removed"
    )
    assert other.is_dir(), "only an empty <order_id> parent may be removed"
    other.rmdir()
    order_dir.rmdir()

    release = tmp_path / "release"
    used = tmp_path / "used-checkout"
    record_cwd = "import os, sys\nopen(sys.argv[2], 'w').write(os.getcwd())\n"
    try:
        timed = _run_commands(
            verifier, repo, head, [_py(record_cwd + _WAIT_FOR, release, used)], command_seconds=2
        )
    finally:
        release.touch()
    assert [result.state for result in timed] == ["timed_out"], (
        "a command past command_seconds must be reported timed_out"
    )
    assert not os.path.exists(used.read_text()), "the checkout must be removed after a timeout"
    assert not order_dir.exists(), "the empty parent must be removed after a timeout"

    failing = _py("pass", "fail-to-start")
    existed = []
    was_directory = []
    real_popen = subprocess.Popen

    class FailingPopen(real_popen):
        def __init__(self, args, *rest, **kwargs):
            if args == failing:
                existed.append(Path(kwargs["cwd"]))
                # Recorded, not asserted: `pytest.raises` below would swallow the failure.
                was_directory.append(existed[-1].is_dir())
                raise RuntimeError("injected failure")
            super().__init__(args, *rest, **kwargs)

    monkeypatch.setattr(subprocess, "Popen", FailingPopen)
    with pytest.raises(Exception):  # noqa: B017 - the port allows any exception
        _run_commands(verifier, repo, head, [failing])
    assert was_directory == [True], "setup: the failure must happen while the checkout exists"
    assert not existed[0].exists(), "the checkout must be removed after an exception"
    assert not order_dir.exists(), "the empty parent must be removed after an exception"


def test_setup_failure_raises_and_cleanup_failure_is_swallowed(tmp_path, monkeypatch):
    _private_home(tmp_path, monkeypatch)
    repo, head = _repo_with_work(tmp_path)
    verifier = _runner(
        tmp_path,
        "it raises when the checkout cannot be made and returns its results when only "
        "the removal fails",
    )
    root = tmp_path / "verify-root"
    ran = tmp_path / "command-ran"
    command = _py("import sys; open(sys.argv[1], 'w').close()", ran)
    assert _outcomes(_run_commands(verifier, repo, head, [command])) == [("ran", 0)], (
        "setup: the same call succeeds when the checkout can be made"
    )
    ran.unlink()

    def assert_setup_fails(source: Path, commit: str, why: str) -> None:
        with pytest.raises(Exception):  # noqa: B017 - the port allows any exception
            _run_commands(verifier, source, commit, [command])
            pytest.fail(f"run_commands() must raise: {why}")
        assert list(root.iterdir()) == [], f"no directory may be left: {why}"
        assert not ran.exists(), f"no command may run: {why}"

    assert_setup_fails(tmp_path / "no-such-repo", head, "the repository is missing")
    # The clone works here and the checkout does not, so there is something to clear away.
    assert_setup_fails(repo, "0" * 40, "head is not a commit of the repository")
    root.chmod(0o500)
    try:
        assert_setup_fails(repo, head, "the root is not writable")
    finally:
        root.chmod(0o700)

    # The command takes write permission off its parent, so its directory cannot be removed.
    seen = tmp_path / "command-directory"
    lock_parent = (
        "import os, sys; open(sys.argv[1], 'w').write(os.path.dirname(os.getcwd())); "
        "os.chmod('..', 0o500); raise SystemExit(3)"
    )
    command_directory = None
    try:
        results = _run_commands(verifier, repo, head, [_py(lock_parent, seen)])
        command_directory = Path(seen.read_text())
        left = command_directory.is_dir()
    finally:
        if command_directory is None and seen.exists():
            command_directory = Path(seen.read_text())
        if command_directory is not None and command_directory.is_dir():
            command_directory.chmod(0o700)
            shutil.rmtree(command_directory)
    assert left, "setup: the removal must really have failed"
    assert _outcomes(results) == [("ran", 3)], (
        "a removal failure must be swallowed and the results returned"
    )


def test_environment_output_and_exit_codes(tmp_path, monkeypatch, capfd, caplog):
    caplog.set_level(logging.DEBUG)
    repo, head = _repo_with_work(tmp_path)
    home = _private_home(tmp_path, monkeypatch)
    runner_home = tmp_path / "runner-home"
    runner_home.mkdir()
    path_value = os.pathsep.join(
        ["", ".", "relative/bin", str(tmp_path / "abs-bin"), os.environ["PATH"]]
    )
    monkeypatch.setenv("PATH", path_value)
    monkeypatch.setenv("USER", "verify-user")
    monkeypatch.setenv("SF_SECRET", "must-not-be-inherited")
    perl = shutil.which("perl")
    assert perl, "setup: perl reports its environment without adding to it"

    verifier = _runner(
        tmp_path,
        "a command sees only PATH, USER, HOME and TMPDIR and no stdin, its output is "
        "discarded, and only state, exit code and duration come back",
        runner_home=runner_home,
    )
    root = tmp_path / "verify-root"

    # Not in any argv, so it can only turn up somewhere if the output was kept.
    marker = f"SF-MARKER-{uuid.uuid4().hex}"
    marker_file = tmp_path / "marker"
    marker_file.write_text(marker)
    env_out = tmp_path / "env.out"
    stdin_out = tmp_path / "stdin.out"
    found_out = tmp_path / "found.out"
    shout = """
import sys
text = open(sys.argv[1]).read()
print(text, flush=True)
print(text, file=sys.stderr, flush=True)
"""
    scan = """
import json, os, sys
needle = open(sys.argv[1], "rb").read()
found = []
for folder, _, names in os.walk(sys.argv[2]):
    for name in names:
        path = os.path.join(folder, name)
        if os.path.isfile(path) and needle in open(path, "rb").read():
            found.append(path)
with open(sys.argv[3], "w") as handle:
    json.dump(found, handle)
"""
    argvs = [
        [
            perl,
            "-e",
            'open F, ">", $ARGV[0] or die; print F "$_=$ENV{$_}\\0" for keys %ENV',
            str(env_out),
        ],
        _py(
            "import sys; open(sys.argv[1], 'wb').write(sys.stdin.buffer.read())",
            stdin_out,
        ),
        _py(shout, marker_file),
        _py(scan, marker_file, root, found_out),
        _py("raise SystemExit(3)"),
        _py("import os, signal; os.kill(os.getpid(), signal.SIGTERM)"),
        ["sf-no-such-program"],
        _py("import time; time.sleep(0.3)"),
    ]

    # pytest points fd 0 at /dev/null; give the caller a stdin with data so inheriting it shows.
    read_end, write_end = os.pipe()
    os.write(write_end, b"caller input\n")
    os.close(write_end)
    saved_stdin = os.dup(0)
    os.dup2(read_end, 0)
    try:
        results = _run_commands(verifier, repo, head, argvs)
    finally:
        os.dup2(saved_stdin, 0)
        os.close(saved_stdin)
        os.close(read_end)

    assert _outcomes(results) == [
        ("ran", 0),
        ("ran", 0),
        ("ran", 0),
        ("ran", 0),
        ("ran", 3),
        ("ran", -15),
        ("not_started", None),
        ("ran", 0),
    ], "exit codes, a signal as negative and a missing program as not_started, in order"
    assert 250 <= results[-1].duration_ms < 20_000, (
        "duration_ms must be the command's run time in milliseconds"
    )
    pairs = env_out.read_bytes().decode().split("\0")[:-1]
    seen_env = dict(pair.split("=", 1) for pair in pairs)
    assert sorted(seen_env) == ["HOME", "PATH", "TMPDIR", "USER"], (
        "a command must see exactly PATH, USER, HOME and TMPDIR (009 FR-011)"
    )
    assert seen_env["PATH"] == os.pathsep.join(
        entry for entry in path_value.split(os.pathsep) if os.path.isabs(entry)
    ), "a command's PATH must hold the absolute entries only"
    assert seen_env["USER"] == pwd.getpwuid(os.getuid()).pw_name, (
        "USER must be the account's name, not what the factory's environment says"
    )
    assert str(home) != str(runner_home), "setup: the two homes must differ"
    assert seen_env["HOME"] not in (str(home), str(runner_home)), (
        "a command's HOME must be its own, not the operator's or the runner's (009 FR-011)"
    )
    assert seen_env["HOME"] != seen_env["TMPDIR"], "HOME and TMPDIR must be separate directories"
    assert stdin_out.read_bytes() == b"", "a command must get no stdin"

    assert json.loads(found_out.read_text()) == [], (
        "command output must not be written under the verification root"
    )
    left = [
        p for p in root.rglob("*") if p.is_file() and marker.encode() in p.read_bytes()
    ]
    assert left == [], "command output must not be left under the verification root"
    assert marker not in repr(results), "command output must not be returned"
    assert marker not in caplog.text, "command output must not be logged"
    out, err = capfd.readouterr()
    assert marker not in out and marker not in err, (
        "command output must not reach the factory's stdout or stderr"
    )


def test_time_bounds_and_group_kill(tmp_path, monkeypatch):
    _private_home(tmp_path, monkeypatch)
    repo, head = _repo_with_work(tmp_path)
    behavior = (
        "it stops a command's whole process group at command_seconds, at the end of "
        "seconds_left on the injected clock, and after a normal exit"
    )
    verifier = _runner(tmp_path, behavior)
    release = tmp_path / "release"
    try:
        # The per-command limit.
        pid_file = tmp_path / "hung.json"
        started = time.monotonic()
        results = _run_commands(
            verifier,
            repo,
            head,
            [_py(_PARENT_AND_CHILD, release, pid_file), _py("pass")],
            command_seconds=1.5,
        )
        elapsed = time.monotonic() - started
        assert _outcomes(results) == [("timed_out", None), ("ran", 0)], (
            "a hung command is timed_out at command_seconds and the next still runs"
        )
        assert 1400 <= results[0].duration_ms < 15_000, (
            "the command must be stopped at the injected per-command limit"
        )
        assert elapsed < 20, "run_commands must not wait for the hung command"
        assert _still_alive(json.loads(pid_file.read_text())) == [], (
            "a timed-out command and its child must both be killed"
        )

        # A normal exit that leaves a child: it must be gone before the next command.
        pid_file = tmp_path / "left.json"
        check = tmp_path / "child-alive"
        probe = """
import json, os, sys, time
pid = json.load(open(sys.argv[1]))[0]
end = time.monotonic() + 3
alive = True
while alive and time.monotonic() < end:
    try:
        os.kill(pid, 0)
        time.sleep(0.05)
    except ProcessLookupError:
        alive = False
open(sys.argv[2], "w").write(str(alive))
"""
        results = _run_commands(
            verifier,
            repo,
            head,
            [_py(_LEAVE_CHILD, release, pid_file), _py(probe, pid_file, check)],
        )
        assert _outcomes(results) == [("ran", 0), ("ran", 0)], "both commands exit 0"
        assert check.read_text() == "False", (
            "a child left by a command that exited 0 must be killed after that command"
        )

        # The total bound: the wall clock jumps an hour while the first command runs.
        pid_file = tmp_path / "total.json"

        def clock() -> datetime:
            jump = timedelta(hours=1) if pid_file.exists() else timedelta()
            return datetime.now(UTC) + jump

        jumping = _runner(tmp_path, behavior, clock=clock)
        never = tmp_path / "started-without-time"
        touch = _py("import sys; open(sys.argv[1], 'a').close()", never)
        started = time.monotonic()
        results = _run_commands(
            jumping,
            repo,
            head,
            [_py(_PARENT_AND_CHILD, release, pid_file), touch, touch],
            command_seconds=600,
            seconds_left=600,
        )
        elapsed = time.monotonic() - started
        assert elapsed < 20, (
            "a clock jump past seconds_left must stop the running command"
        )
        assert _outcomes(results) == [("timed_out", None)] * 3, (
            "the running command and those left are timed_out"
        )
        assert [result.duration_ms for result in results[1:]] == [0, 0], (
            "a command not started because time ran out has duration 0"
        )
        assert not never.exists(), "no command may start once time has run out"
        assert _still_alive(json.loads(pid_file.read_text())) == [], (
            "the command stopped by the total bound and its child must both be killed"
        )
    finally:
        release.touch()


def _start_identity(pid: int) -> int | str | None:
    """The start time as the port defines it: /proc ticks, else `ps` text in C locale and UTC."""
    stat = Path(f"/proc/{pid}/stat")
    if Path("/proc/self/stat").exists():
        return int(stat.read_text().rsplit(")", 1)[1].split()[19])
    listed = subprocess.run(
        ["ps", "-o", "lstart=", "-p", str(pid)],
        env={"PATH": os.environ["PATH"], "LC_ALL": "C", "TZ": "UTC"},
        capture_output=True,
        text=True,
        timeout=10,
    )
    return listed.stdout.strip() or None


def test_group_callback_and_source_repo_untouched(tmp_path, monkeypatch):
    _private_home(tmp_path, monkeypatch)
    repo, _ = _repo_with_work(tmp_path)
    _git(repo, "checkout", "-q", "-b", "factory/order-1")
    head = _commit(repo, "order work")
    _git(repo, "checkout", "-q", "main")

    verifier = _runner(
        tmp_path,
        "it calls on_group(pgid, started_at) for the running command before waiting on it, "
        "and nothing a command does in the checkout reaches the source repository",
    )

    # Each command ends only once on_group has been called for it.
    gates = [tmp_path / "go-0", tmp_path / "go-1"]
    groups = [tmp_path / "pgrp-0", tmp_path / "pgrp-1"]
    gated = (
        "import os, sys\nopen(sys.argv[2], 'w').write(str(os.getpgrp()))\n" + _WAIT_FOR
    )
    calls: list[tuple] = []

    def on_group(pgid, started_at):
        calls.append((pgid, started_at, _start_identity(pgid)))
        if len(calls) <= len(gates):
            gates[len(calls) - 1].touch()

    try:
        results = _run_commands(
            verifier,
            repo,
            head,
            [_py(gated, gate, group) for gate, group in zip(gates, groups)],
            command_seconds=5,
            on_group=on_group,
        )
    finally:
        for gate in gates:
            gate.touch()

    assert len(calls) == 2, "on_group must be called once for each command started"
    assert _outcomes(results) == [("ran", 0), ("ran", 0)], (
        "on_group must be called before the wait: each command only ends after its call"
    )
    assert [pgid for pgid, _, _ in calls] == [int(g.read_text()) for g in groups], (
        "on_group must get the process group of the command that is running"
    )
    assert os.getpgrp() not in [pgid for pgid, _, _ in calls], (
        "a command must have its own process group"
    )
    for _, started_at, actual in calls:
        assert actual is not None and started_at == actual, (
            "started_at must be the start time of the group's leader"
        )

    def source_state() -> tuple:
        return (
            _git(repo, "for-each-ref", "--format=%(refname) %(objectname)"),
            _git(repo, "symbolic-ref", "HEAD"),
            (repo / ".git" / "config").read_bytes(),
            _git(repo, "rev-list", "--count", "factory/order-1"),
        )

    before = source_state()
    # The config file is appended to where git says it is: shared with the source, it would show.
    meddle = """
import subprocess

def git(*argv):
    return subprocess.run(["git", *argv], check=True, capture_output=True, text=True).stdout

git("branch", "x")
git("tag", "y")
with open(git("rev-parse", "--git-path", "config").strip(), "a") as handle:
    handle.write("[sf]\\n\\tprobe = changed\\n")
git("-c", "user.name=t", "-c", "user.email=t@example.invalid",
    "commit", "-q", "--allow-empty", "-m", "from a command")
git("update-ref", "refs/heads/factory/order-1", "HEAD")
"""
    for token in ("token-1", "token-2"):
        results = _run_commands(verifier, repo, head, [_py(meddle)], token=token)
        assert _outcomes(results) == [("ran", 0)], (
            "setup: every git command inside the checkout must succeed"
        )

    refs, branch, config, count = source_state()
    assert refs == before[0], "the source's branches and tags must be unchanged"
    assert branch == before[1], "the source's checked-out branch must be unchanged"
    assert config == before[2], "the source's configuration must be unchanged"
    assert count == before[3], "two runs must add no commit to the order's branch"


# argv: child release file, parent release file, pid file. The parent of a one-child process group.
_LEADER_AND_MEMBER = f"""
import json, os, subprocess, sys
child = subprocess.Popen([sys.executable, "-c", {_WAIT_FOR!r}, sys.argv[1]])
with open(sys.argv[3] + ".tmp", "w") as handle:
    json.dump(child.pid, handle)
os.replace(sys.argv[3] + ".tmp", sys.argv[3])
sys.argv[1] = sys.argv[2]
{_WAIT_FOR}
"""


def _wait_until(path: Path) -> None:
    deadline = time.monotonic() + 10
    while not path.exists():
        assert time.monotonic() < deadline, f"setup: {path.name} never appeared"
        time.sleep(0.02)


def _exits_within(process: subprocess.Popen, seconds: float) -> bool:
    try:
        process.wait(timeout=seconds)
    except subprocess.TimeoutExpired:
        return False
    return True


def _running(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def test_holder_liveness_and_stop_group(tmp_path, monkeypatch):
    from software_factory import process_identity

    behavior = (
        "holder_alive() is false only for a process that is provably gone, and "
        "stop_group() kills a group only when its leader's start time is readable and matches"
    )
    verifier = _adapter(tmp_path, behavior)
    for name in ("holder_alive", "stop_group"):
        assert callable(getattr(verifier, name, None)), (
            f"LocalGitVerifier must define {name}(): {behavior}"
        )

    release_all = tmp_path / "release-all"
    started: list[subprocess.Popen] = []
    members: list[int] = []

    def spawn(*argv, **kwargs) -> subprocess.Popen:
        process = subprocess.Popen(_py(*argv), **kwargs)
        started.append(process)
        return process

    def group(name: str) -> tuple[subprocess.Popen, int, Path]:
        """A leader in its own group, its one member, and the file that ends the leader."""
        end_leader = tmp_path / f"{name}-end-leader"
        pid_file = tmp_path / f"{name}-member"
        leader = spawn(
            _LEADER_AND_MEMBER,
            release_all,
            end_leader,
            pid_file,
            start_new_session=True,
        )
        _wait_until(pid_file)
        members.append(json.loads(pid_file.read_text()))
        return leader, members[-1], end_leader

    def other(identity: int | str) -> int | str:
        return identity + 1 if isinstance(identity, int) else "Thu Jan  1 00:00:00 1970"

    try:
        # holder_alive
        end_holder = tmp_path / "end-holder"
        holder = spawn(_WAIT_FOR, end_holder)
        recorded = _start_identity(holder.pid)
        assert recorded is not None, "setup: the holder's start time must be readable"
        assert verifier.holder_alive(holder.pid, recorded) is True, (
            "a live pid with its own start time is a live holder"
        )
        assert verifier.holder_alive(holder.pid, other(recorded)) is False, (
            "a live pid with another start time is a reused pid, so the holder is gone"
        )
        assert verifier.holder_alive(holder.pid, None) is True, (
            "a holder recorded without a start time cannot be proven gone while its pid lives"
        )
        with monkeypatch.context() as patched:
            patched.setattr(process_identity, "start_time", lambda pid: None)
            assert verifier.holder_alive(holder.pid, recorded) is True, (
                "a live pid whose start time cannot be read must count as alive"
            )
        end_holder.touch()
        holder.wait(timeout=10)
        assert verifier.holder_alive(holder.pid, recorded) is False, (
            "a pid with no process is a dead holder"
        )
        assert verifier.holder_alive(holder.pid, None) is False, (
            "a pid with no process is a dead holder even with no recorded start time"
        )

        # stop_group: nothing is signalled without a readable, matching start time.
        sibling = spawn(_WAIT_FOR, release_all)
        assert os.getpgid(sibling.pid) == os.getpgrp(), (
            "setup: the sibling must be in the caller's own group"
        )
        leader, member, _ = group("target")
        identity = _start_identity(leader.pid)
        assert identity is not None, "setup: the leader's start time must be readable"

        def assert_untouched(started_at, why: str) -> None:
            result = verifier.stop_group(leader.pid, started_at)
            assert not _exits_within(leader, 0.3), f"the leader was signalled: {why}"
            assert _running(member), f"the group's member was signalled: {why}"
            assert result is False or started_at is not None, (
                f"a group that was not stopped is not gone: {why}"
            )

        assert_untouched(other(identity), "the start time does not match")
        assert_untouched(None, "no start time was recorded")
        with monkeypatch.context() as patched:
            patched.setattr(process_identity, "start_time", lambda pid: None)
            assert verifier.stop_group(leader.pid, identity) is False, (
                "a live group whose start time cannot be read is not gone"
            )
            assert_untouched(identity, "the current start time cannot be read")
            assert_untouched(None, "neither start time is known")

        # A leader that has exited has no readable start time, but its group still has a member.
        orphaned, survivor, end_leader = group("orphaned")
        orphaned_identity = _start_identity(orphaned.pid)
        end_leader.touch()
        orphaned.wait(timeout=10)
        assert verifier.stop_group(orphaned.pid, orphaned_identity) is False, (
            "a group with a live member and no readable start time is not gone"
        )
        time.sleep(0.3)
        assert _running(survivor), (
            "a group whose start time is unreadable must never be signalled"
        )

        # The match. The holder would reap its command, so reap while stop_group runs.
        reaper = threading.Thread(target=leader.wait, daemon=True)
        reaper.start()
        assert verifier.stop_group(leader.pid, identity) is True, (
            "stop_group() must report a group it killed as gone"
        )
        reaper.join(timeout=10)
        assert leader.returncode is not None and leader.returncode < 0, (
            "the group's leader must be killed when its start time matches"
        )
        assert _still_alive([member]) == [], "the whole group must be killed"
        assert not _exits_within(sibling, 0.3), (
            "a sibling in the caller's own group must be left alive"
        )
        assert verifier.stop_group(leader.pid, identity) is True, (
            "a group that no longer exists is gone"
        )
    finally:
        release_all.touch()
        for end_file in ("end-holder", "target-end-leader", "orphaned-end-leader"):
            (tmp_path / end_file).touch()
        for process in started:
            process.wait(timeout=40)
        assert _still_alive(members) == [], (
            "teardown: no process of this test may remain"
        )


def _tree(root: Path) -> dict[str, str]:
    return {
        str(path.relative_to(root)): path.read_text() if path.is_file() else "<dir>"
        for path in sorted(root.rglob("*"))
    }


def test_clean_and_root_safety(tmp_path, monkeypatch):
    _private_home(tmp_path, monkeypatch)
    repo, head = _repo_with_work(tmp_path)
    behavior = (
        "clean(order_id) removes the order's leftovers and those of orders with no live "
        "claim without following links, and refuses an unsafe root"
    )
    verifier = _runner(tmp_path, behavior)
    assert callable(getattr(verifier, "clean", None)), (
        f"LocalGitVerifier must define clean(): {behavior}"
    )
    root = tmp_path / "verify-root"

    # Everything a link points at is inside tmp_path and must survive.
    outside = tmp_path / "outside"
    (outside / "dir" / "nested").mkdir(parents=True)
    (outside / "dir" / "nested" / "keep.txt").write_text("keep nested\n")
    (outside / "dir" / "keep.txt").write_text("keep\n")
    (outside / "file.txt").write_text("keep file\n")
    outside_before = _tree(outside)

    leftovers = [
        root / "order-1" / "token-old",
        root / "order-1" / "token-older",
        root / "order-gone" / "token-old",
    ]
    for leftover in leftovers:
        (leftover / "sub").mkdir(parents=True)
        (leftover / "sub" / "left.txt").write_text("left\n")
        (leftover / "to-dir").symlink_to(outside / "dir")
        (leftover / "sub" / "deep-to-dir").symlink_to(outside / "dir")
        (leftover / "to-file").symlink_to(outside / "file.txt")
    # A leftover that is itself a link.
    (root / "order-1" / "token-link").symlink_to(outside / "dir")

    # An order whose verification is running right now, so its claim is live.
    running = tmp_path / "live-running"
    release = tmp_path / "release"
    # Renamed into place, so that the file is never seen before its content.
    command = _py(
        "import os, sys; open(sys.argv[2] + '.part', 'w').write(os.getcwd()); "
        "os.rename(sys.argv[2] + '.part', sys.argv[2])\n" + _WAIT_FOR,
        release,
        running,
    )
    live_results: list = []

    def run_live() -> None:
        from software_factory.verifier import VerifyLimits

        live_results.extend(
            verifier.run_commands(
                str(repo),
                head,
                "order-live",
                "token-live",
                [command],
                VerifyLimits(command_seconds=20),
                60,
                lambda pgid, started_at: None,
            )
        )

    live = threading.Thread(target=run_live, daemon=True)
    live.start()
    try:
        _wait_until(running)
        # Another adapter on the same root, as another factory process would be.
        _adapter(tmp_path, behavior).clean("order-1")

        assert _tree(outside) == outside_before, (
            "removal must not follow a symlink planted in a leftover directory"
        )
        assert not os.path.lexists(root / "order-1"), (
            "the order's leftover directories and their empty parent must be removed"
        )
        assert not os.path.lexists(root / "order-gone"), (
            "leftovers of an order with no live claim and their empty parent must be removed"
        )
        assert (root / "order-live" / "token-live").is_dir(), (
            "the directory of an order with a live claim must be left in place"
        )
        assert (Path(running.read_text()) / "report.txt").is_file(), (
            "the checkout of an order with a live claim must be left in place"
        )
        assert root.is_dir(), "the verification root itself must remain"
    finally:
        release.touch()
        live.join(timeout=40)
    assert _outcomes(live_results) == [("ran", 0)], "the live run must not be disturbed"

    def assert_refused(target: Path, why: str) -> None:
        """clean() and run_commands() both raise, and `target` is left exactly as it was."""
        before = _tree(target)
        ran = tmp_path / "ran-under-refused-root"
        touch = _py("import sys; open(sys.argv[1], 'w').close()", ran)
        for name, call in (
            ("clean()", lambda adapter: adapter.clean("order-1")),
            ("run_commands()", lambda a: _run_commands(a, repo, head, [touch])),
        ):
            try:
                call(_adapter(tmp_path, behavior))
            except Exception as exc:  # the port allows any exception
                assert str(tmp_path) not in str(exc), (
                    f"the refusal must not raise a path ({name}, {why})"
                )
            else:
                pytest.fail(f"{name} must refuse a root that {why}")
            assert _tree(target) == before, f"{name} changed a root that {why}"
        assert not ran.exists(), f"no command may run under a root that {why}"

    def plant(base: Path) -> None:
        (base / "order-1" / "token-old").mkdir(parents=True)
        (base / "order-1" / "token-old" / "left.txt").write_text("left\n")

    plant(root)
    root.chmod(0o755)
    try:
        assert_refused(root, "is not mode 0700")
    finally:
        root.chmod(0o700)

    # Without privileges a directory cannot be given away, so the caller's uid changes instead.
    other_uid = os.getuid() + 1
    with monkeypatch.context() as patched:
        patched.setattr(os, "getuid", lambda: other_uid)
        patched.setattr(os, "geteuid", lambda: other_uid)
        assert_refused(root, "is not owned by the caller")

    real_root = tmp_path / "real-root"
    root.rename(real_root)
    root.symlink_to(real_root)
    assert_refused(real_root, "is a symlink")


_SWEEP_SEED = 6083
_SWEEP_SIZE = 21

_HISTORIES = ("linear", "diverged", "no_commit_past_base")
_REPORT_STATES = ("full", "empty", "symlink", "absent")
_TASK_STATES = (
    "checked",
    "unchecked",
    "checked_and_unchecked",
    "id_absent",
    "file_absent",
    "file_symlink",
    "file_over_read_limit",
)
# argv text -> the result the command must have in a checkout that holds only `work.txt`.
_COMMANDS = {
    "test -f work.txt": CommandResult("ran", 0, 0),
    "test -f never-there.txt": CommandResult("ran", 1, 0),
    "no-such-binary-sf-sweep": CommandResult("not_started", None, 0),
}


def _task_text(state: str) -> str | None:
    """The text of the task file for a state; None if the commit has no such file."""
    return {
        "checked": "- [x] T1 one\n",
        "unchecked": "- [ ] T1 one\n",
        "checked_and_unchecked": "- [x] T1 one\n- [ ] T1 again\n",
        "id_absent": "- [x] T10 another id\n",
        "file_absent": None,
        "file_symlink": "- [x] T1 one\n",
        "file_over_read_limit": "- [x] T1 one\n" + "a" * MIB,
    }[state]


def _generate_case(rng, case_dir: Path, fake, history, report, task_state, clean):
    """Build one repository and load `fake` with the facts it was built to have.

    A `clean` case asks only for things that hold, so that some case is `delivered`.
    """
    case_dir.mkdir()
    repo = _new_repo(case_dir)
    path = str(repo)
    task_path = rng.choice(("tasks.md", "docs/plan.md"))
    (repo / "docs").mkdir()
    task_text = _task_text(task_state)
    if task_state == "file_symlink":
        (repo / "real-tasks.md").write_text(task_text)
        (repo / task_path).symlink_to(repo / "real-tasks.md")
    elif task_text is not None:
        (repo / task_path).write_text(task_text)
    report_text = {"full": "all done\n", "empty": ""}.get(report)
    if report_text is not None:
        (repo / "report.md").write_text(report_text)
    elif report == "symlink":
        (repo / "real-report.md").write_text("all done\n")
        (repo / "report.md").symlink_to("real-report.md")
    root = _commit(repo, "root")

    base = root
    if history == "diverged":
        _git(repo, "checkout", "-q", "-b", "elsewhere")
        base = _commit(repo, "not on the work branch")
        _git(repo, "checkout", "-q", "main")
    _git(repo, "checkout", "-q", "-b", "factory/work")
    work_commits = 0 if history == "no_commit_past_base" else rng.randint(1, 3)
    head = root
    for number in range(work_commits):
        (repo / "work.txt").write_text(f"step {number}\n")
        head = _commit(repo, f"work {number}")
    _git(repo, "checkout", "-q", "main")

    fake.answer("head", (path, "factory/work"), head)
    fake.answer("is_ancestor", (path, base, head), history != "diverged")
    fake.answer("count_commits", (path, base, head), work_commits)

    key = (path, head, "report.md")
    kind = {"full": "file", "empty": "file", "symlink": "unsafe", "absent": "absent"}
    fake.answer("file_kind", key, kind[report])
    if report_text is not None:
        fake.answer("file_size", key, len(report_text))

    key = (path, head, task_path)
    if task_state == "file_absent":
        fake.answer("file_kind", key, "absent")
    elif task_state == "file_symlink":
        fake.answer("file_kind", key, "unsafe")
    else:
        fake.answer("file_kind", key, "file")
        if task_state == "file_over_read_limit":
            fake.answer("read_file", key, ValueError("over the read limit"))
        else:
            fake.answer("read_file", key, task_text)

    commands = rng.sample(list(_COMMANDS), k=rng.randint(1, len(_COMMANDS)))
    if clean:
        commands = ["test -f work.txt"]
    results = [_COMMANDS[command] for command in commands]
    if not work_commits:  # a checkout of the root commit has no work.txt
        results = [
            CommandResult("ran", 1, 0) if command == "test -f work.txt" else result
            for command, result in zip(commands, results, strict=True)
        ]
    order_id = case_dir.name
    fake.answer("run_commands", (order_id,), results)

    predicate = {
        "branch": "factory/work",
        "min_commits_past_base": 1 if clean else rng.choice((0, 1, 1, 2)),
        "verify": [{"cmd": command, "expect": "0"} for command in commands],
        "tasks": ["T1" if task_path == "tasks.md" else f"{task_path}:T1"],
        "report_path": "report.md",
        "pr": "optional" if clean else rng.choice(("optional", "required")),
    }
    return path, base, head, order_id, predicate


def _without_duration(result: dict) -> dict:
    """The verdict with each wall-clock duration reduced to whether there is one."""
    checks = [
        {**row, "duration_ms": row["duration_ms"] is not None}
        for row in result["checks"]
    ]
    return {**result, "checks": checks}


def test_real_and_fake_agree_on_generated_repositories(tmp_path):
    rng = random.Random(_SWEEP_SEED)
    fake = FakeVerifier(tmp_path / "calls.jsonl")
    real = _adapter(
        tmp_path, "it must answer every port question as the repository's commits say"
    )
    # Each state of each dimension occurs; the seed decides how they combine.
    columns = []
    for states in (_HISTORIES, _REPORT_STATES, _TASK_STATES):
        column = [states[i % len(states)] for i in range(_SWEEP_SIZE)]
        rng.shuffle(column)
        columns.append(column)
    cases = [(*states, False) for states in zip(*columns, strict=True)]
    cases += [("linear", "full", "checked", True)] * 2

    reached = set()
    for case, states in enumerate(cases):
        path, base, head, order_id, predicate = _generate_case(
            rng, tmp_path / f"case-{case}", fake, *states
        )
        budget = SimpleNamespace(
            order_id=order_id,
            token="sweep",
            limits=VerifyLimits(command_seconds=30),
            seconds_left=120,
            on_group=lambda pgid, started_at: None,
        )
        context = (
            f"case {case} (seed {_SWEEP_SEED}), history/report/tasks/clean {states}, "
            f"predicate {predicate!r}"
        )
        got = evaluate(predicate, "factory/work", path, base, real, budget)
        expected = evaluate(predicate, "factory/work", path, base, fake, budget)

        assert got["head_sha"] == head, f"head_sha is not the branch tip: {context}"
        assert _without_duration(got) == _without_duration(expected), (
            f"local_git and the fake loaded with the same facts disagree: {context}"
        )
        # 008 FR-001 adds the `scope` row; no generated change offends, so there is one.
        assert len(got["checks"]) == 6 + len(predicate["verify"]), (
            f"one row per part of the predicate (SC-002) and one scope row: {context}"
        )
        assert got["outcome"] == "partial" or all(
            row["outcome"] not in ("fail", "not_evaluated") for row in got["checks"]
        ), f"delivered with a failed or unevaluated check (SC-001): {context}"
        reached.update((row["kind"], row["reason"]) for row in got["checks"])
        reached.add(("outcome", got["outcome"]))

    # Agreement is worth nothing if the generated repositories never get this far.
    wanted = {
        ("outcome", "delivered"),
        ("outcome", "partial"),
        ("commits", "base_not_ancestor"),
        ("commits", "too_few_commits"),
        ("verify", None),
        ("verify", "wrong_exit_code"),
        ("verify", "not_started"),
        ("task", None),
        ("task", "task_unchecked"),
        ("task", "task_absent"),
        ("task", "task_file_absent"),
        ("task", "unsafe_path"),
        ("task", "check_error"),
        ("report", None),
        ("report", "report_empty"),
        ("report", "report_missing"),
        ("report", "unsafe_path"),
    }
    assert wanted <= reached, (
        f"the sweep never reached {sorted(wanted - reached, key=str)}"
    )


def test_checkout_has_no_push_remote(tmp_path, monkeypatch):
    _private_home(tmp_path, monkeypatch)
    repo, base = _repo_with_work(tmp_path)
    # A branch the source does not have checked out, so git would accept a push to it.
    _git(repo, "checkout", "-q", "-b", "factory/order-1")
    head = _commit(repo, "order work")
    _git(repo, "checkout", "-q", "main")
    _git(repo, "tag", "v1", base)

    def source_refs() -> str:
        return _git(
            repo,
            "for-each-ref",
            "--format=%(refname) %(objectname)",
            "refs/heads",
            "refs/tags",
        )

    before = source_refs()
    verifier = _runner(
        tmp_path,
        "a verify command's checkout has no remote, so it cannot push to the source",
    )
    seen_path = tmp_path / "seen.json"
    # The switch gives the push a branch that tracks the source, where there is a remote to
    # make one from. Without it a detached HEAD alone would make both pushes fail.
    push = """
import json, subprocess, sys

def git(*argv):
    return subprocess.run(["git", *argv], capture_output=True, text=True)

remotes = git("remote")
git("switch", "factory/order-1")
commit = git("-c", "user.name=t", "-c", "user.email=t@example.invalid",
             "commit", "-q", "--allow-empty", "-m", "from a command")
seen = {
    "remotes": remotes.stdout.split() if remotes.returncode == 0 else remotes.stderr,
    "committed": commit.returncode == 0,
    "git push": "failed" if git("push").returncode else "succeeded",
    "git push origin": "failed" if git("push", "origin").returncode else "succeeded",
}
with open(sys.argv[1], "w") as handle:
    json.dump(seen, handle)
"""

    results = _run_commands(verifier, repo, head, [_py(push, seen_path)])

    assert _outcomes(results) == [("ran", 0)], (
        "setup: the verify command must run to its end"
    )
    seen = json.loads(seen_path.read_text())
    assert seen.pop("committed"), "setup: the command must have a commit to push"
    seen["source branches and tags"] = (
        "unchanged" if source_refs() == before else "changed"
    )
    assert seen == {
        "remotes": [],
        "git push": "failed",
        "git push origin": "failed",
        "source branches and tags": "unchanged",
    }, (
        "inside a verify command the checkout must list no remote, `git push` and "
        "`git push origin` must fail, and the source's branches and tags must not change"
    )


def test_verify_commands_get_runner_home(tmp_path, monkeypatch):
    """009 FR-011: sealed verify commands get a HOME of their own; the adapter's own git calls
    (reads, packing, checkout) keep the operator's HOME.
    """
    operator_home = _private_home(tmp_path, monkeypatch)
    runner_home = tmp_path / "runner-home"
    runner_home.mkdir()
    repo, head = _repo_with_work(tmp_path)

    # A stand-in git first on PATH records the HOME of every git call the adapter makes.
    real_git = shutil.which("git")
    log = tmp_path / "git-calls.jsonl"
    shim = tmp_path / "bin" / "git"
    shim.parent.mkdir()
    shim.write_text(
        _GIT_SHIM.format(
            python=sys.executable,
            log=str(log),
            stall=str(tmp_path / "never-stalls"),
            git=real_git,
        )
    )
    shim.chmod(0o755)
    monkeypatch.setenv("PATH", f"{shim.parent}{os.pathsep}{os.environ['PATH']}")

    verifier = _runner(  # a TypeError for runner_home= becomes pytest.fail in _adapter
        tmp_path,
        "run_commands() gives verify commands a HOME of their own while its git reads, "
        "packing and checkout keep the operator home",
        runner_home=runner_home,
    )

    seen = tmp_path / "command-home.txt"
    record_home = (
        "import os, sys; open(sys.argv[1], 'w').write(os.environ.get('HOME', ''))"
    )

    assert verifier.head(str(repo), "main") == head, (
        "setup: head() must still read the repository"
    )
    results = _run_commands(verifier, repo, head, [_py(record_home, seen)])

    assert _outcomes(results) == [("ran", 0)], (
        "setup: the verify command must run to its end"
    )
    assert seen.read_text() not in ("", str(runner_home)), (
        "a sealed verify command must run with a HOME of its own (009 FR-011)"
    )
    assert seen.read_text() != str(operator_home), (
        "a sealed verify command must not see the operator's home (FR-008a)"
    )

    calls = [json.loads(line) for line in log.read_text().splitlines()]
    subcommands = {_split_git_argv(call["argv"])[1] for call in calls}
    assert {"for-each-ref", "pack-objects", "index-pack", "checkout"} <= subcommands, (
        "setup: the read, the packing and the checkout must all reach the stand-in git: "
        f"{sorted(subcommands)}"
    )
    wrong = sorted(
        {
            _split_git_argv(call["argv"])[1]
            for call in calls
            if call["env"].get("HOME") != str(operator_home)
        }
    )
    assert wrong == [], (
        "the adapter's own git reads, the packing and the checkout must keep the "
        f"operator's HOME, but these git calls ran elsewhere: {wrong}"
    )


# `changes`: the net difference between two commits' trees (008 FR-002, FR-017).

ABSENT = "000000"


def _changes(tmp_path: Path, repo: Path, base: str, head: str) -> list[Change]:
    """`changes()` sorted by path, since the port promises no order."""
    verifier = _adapter(
        tmp_path,
        "changes(repo, base, head) lists every path that differs between the two trees",
    )
    assert callable(getattr(verifier, "changes", None)), (
        "LocalGitVerifier must define changes(repo, base, head): one entry per path that "
        "differs between the two trees"
    )
    return sorted(
        verifier.changes(str(repo), base, head), key=lambda change: change.path
    )


def _configure(repo: Path, text: str) -> None:
    with (repo / ".git" / "config").open("a") as config:
        config.write(text)


def test_changes_reports_the_net_difference_between_the_two_trees(tmp_path):
    repo = _new_repo(tmp_path)
    (repo / "docs").mkdir()
    (repo / "docs" / "gone.md").write_text("to be deleted\n")
    (repo / "edited.txt").write_text("before\n")
    (repo / "run.sh").write_text("#!/bin/sh\n")
    (repo / "swapped.txt").write_text("a regular file\n")
    (repo / "reverted.txt").write_text("original\n")
    (repo / "untouched.txt").write_text("same\n")
    base = _commit(repo, "base")
    # History in between must not show: a file that is edited and put back, one that comes and goes.
    (repo / "reverted.txt").write_text("temporary\n")
    (repo / "short-lived.txt").write_text("temporary\n")
    _commit(repo, "in between")
    (repo / "reverted.txt").write_text("original\n")
    (repo / "short-lived.txt").unlink()
    (repo / "docs" / "gone.md").unlink()
    (repo / "src" / "deep").mkdir(parents=True)
    (repo / "src" / "deep" / "new.py").write_text("new\n")
    (repo / "edited.txt").write_text("after\n")
    (repo / "run.sh").chmod(0o755)
    (repo / "swapped.txt").unlink()
    (repo / "swapped.txt").symlink_to("edited.txt")
    head = _commit(repo, "head")

    assert _changes(tmp_path, repo, base, head) == [
        Change("docs/gone.md", "100644", ABSENT),
        Change("edited.txt", "100644", "100644"),
        Change("run.sh", "100644", "100755"),
        Change("src/deep/new.py", ABSENT, "100644"),
        Change("swapped.txt", "100644", "120000"),
    ], (
        "changes() must report exactly the delete, modify, mode change, nested add and type "
        "change between the two trees, and nothing that only differed in between"
    )


@pytest.mark.parametrize(
    "config",
    ["", "[diff]\n\trenames = true\n"],
    ids=["default", "diff.renames=true"],
)
def test_changes_reports_a_rename_as_a_delete_and_an_add(tmp_path, config):
    repo = _new_repo(tmp_path)
    (repo / "web.test.ts").write_text("test('works', () => {})\n")
    base = _commit(repo, "base")
    _git(repo, "mv", "web.test.ts", "web.spec.ts")
    head = _commit(repo, "rename")
    _configure(repo, config)

    assert _changes(tmp_path, repo, base, head) == [
        Change("web.spec.ts", ABSENT, "100644"),
        Change("web.test.ts", "100644", ABSENT),
    ], "a rename must be reported as the old path removed and the new path added"


@pytest.mark.parametrize(
    "config",
    ["", "[diff]\n\tignoreSubmodules = all\n"],
    ids=["default", "diff.ignoreSubmodules=all"],
)
def test_changes_reports_a_gitlink(tmp_path, config):
    repo = _new_repo(tmp_path)
    base = _commit(repo, "base")
    # A gitlink entry written straight into the index: no submodule has to exist on disk.
    _git(repo, "update-index", "--add", "--cacheinfo", f"160000,{base},sub")
    _git(repo, "commit", "-q", "-m", "gitlink")
    head = _git(repo, "rev-parse", "HEAD")
    _configure(repo, config)

    assert _changes(tmp_path, repo, base, head) == [Change("sub", ABSENT, "160000")], (
        "an added gitlink must be reported whatever the repository says about submodules"
    )


def test_changes_reports_a_name_that_is_not_utf8(tmp_path):
    repo = _new_repo(tmp_path)
    base = _commit(repo, "base")
    (repo / "seed.txt").write_text("content\n")
    blob = _git(repo, "hash-object", "-w", "seed.txt")
    # macOS refuses such a name on disk, so the tree is built from its entry alone.
    tree = (
        subprocess.run(
            ["git", "mktree", "-z"],
            cwd=repo,
            input=b"100644 blob " + blob.encode() + b"\tbad-\xff.txt\0",
            check=True,
            capture_output=True,
        )
        .stdout.decode("ascii")
        .strip()
    )
    head = _git(repo, "commit-tree", tree, "-p", base, "-m", "non-utf8 name")

    assert _changes(tmp_path, repo, base, head) == [
        Change("bad-\udcff.txt", ABSENT, "100644")
    ], (
        "a non-UTF-8 name must be reported, decoded with surrogateescape so its bytes "
        "are kept"
    )


@pytest.mark.parametrize("broken", ["unknown base", "unknown head", "not a repository"])
def test_changes_raises_when_git_fails(tmp_path, broken):
    repo = _new_repo(tmp_path)
    commit = _commit(repo, "base")
    unknown = "1" * 40
    target, base, head = repo, commit, commit
    if broken == "unknown base":
        base = unknown
    elif broken == "unknown head":
        head = unknown
    else:
        target = tmp_path / "plain-directory"
        target.mkdir()
    verifier = _adapter(tmp_path, "changes() raises when git cannot answer")
    assert callable(getattr(verifier, "changes", None)), (
        "LocalGitVerifier must define changes(), raising when git fails instead of "
        "answering with no changes"
    )

    with pytest.raises(Exception):  # noqa: B017 - the port allows any exception
        verifier.changes(str(target), base, head)
        pytest.fail(f"changes() must raise for {broken}, not answer")


def _verify_rows(tmp_path: Path, verifier, repo: Path, base: str, argvs: list[list[str]]):
    """The `verify` rows for `argvs` on factory/x, through the checks, which know the base commit."""
    predicate = {
        "branch": "factory/x",
        "min_commits_past_base": 1,
        "verify": [{"cmd": shlex.join(argv), "expect": "0"} for argv in argvs],
        "tasks": [],
        "pr": "optional",
        "report_path": "report.txt",
    }
    budget = SimpleNamespace(
        order_id="order-1",
        token="token-1",
        limits=VerifyLimits(command_seconds=20),
        seconds_left=60,
        on_group=lambda pgid, started_at: None,
    )
    result = evaluate(predicate, "factory/x", str(repo), base, verifier, budget)
    return [
        (row["outcome"], row["exit_code"])
        for row in result["checks"]
        if row["kind"] == "verify"
    ]


# Exit bits: 1 the stash object is readable, 2 another branch's object is readable, 4 the objects
# are not exactly those reachable from base and head, 8 HEAD is not the verified commit.
_INSPECT_OBJECTS = """
import subprocess, sys
head, stashed, sibling, planted, *reachable = sys.argv[1:]
def git(*argv, data=None):
    return subprocess.run(["git", *argv], input=data, capture_output=True, text=True)
code = 0
if git("cat-file", "-e", stashed).returncode == 0:
    code |= 1
if git("cat-file", "-e", sibling).returncode == 0:
    code |= 2
listed = git("cat-file", "--batch-all-objects", "--batch-check=%(objectname)").stdout.split()
if set(listed) != set(reachable):
    code |= 4
if git("rev-parse", "HEAD").stdout.strip() != head:
    code |= 8
git("hash-object", "-w", "--stdin", data=planted)
sys.exit(code)
"""


def test_checkout_holds_only_reachable_objects(tmp_path, monkeypatch):
    """FR-011: each command starts from a checkout holding only what base and head reach."""
    _private_home(tmp_path, monkeypatch)
    repo = _new_repo(tmp_path)
    (repo / "report.txt").write_text("before base\n")
    _commit(repo, "root")
    (repo / "report.txt").write_text("at base\n")
    base = _commit(repo, "base")
    _git(repo, "checkout", "-q", "-b", "factory/x")
    (repo / "work.txt").write_text("the verified work\n")
    head = _commit(repo, "work")
    _git(repo, "checkout", "-q", "-b", "other", base)
    (repo / "other.txt").write_text("another branch only\n")
    _commit(repo, "other")
    sibling = _git(repo, "rev-parse", "other:other.txt")
    _git(repo, "checkout", "-q", "main")
    (repo / "report.txt").write_text("stashed and never committed\n")
    _git(repo, "stash", "push", "-q")
    stashed = _git(repo, "rev-parse", "stash@{0}:report.txt")
    reachable = [
        line.split()[0]
        for line in _git(repo, "rev-list", "--objects", base, head).splitlines()
    ]
    assert stashed not in reachable and sibling not in reachable, (
        "setup: neither object may be reachable from base or head"
    )
    verifier = _runner(tmp_path, "it gives each command only the base and verified objects")
    inspect = _py(_INSPECT_OBJECTS, head, stashed, sibling)

    rows = _verify_rows(
        tmp_path,
        verifier,
        repo,
        base,
        # The first writes an object into its repository; the second must not find it.
        [
            [*inspect, "written by the first command", *reachable],
            [*inspect, "written by the second command", *reachable],
        ],
    )

    assert rows == [("pass", 0), ("pass", 0)], (
        "FR-011: each command must see exactly the objects reachable from base and head, at head; "
        "exit bits: 1 stash object readable, 2 other branch's object readable, "
        f"4 object set differs (extra or missing), 8 wrong HEAD; got {rows}"
    )


# Writes a tracked file, a new one, one in HOME and one in TMPDIR, after the location checks.
# Exit bits: 1 cwd, HOME or TMPDIR is under the data directory, 2 under the runner home,
# 4 TMPDIR is unset.
_WRITE_STATE = """
import os, sys
data_dir, runner_home = (os.path.realpath(path) for path in sys.argv[1:])
def under(path, root):
    return os.path.commonpath([os.path.realpath(path), root]) == root
places = [os.getcwd(), os.environ["HOME"], os.environ.get("TMPDIR")]
code = 0
if any(under(place, data_dir) for place in places if place):
    code |= 1
if any(under(place, runner_home) for place in places if place):
    code |= 2
if not places[2]:
    code |= 4
with open("report.txt", "w") as handle:
    handle.write("changed by the first command\\n")
for place in places:
    if place:
        with open(os.path.join(place, "left-behind"), "w") as handle:
            handle.write("x")
sys.exit(code)
"""

# Exit bits: 1 a source file change or addition is visible, 2 the HOME file, 4 the TMPDIR file.
_LOOK_FOR_STATE = """
import os, sys
code = 0
if os.path.exists("left-behind") or open("report.txt").read() != "at head\\n":
    code |= 1
if os.path.exists(os.path.join(os.environ["HOME"], "left-behind")):
    code |= 2
tmp = os.environ.get("TMPDIR")
if tmp and os.path.exists(os.path.join(tmp, "left-behind")):
    code |= 4
sys.exit(code)
"""


def test_commands_do_not_share_state(tmp_path, monkeypatch):
    """FR-011, SC-003: nothing one command writes is visible to the next."""
    _private_home(tmp_path, monkeypatch)
    repo = _new_repo(tmp_path)
    (repo / "report.txt").write_text("at base\n")
    base = _commit(repo, "base")
    _git(repo, "checkout", "-q", "-b", "factory/x")
    (repo / "report.txt").write_text("at head\n")
    _commit(repo, "work")
    _git(repo, "checkout", "-q", "main")
    data_dir = tmp_path / "data"
    data_dir.mkdir(mode=0o700)
    runner_home = tmp_path / "separate-runner-home"
    runner_home.mkdir()
    # The verification root is inside the data directory, as `cli._core` builds it.
    verifier = _runner(
        data_dir,
        "it gives each command its own checkout, HOME and TMPDIR",
        runner_home=runner_home,
    )

    rows = _verify_rows(
        tmp_path,
        verifier,
        repo,
        base,
        [_py(_WRITE_STATE, data_dir, runner_home), _py(_LOOK_FOR_STATE)],
    )

    assert rows == [("pass", 0), ("pass", 0)], (
        "FR-011/SC-003: first command's exit bits: 1 a directory is under the data directory, "
        "2 under the runner home, 4 no TMPDIR; second command's exit bits: 1 source file, "
        f"2 HOME file, 4 TMPDIR file from the first is visible; got {rows}"
    )
