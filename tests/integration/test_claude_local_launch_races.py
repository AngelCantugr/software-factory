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
    make_git_logger,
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


_SNAPSHOTTING_CLAUDE = """#!{python}
import os, shutil, sys
if "--bg" in sys.argv:
    # What the runner home's .claude.json holds at the moment the session is started.
    home = {home!r}
    order = os.path.basename(os.path.dirname(os.getcwd()))
    try:
        shutil.copyfile(os.path.join(home, ".claude.json"), {snaps!r} + "/" + order + ".json")
    except OSError:
        open({snaps!r} + "/" + order + ".missing", "w").close()
os.execv({wrapper!r}, [{wrapper!r}] + sys.argv[1:])
"""


def _snapshotting_claude(base, wrapper, home):
    snaps = base / "snapshots"
    snaps.mkdir(exist_ok=True)
    path = base / "snapshot-bin" / "claude"
    path.parent.mkdir(exist_ok=True)
    path.write_text(
        _SNAPSHOTTING_CLAUDE.format(
            python=sys.executable, snaps=str(snaps), wrapper=str(wrapper), home=str(home)
        )
    )
    path.chmod(0o755)
    return path, snaps


def _trusted(home):
    """The `projects` map of the runner home's .claude.json and the whole document."""
    import json

    document = json.loads((home / ".claude.json").read_text())
    return document, document.get("projects", {})


def _is_trusted(projects, worktree):
    entry = projects.get(os.path.realpath(worktree))
    return isinstance(entry, dict) and entry.get("hasTrustDialogAccepted") is True


def _slow_renames(patch):
    """Hold every rename onto a `.claude.json` back by 0.2 s, widening a read-modify-write window."""
    import time

    for name in ("replace", "rename"):
        real = getattr(os, name)

        def slowed(src, dst, *rest, _real=real, **kwargs):
            if os.path.basename(os.fspath(dst)) == ".claude.json":
                time.sleep(0.2)
            return _real(src, dst, *rest, **kwargs)

        patch.setattr(os, name, slowed)


def test_worktree_trust_flag_under_runner_home_lock(tmp_path, monkeypatch):
    """FR-008, research R11: the trust flag is written before --bg, kept beside other keys, lock-protected."""
    import json

    from software_factory.runners._proc import RunnerError

    repo, sha = make_repo(tmp_path)
    wrapper, log, _ = make_wrapper(tmp_path)
    claude, snaps = _snapshotting_claude(
        tmp_path, wrapper, runner_home_kwargs(tmp_path)["runner_home"]
    )
    home = runner_home_kwargs(tmp_path)["runner_home"]
    # A large document, so that an unlocked read-modify-write has a wide window to lose an update.
    existing = {
        "hasCompletedOnboarding": True,
        "customKey": {"keep": ["me"]},
        "projects": {
            f"/old/project-{n}": {"hasTrustDialogAccepted": True, "allowedTools": [n]}
            for n in range(4000)
        },
    }
    (home / ".claude.json").write_text(json.dumps(existing))
    runner = make_runner(tmp_path, claude, _env(tmp_path))

    # 1. One launch: the flag is already there when --bg starts, and every other key survives.
    handle, exc = try_launch(runner, ORDER_ID, launch_description(repo, sha))

    assert exc is None and handle, f"the launch must succeed, raised {exc!r}"
    worktree = tmp_path / "runner-root" / ORDER_ID / "work"
    assert (snaps / f"{ORDER_ID}.json").exists(), (
        "<runner home>/.claude.json must exist when `claude --bg` starts (FR-008; research R11)"
    )
    at_start = json.loads((snaps / f"{ORDER_ID}.json").read_text())
    assert _is_trusted(at_start.get("projects", {}), worktree), (
        "projects[<realpath worktree>].hasTrustDialogAccepted must be true in <runner home>/.claude.json "
        "before `claude --bg` starts (FR-008; plan-sourced: research R11)"
    )
    document, projects = _trusted(home)
    assert document["hasCompletedOnboarding"] is True and document["customKey"] == {
        "keep": ["me"]
    }, "every other top-level key of .claude.json must be kept (plan-sourced: research R11)"
    assert all(projects.get(k) == v for k, v in existing["projects"].items()), (
        "every other project entry of .claude.json must be kept as it was (plan-sourced: research R11)"
    )

    # 2. Concurrent launches, one runner spelling the home through a symlink: the lock is keyed on
    # realpath(runner_home) (plan-sourced: tasks.md T055), so no launch loses another's flag.
    link = tmp_path / "home-link"
    link.symlink_to(home, target_is_directory=True)
    via_link = ClaudeLocalRunner_with_home(tmp_path, claude, link)
    orders = [f"ord-{n:04d}" for n in range(2, 8)]
    gitlog, _ = make_git_logger(tmp_path, rendezvous=len(orders))
    plain = make_runner(tmp_path, claude, _env(tmp_path), git=gitlog)
    runners = {o: (plain if n % 2 else via_link) for n, o in enumerate(orders)}
    barrier = threading.Barrier(len(orders))

    def go(order_id):
        barrier.wait()
        return try_launch(
            runners[order_id], order_id, launch_description(repo, sha, order_id)
        )

    # Each rename of .claude.json is held back 0.2 s, so that without the lock two launches would
    # both read the old document and the later rename would drop the earlier flag.
    with monkeypatch.context() as slow, ThreadPoolExecutor(len(orders)) as pool:
        _slow_renames(slow)
        results = dict(zip(orders, pool.map(go, orders), strict=True))

    for order_id, (got, raised) in results.items():
        assert raised is None and got, f"{order_id}: the concurrent launch raised {raised!r}"
    _, projects = _trusted(home)
    for order_id in [ORDER_ID, *orders]:
        assert _is_trusted(projects, tmp_path / "runner-root" / order_id / "work"), (
            f"{order_id}: the concurrent launches must each leave their trust flag in .claude.json "
            "(FR-008; plan-sourced: research R11, lock on realpath(runner_home))"
        )

    # 3. release removes the entry, under the same lock, while another launch adds its own.
    from tests.fakes.claude_stub import set_state

    target_handle = results[orders[0]][0]
    set_state(log, target_handle, "done", keep_process=False)
    target_order = orders[0]
    removed_worktree = tmp_path / "runner-root" / target_order / "work"
    late_order = "ord-0009"
    barrier = threading.Barrier(2)
    description = launch_description(repo, sha, target_order)

    def release(_):
        barrier.wait()
        return plain.release(target_order, target_handle, description)

    def late_launch(_):
        barrier.wait()
        return try_launch(
            via_link, late_order, launch_description(repo, sha, late_order)
        )

    with monkeypatch.context() as slow, ThreadPoolExecutor(2) as pool:
        _slow_renames(slow)
        released = pool.submit(release, 0)
        launched = pool.submit(late_launch, 0)
        released.result()
        late_handle, late_exc = launched.result()

    assert late_exc is None and late_handle, f"the late launch raised {late_exc!r}"
    document, projects = _trusted(home)
    assert not os.path.realpath(removed_worktree) in projects, (
        "release must remove the released order's entry from .claude.json (FR-008; "
        "plan-sourced: research R11)"
    )
    for order_id in [ORDER_ID, *orders[1:], late_order]:
        assert _is_trusted(projects, tmp_path / "runner-root" / order_id / "work"), (
            f"{order_id}: release of another order must not remove or lose this order's flag "
            "(plan-sourced: tasks.md T055, same lock for release)"
        )
    assert document["customKey"] == {"keep": ["me"]} and all(
        projects.get(k) == v for k, v in existing["projects"].items()
    ), "release must keep every other key and project entry (plan-sourced: research R11)"

    # 4. A flag missing on the re-read: a bare RunnerError, and no --bg runs.
    starts_before = len(start_calls(log))
    real_replace, real_rename = os.replace, os.rename

    def clobbering(real):
        def swap(src, dst, *rest, **kwargs):
            real(src, dst, *rest, **kwargs)
            if os.path.basename(os.fspath(dst)) == ".claude.json":
                data = json.loads(open(dst).read())
                data["projects"] = {
                    k: v for k, v in data.get("projects", {}).items() if "ord-0010" not in k
                }
                with open(dst, "w") as handle:
                    json.dump(data, handle)

        return swap

    monkeypatch.setattr(os, "replace", clobbering(real_replace))
    monkeypatch.setattr(os, "rename", clobbering(real_rename))
    lost_handle, lost_exc = try_launch(
        plain, "ord-0010", launch_description(repo, sha, "ord-0010")
    )
    monkeypatch.undo()

    assert lost_handle is None and lost_exc is not None, (
        "a trust flag missing on the re-read must fail the launch, got handle "
        f"{lost_handle!r} (FR-008; plan-sourced: contract step 2a)"
    )
    assert type(lost_exc) is RunnerError, (
        f"the failure must be a bare RunnerError, got {lost_exc!r} (plan-sourced: contract step 2a)"
    )
    assert lost_exc.args == () and lost_exc.__cause__ is None, (
        "the RunnerError must carry no text and no cause (plan-sourced: contract step 2a)"
    )
    assert len(start_calls(log)) == starts_before, (
        "no `claude --bg` may run when the trust flag is missing on the re-read "
        "(plan-sourced: tasks.md T055)"
    )


def ClaudeLocalRunner_with_home(base, claude, home):  # noqa: N802 - a builder, named for its product
    """A runner like `make_runner` builds, with its runner home spelled as `home`."""
    from software_factory.runners.claude_local import ClaudeLocalRunner

    return ClaudeLocalRunner(
        root=base / "runner-root",
        claude=str(claude),
        env=_env(base),
        runner_home=home,
        artefact_root=runner_home_kwargs(base)["artefact_root"],
    )


def test_non_object_claude_json_fails_launch_untouched(tmp_path):
    """FR-008: a `.claude.json` that is not a JSON object fails the launch, unchanged, starting nothing."""
    from software_factory.runners._proc import RunnerError

    repo, sha = make_repo(tmp_path)
    wrapper, log, _ = make_wrapper(tmp_path)
    home = runner_home_kwargs(tmp_path)["runner_home"]
    document = home / ".claude.json"
    document.write_text("[]")
    before = set(home.iterdir())
    runner = make_runner(tmp_path, wrapper, _env(tmp_path))

    handle, exc = try_launch(runner, ORDER_ID, launch_description(repo, sha))

    assert handle is None and type(exc) is RunnerError, (
        f"a non-object .claude.json must fail the launch with a bare RunnerError, got {exc!r}"
    )
    assert exc.args == () and exc.__cause__ is None and exc.__context__ is None, (
        "the failure must be a bare RunnerError with no args and no exception chain "
        f"(cause={exc.__cause__!r}, context={exc.__context__!r})"
    )
    assert start_calls(log) == [], "no `claude --bg` may run when .claude.json is not an object"
    assert document.read_text() == "[]", "the non-object .claude.json must be left as it was"
    assert set(home.iterdir()) == before, "no temporary file may be left in the runner home"


def test_runner_home_lock_is_shared_across_runner_roots(tmp_path):
    """plan-sourced: contract runner-hardening.md step 2a.

    Step 2a: "Under a runner-home-wide lock (`realpath(runner_home)`, not the order lock), read-modify-write
    the trust flag ... then re-read it and raise a bare `RunnerError` if the flag is missing." The lock
    protects the runner home's `.claude.json`, so it must be one lock per runner home, whatever runner
    root a runner uses: a second runner (another root, same home) must wait behind the first.
    """
    from software_factory.runners._proc import RunnerError
    from software_factory.runners.claude_local import ClaudeLocalRunner, Timeouts

    repo, sha = make_repo(tmp_path)
    wrapper, log, _ = make_wrapper(tmp_path)
    home = runner_home_kwargs(tmp_path)["runner_home"]
    holder = make_runner(tmp_path, wrapper, _env(tmp_path))
    other = ClaudeLocalRunner(
        root=tmp_path / "other-runner-root",
        claude=str(wrapper),
        env=_env(tmp_path),
        timeouts=Timeouts(lock=0.5),
        **runner_home_kwargs(tmp_path),
    )

    (tmp_path / "runner-root").mkdir(mode=0o700)  # a launch makes the root; the bare lock needs it
    with holder._runner_home_lock():
        handle, exc = try_launch(other, "ord-0002", launch_description(repo, sha, "ord-0002"))

    assert handle is None and type(exc) is RunnerError, (
        "a runner with another root but the same runner home must wait behind the held runner-home "
        f"lock and fail with a bare RunnerError once its bounded wait is spent, got {handle!r}/{exc!r} "
        "(plan-sourced: contract runner-hardening.md step 2a)"
    )
    assert exc.args == () and exc.__cause__ is None, (
        "the lock-wait failure must be a bare RunnerError (plan-sourced: contract runner-hardening.md step 2a)"
    )
    assert start_calls(log) == [], (
        "no `claude --bg` may start while another runner holds the runner-home lock "
        "(plan-sourced: contract runner-hardening.md step 2a)"
    )

    # Once released, the same runner proceeds and its trust flag is written to the shared home.
    handle, exc = try_launch(other, "ord-0003", launch_description(repo, sha, "ord-0003"))
    assert exc is None and handle, f"after release the launch must succeed, raised {exc!r}"
    projects = _trusted(home)[1]
    assert _is_trusted(projects, tmp_path / "other-runner-root" / "ord-0003" / "work"), (
        "the trust flag must be in the shared <runner home>/.claude.json "
        "(plan-sourced: contract runner-hardening.md step 2a; research R11)"
    )
