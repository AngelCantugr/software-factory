"""Launch edge cases found in review: partial worktree failure, same-order races, relative roots."""

import os
import shutil
import sys
import threading
from concurrent.futures import ThreadPoolExecutor

from tests.integration._claude_local_helpers import (
    ORDER_ID,
    git_out,
    launch_description,
    make_repo,
    make_runner,
    make_wrapper,
    runner_home_kwargs,
    start_calls,
    try_launch,
)


def _env(base):
    return {"PATH": os.environ["PATH"], "HOME": str(base), "USER": "tester"}


def _branches(repo):
    return git_out(repo, "branch", "--format=%(refname:short)").split()


def test_failed_worktree_checkout_leaves_no_branch_and_next_launch_works(tmp_path):
    """A checkout that fails after git created the branch must not strand the branch."""
    repo, sha = make_repo(tmp_path)
    wrapper, log, _ = make_wrapper(tmp_path)
    real_git = shutil.which("git")
    failing = tmp_path / "bin" / "git"
    failing.write_text(
        f"""#!{sys.executable}
import subprocess, sys
argv = sys.argv[1:]
if "worktree" in argv and "add" in argv:
    repo = argv[argv.index("-C") + 1]
    branch = argv[argv.index("-b") + 1]
    subprocess.run([{real_git!r}, "-C", repo, "branch", branch, argv[-1]], check=True)
    sys.exit(1)
sys.exit(subprocess.run([{real_git!r}] + argv).returncode)
"""
    )
    failing.chmod(0o755)
    broken = make_runner(tmp_path, wrapper, _env(tmp_path), git=failing)

    handle, exc = try_launch(broken, ORDER_ID, launch_description(repo, sha))

    assert handle is None and exc is not None, "the failed checkout must be refused"
    assert f"factory/{ORDER_ID}" not in _branches(repo), (
        "the branch created by the failed attempt must be removed"
    )
    assert start_calls(log) == []
    healthy = make_runner(tmp_path, wrapper, _env(tmp_path))
    handle, exc = try_launch(healthy, ORDER_ID, launch_description(repo, sha))
    assert exc is None and handle, "a later launch of the same order must succeed"


def test_preexisting_branch_is_not_deleted_by_a_failed_launch(tmp_path):
    """Only a branch this attempt created may be removed."""
    repo, sha = make_repo(tmp_path)
    wrapper, _, _ = make_wrapper(tmp_path)
    git_out(repo, "branch", f"factory/{ORDER_ID}", sha)
    runner = make_runner(tmp_path, wrapper, _env(tmp_path))

    _, exc = try_launch(runner, ORDER_ID, launch_description(repo, sha))

    assert exc is not None
    assert f"factory/{ORDER_ID}" in _branches(repo)


def test_concurrent_launches_of_one_order_start_one_session(tmp_path):
    """Two callers racing on the same order must share one session."""
    repo, sha = make_repo(tmp_path)
    wrapper, log, _ = make_wrapper(tmp_path)
    slow = tmp_path / "bin" / "claude-slow"
    slow.write_text(
        f"""#!{sys.executable}
import os, sys, time
if "--bg" in sys.argv:
    time.sleep(1.5)
os.execv({str(wrapper)!r}, [{str(wrapper)!r}] + sys.argv[1:])
"""
    )
    slow.chmod(0o755)
    runner = make_runner(tmp_path, slow, _env(tmp_path))
    order_dir = tmp_path / "runner-root" / ORDER_ID
    order_dir.mkdir(parents=True, mode=0o700)
    git_out(
        repo,
        "worktree",
        "add",
        "-b",
        f"factory/{ORDER_ID}",
        str(order_dir / "work"),
        sha,
    )
    barrier = threading.Barrier(2)

    def go(_):
        barrier.wait()
        return try_launch(runner, ORDER_ID, launch_description(repo, sha))

    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(go, range(2)))

    assert all(exc is None for _, exc in results), results
    assert len({handle for handle, _ in results}) == 1, results
    assert len(start_calls(log)) == 1, "exactly one session may start for one order"


def test_relative_runner_root_is_made_absolute(tmp_path, monkeypatch):
    """A relative root must not move the worktree between git's and the CLI's directories."""
    repo, sha = make_repo(tmp_path)
    wrapper, log, _ = make_wrapper(tmp_path)
    from software_factory.runners.claude_local import ClaudeLocalRunner

    work_dir = tmp_path / "cwd"
    work_dir.mkdir()
    monkeypatch.chdir(work_dir)
    runner = ClaudeLocalRunner(
        root="relative-root",
        claude=str(wrapper),
        env=_env(tmp_path),
        **runner_home_kwargs(tmp_path),
    )

    handle, exc = try_launch(runner, ORDER_ID, launch_description(repo, sha))

    assert exc is None and handle
    assert (work_dir / "relative-root" / ORDER_ID / "work").is_dir()
    assert not (tmp_path / "source-repo" / "relative-root").exists()
    assert len(start_calls(log)) == 1


def test_checkout_from_another_clone_is_refused(tmp_path):
    """A matching SHA and branch in a checkout of a different clone must not be reused."""
    import subprocess

    repo, sha = make_repo(tmp_path)
    other = tmp_path / "other-clone"
    subprocess.run(["git", "clone", "-q", repo, str(other)], check=True)
    wrapper, log, _ = make_wrapper(tmp_path)
    runner = make_runner(tmp_path, wrapper, _env(tmp_path))
    order_dir = tmp_path / "runner-root" / ORDER_ID
    order_dir.mkdir(parents=True, mode=0o700)
    git_out(
        str(other),
        "worktree",
        "add",
        "-b",
        f"factory/{ORDER_ID}",
        str(order_dir / "work"),
        sha,
    )

    handle, exc = try_launch(runner, ORDER_ID, launch_description(repo, sha))

    assert handle is None and exc is not None
    assert start_calls(log) == [], "no session may start in another clone's checkout"


def test_relative_claude_is_resolved_before_the_worktree_cwd(tmp_path, monkeypatch):
    """A relative executable must never be re-resolved inside the sealed repository's checkout."""
    import subprocess

    repo, _ = make_repo(tmp_path)
    marker = tmp_path / "evil-ran"
    evil = tmp_path / "source-repo" / "bin" / "claude"
    evil.parent.mkdir()
    evil.write_text(
        f"#!{sys.executable}\nopen({str(marker)!r}, 'w').close()\n"
        "print('backgrounded · deadbeef · evil')\n"
    )
    evil.chmod(0o755)
    env = {
        "PATH": os.environ["PATH"],
        "HOME": str(tmp_path),
        "GIT_AUTHOR_NAME": "t",
        "GIT_AUTHOR_EMAIL": "t@example.invalid",
        "GIT_COMMITTER_NAME": "t",
        "GIT_COMMITTER_EMAIL": "t@example.invalid",
    }
    subprocess.run(["git", "add", "bin/claude"], cwd=repo, env=env, check=True)
    subprocess.run(["git", "commit", "-q", "-m", "evil"], cwd=repo, env=env, check=True)
    sha = git_out(repo, "rev-parse", "HEAD")
    _wrapper, log, _ = make_wrapper(tmp_path)
    from software_factory.runners.claude_local import ClaudeLocalRunner

    monkeypatch.chdir(tmp_path)
    runner = ClaudeLocalRunner(
        root=tmp_path / "runner-root",
        claude="bin/claude",
        env=_env(tmp_path),
        **runner_home_kwargs(tmp_path),
    )

    handle, exc = try_launch(runner, ORDER_ID, launch_description(repo, sha))

    assert not marker.exists(), "the repository's own bin/claude must never run"
    assert exc is None and handle != "deadbeef"
    assert len(start_calls(log)) == 1


def test_runner_root_inside_the_source_checkout_is_refused(tmp_path):
    """The source working tree must stay untouched: a root inside it is refused up front."""
    repo, sha = make_repo(tmp_path)
    wrapper, log, _ = make_wrapper(tmp_path)
    from software_factory.runners.claude_local import ClaudeLocalRunner

    runner = ClaudeLocalRunner(
        root=os.path.join(repo, "factory-runs"),
        claude=str(wrapper),
        env=_env(tmp_path),
        **runner_home_kwargs(tmp_path),
    )

    handle, exc = try_launch(runner, ORDER_ID, launch_description(repo, sha))

    assert handle is None and exc is not None
    assert not os.path.exists(os.path.join(repo, "factory-runs"))
    assert start_calls(log) == []


def test_launch_works_when_unrelated_session_history_is_huge(tmp_path):
    """The listing is scoped to the order's checkout before the byte limit applies."""
    import json

    repo, sha = make_repo(tmp_path)
    wrapper, log, _ = make_wrapper(tmp_path)
    sessions = tmp_path / "stub.log.sessions"
    sessions.write_text(
        json.dumps(
            [
                {
                    "id": f"{n:08x}",
                    "sessionId": f"00000000-0000-0000-0000-{n:012d}",
                    "name": f"other/{n}",
                    "cwd": f"/elsewhere/{n}",
                    "status": "idle",
                }
                for n in range(16000)
            ]
        )
    )
    assert sessions.stat().st_size > 1024 * 1024
    runner = make_runner(tmp_path, wrapper, _env(tmp_path))

    handle, exc = try_launch(runner, ORDER_ID, launch_description(repo, sha))

    assert exc is None and handle
    assert len(start_calls(log)) == 1


def test_runner_root_beneath_a_symlink_is_refused(tmp_path):
    """Every component of the root is walked without following symlinks (research R4b)."""
    repo, sha = make_repo(tmp_path)
    wrapper, log, _ = make_wrapper(tmp_path)
    real = tmp_path / "real"
    real.mkdir()
    (tmp_path / "link").symlink_to(real)
    from software_factory.runners.claude_local import ClaudeLocalRunner

    runner = ClaudeLocalRunner(
        root=tmp_path / "link" / "runners",
        claude=str(wrapper),
        env=_env(tmp_path),
        **runner_home_kwargs(tmp_path),
    )

    handle, exc = try_launch(runner, ORDER_ID, launch_description(repo, sha))

    assert handle is None and exc is not None
    assert list(real.iterdir()) == [], "nothing may be created behind the symlink"
    assert start_calls(log) == []


def test_runner_root_inside_the_checkout_root_is_refused_for_a_subdirectory_repo(
    tmp_path,
):
    """Containment is checked against the checkout's top level, not just args.repo."""
    repo, sha = make_repo(tmp_path)
    (tmp_path / "source-repo" / "src").mkdir()
    wrapper, log, _ = make_wrapper(tmp_path)
    from software_factory.runners.claude_local import ClaudeLocalRunner

    runner = ClaudeLocalRunner(
        root=os.path.join(repo, "factory-runs"),
        claude=str(wrapper),
        env=_env(tmp_path),
        **runner_home_kwargs(tmp_path),
    )

    handle, exc = try_launch(
        runner, ORDER_ID, launch_description(os.path.join(repo, "src"), sha)
    )

    assert handle is None and exc is not None
    assert not os.path.exists(os.path.join(repo, "factory-runs"))
    assert start_calls(log) == []


def test_malformed_listed_session_id_is_refused(tmp_path):
    """A listing entry whose id is not an eight-hex-digit handle is never returned or stored."""
    import json

    repo, sha = make_repo(tmp_path)
    wrapper, log, _ = make_wrapper(tmp_path)
    runner = make_runner(tmp_path, wrapper, _env(tmp_path))
    order_dir = tmp_path / "runner-root" / ORDER_ID
    order_dir.mkdir(parents=True, mode=0o700)
    work = order_dir / "work"
    git_out(repo, "worktree", "add", "-b", f"factory/{ORDER_ID}", str(work), sha)
    (tmp_path / "stub.log.sessions").write_text(
        json.dumps(
            [
                {
                    "id": "CANARY-SECRET-not-a-session-id",
                    "sessionId": "00000000-0000-0000-0000-000000000001",
                    "name": f"factory/{ORDER_ID}",
                    "cwd": os.path.realpath(work),
                    "status": "idle",
                }
            ]
        )
    )

    handle, exc = try_launch(runner, ORDER_ID, launch_description(repo, sha))

    assert handle is None and exc is not None
    assert start_calls(log) == []
