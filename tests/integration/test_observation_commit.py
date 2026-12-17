"""`ClaudeLocalRunner.collect`: the factory's commit of what a run left (spec FR-005, FR-007).

Every repository here is a throwaway one under ``tmp_path``. The runner passes only PATH, HOME and
USER, so the committer identity comes from a ``.gitconfig`` written into the test's own HOME.

Expected values come from spec.md, research.md R4 and contracts/runner-observation.md.
"""

import os
import shutil
import subprocess
import sys

import pytest

from software_factory.runner import Outputs
from software_factory.runners._proc import RunnerError
from tests.integration._claude_local_helpers import (
    ORDER_ID,
    git_out,
    launch_description,
    make_git_logger,
    make_repo,
    make_runner,
    make_wrapper,
)
from tests.support.tree import diff, snapshot

_BRANCH = f"factory/{ORDER_ID}"
_OTHER_ORDER = "ord-0002"
_MESSAGE = "factory/{}: work left by the run"
_UNCHANGED = {"added": [], "changed": [], "removed": []}


def _source_repo(tmp_path):
    """A repository with a tracked file, an ignore rule and a bare ``origin`` to push to."""
    repo, _ = make_repo(tmp_path)
    source = tmp_path / "source-repo"
    (source / "tracked.txt").write_text("base\n")
    (source / ".gitignore").write_text("*.log\nignored-dir/\n")
    git_out(repo, "add", "-A")
    git_out(repo, "commit", "-q", "-m", "files")
    git_out(tmp_path, "init", "-q", "--bare", str(tmp_path / "origin.git"))
    git_out(repo, "remote", "add", "origin", str(tmp_path / "origin.git"))
    return repo, git_out(repo, "rev-parse", "HEAD")


def _runner(tmp_path, git=None):
    home = tmp_path / "home"
    home.mkdir()
    (home / ".gitconfig").write_text(
        "[user]\n\tname = factory-test\n\temail = factory@example.invalid\n"
    )
    wrapper, _, _ = make_wrapper(tmp_path)
    # bin/ goes first on PATH so that a bare "git" also reaches a stand-in placed there.
    env = {
        "PATH": f"{wrapper.parent}{os.pathsep}{os.environ['PATH']}",
        "HOME": str(home),
        "USER": "tester",
    }
    return make_runner(tmp_path, wrapper, env, git=git)


def _launch(runner, tmp_path, repo, sha, order_id=ORDER_ID):
    """Launch the order and return (handle, sealed description, checkout path)."""
    description = launch_description(repo, sha, order_id)
    handle = runner.launch(order_id, description)
    return handle, description, tmp_path / "runner-root" / order_id / "work"


def _leave_work(checkout):
    (checkout / "tracked.txt").write_text("changed by the run\n")
    (checkout / "new.txt").write_text("created by the run\n")


def _try_collect(runner, handle, description, order_id=ORDER_ID):
    """Return (outputs, None) or (None, the RunnerError) so a test can assert on either."""
    try:
        return runner.collect(order_id, handle, description), None
    except RunnerError as exc:
        return None, exc


def _commits_since(repo, sha, branch=_BRANCH):
    return int(git_out(repo, "rev-list", "--count", f"{sha}..refs/heads/{branch}"))


def _changes(repo, sha):
    out = git_out(
        repo, "diff-tree", "-r", "--name-status", sha, f"refs/heads/{_BRANCH}"
    )
    return sorted(out.splitlines())


def _refs(repo):
    return git_out(repo, "for-each-ref", "--format=%(refname) %(objectname)")


def _assert_nothing_merged_or_pushed(tmp_path, repo, sha):
    assert git_out(repo, "rev-parse", "refs/heads/main") == sha, (
        "collect must not merge: main of the sealed repository must not move (FR-005)"
    )
    assert _refs(tmp_path / "origin.git") == "", (
        "collect must not push: the remote must still hold no ref (FR-005)"
    )


def _assert_bare(error):
    assert (error.args, error.__cause__, error.__context__) == ((), None, None), (
        "collect must raise one argument-less RunnerError with no chain (FR-016)"
    )


# T027


def test_collect_commits_leftover_work_once(tmp_path):
    repo, sha = _source_repo(tmp_path)
    runner = _runner(tmp_path)
    handle, description, checkout = _launch(runner, tmp_path, repo, sha)
    clean_handle, clean_description, clean_checkout = _launch(
        runner, tmp_path, repo, sha, _OTHER_ORDER
    )
    _leave_work(checkout)
    (checkout / "debug.log").write_text("ignored\n")

    outputs, error = _try_collect(runner, handle, description)

    assert error is None, (
        "collect must commit the work left in the checkout and return, not raise (FR-005)"
    )
    assert outputs == Outputs(_BRANCH, str(checkout), settings_unchanged=True), (
        "collect must return the order's branch and <root>/<order_id>/work (FR-005)"
    )
    assert _commits_since(repo, sha) == 1, (
        f"the leftover work must land as exactly one commit on {_BRANCH} (FR-005)"
    )
    assert _changes(repo, sha) == ["A\tnew.txt", "M\ttracked.txt"], (
        "the commit must hold the modified tracked file and the untracked file, "
        "and not the ignored one (FR-005)"
    )
    assert git_out(repo, "show", f"{_BRANCH}:tracked.txt") == "changed by the run"
    assert git_out(repo, "log", "-1", "--format=%B", _BRANCH) == _MESSAGE.format(
        ORDER_ID
    ), "the commit must carry the factory's fixed message (research R4)"
    assert git_out(checkout, "status", "--porcelain") == "", (
        "after collect nothing uncommitted may remain in the checkout (FR-005)"
    )

    again, error = _try_collect(runner, handle, description)

    assert error is None and again == outputs, (
        "a second collect must succeed and return the same outputs (FR-005)"
    )
    assert _commits_since(repo, sha) == 1, (
        "a second collect with nothing uncommitted must make no commit (SC-007)"
    )

    clean, error = _try_collect(runner, clean_handle, clean_description, _OTHER_ORDER)

    assert error is None and clean == Outputs(
        f"factory/{_OTHER_ORDER}", str(clean_checkout), settings_unchanged=True
    ), "collect of a clean checkout must succeed and return its outputs (FR-005)"
    assert _commits_since(repo, sha, f"factory/{_OTHER_ORDER}") == 0, (
        "a clean checkout must gain 0 commits (SC-007)"
    )
    _assert_nothing_merged_or_pushed(tmp_path, repo, sha)


def _marker_script(path, marker, tail="exit 0"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"#!/bin/sh\n: > '{marker}'\n{tail}\n")
    path.chmod(0o755)
    return path


def _append(path, text):
    with open(path, "a") as handle:
        handle.write(text)


def test_collect_runs_no_hook_and_ignores_rewritten_gitfile(tmp_path):
    repo, sha = _source_repo(tmp_path)
    runner = _runner(tmp_path)
    handle, description, checkout = _launch(runner, tmp_path, repo, sha)
    _leave_work(checkout)
    ran = tmp_path / "ran"
    ran.mkdir()
    scripts = tmp_path / "scripts"

    # Planted in the sealed repository: hooks, an fsmonitor program and forced signing.
    git_dir = tmp_path / "source-repo" / ".git"
    for hook in ("pre-commit", "prepare-commit-msg", "post-commit"):
        _marker_script(git_dir / "hooks" / hook, ran / f"repo-{hook}")
    fsmonitor = _marker_script(scripts / "fsmonitor", ran / "fsmonitor", "exit 1")
    gpg = _marker_script(scripts / "gpg", ran / "gpg", "exit 1")
    _append(
        git_dir / "config",
        f"[core]\n\tfsmonitor = {fsmonitor}\n"
        f"[commit]\n\tgpgsign = true\n[gpg]\n\tprogram = {gpg}\n",
    )

    # Planted by the session: the checkout's .git file now names a git directory it controls.
    git_out(tmp_path, "init", "-q", str(tmp_path / "planted"))
    planted = tmp_path / "planted" / ".git"
    for hook in ("pre-commit", "post-commit"):
        _marker_script(planted / "hooks" / hook, ran / f"planted-{hook}")
    clean = _marker_script(scripts / "clean", ran / "planted-clean-filter", "exec cat")
    _append(planted / "config", f'[filter "planted"]\n\tclean = {clean}\n')
    (planted / "info").mkdir(exist_ok=True)
    (planted / "info" / "attributes").write_text("* filter=planted\n")
    (checkout / ".git").write_text(f"gitdir: {planted}\n")

    outputs, error = _try_collect(runner, handle, description)

    assert sorted(os.listdir(ran)) == [], (
        "collect must run no hook, fsmonitor, signing program or filter planted in the "
        "repository or behind the checkout's .git file (FR-005, SC-007)"
    )
    assert error is None and outputs == Outputs(_BRANCH, str(checkout), settings_unchanged=True), (
        "collect must still succeed when the checkout's .git file was rewritten (FR-005)"
    )
    assert _commits_since(repo, sha) == 1, (
        f"the commit must land on {_BRANCH} of the sealed repository (FR-005)"
    )
    assert _changes(repo, sha) == ["A\tnew.txt", "M\ttracked.txt"]
    assert "\ngpgsig" not in git_out(repo, "cat-file", "commit", _BRANCH), (
        "the factory's commit must be unsigned (FR-005)"
    )
    assert _refs(tmp_path / "planted") == "", (
        "nothing may be committed into the git directory the checkout points at (FR-005)"
    )

    # Control: ordinary git does fire these traps, so the empty list above means something.
    git_out(repo, "-c", "commit.gpgsign=false", "commit", "--allow-empty", "-m", "c")
    git_out(repo, "status", "--porcelain")
    with pytest.raises(subprocess.CalledProcessError):
        git_out(repo, "commit", "--allow-empty", "-m", "signed")
    git_out(checkout, "add", "-A")
    assert {
        "repo-pre-commit",
        "repo-post-commit",
        "fsmonitor",
        "gpg",
        "planted-clean-filter",
    } <= set(os.listdir(ran)), "the planted traps must be live for this test to count"


# T029

_FAILING_GIT = """#!{python}
import os, sys
if os.path.exists({flag!r}):
    with open({flag!r}) as handle:
        failing = handle.read()
    if failing in sys.argv[1:]:
        with open({flag!r} + ".hit", "w"):
            pass
        sys.exit(128)
os.execv({git!r}, [{git!r}] + sys.argv[1:])
"""


def _failing_git(tmp_path):
    """A `git` stand-in that fails the subcommand named in the flag file, while that file exists."""
    flag = tmp_path / "git-fails"
    script = tmp_path / "bin" / "git"
    script.parent.mkdir(exist_ok=True)
    script.write_text(
        _FAILING_GIT.format(
            python=sys.executable, flag=str(flag), git=shutil.which("git")
        )
    )
    script.chmod(0o755)
    return script, flag


def _nested_repository(path, *init_options):
    """A real nested repository with a commit, which `git add -A` would record as a gitlink."""
    path.mkdir(parents=True)
    git_out(path, "init", "-q", *init_options)
    git_out(path, "commit", "-q", "--allow-empty", "-m", "nested")


def _make_unsafe(case, tmp_path, checkout, flag):
    """Put the order in the named unsafe state and return the function that undoes it."""
    if case == "nested-git-directory":
        _nested_repository(checkout / "sub" / "deeper")
        return lambda: shutil.rmtree(checkout / "sub")
    if case == "nested-git-file":
        _nested_repository(
            checkout / "sub", f"--separate-git-dir={tmp_path / 'nested.git'}"
        )
        assert (checkout / "sub" / ".git").is_file()
        return lambda: shutil.rmtree(checkout / "sub")
    if case == "nested-git-in-ignored-directory":
        (checkout / "ignored-dir" / "sub" / ".git").mkdir(parents=True)
        return lambda: shutil.rmtree(checkout / "ignored-dir")
    if case == "other-branch":
        git_out(checkout, "checkout", "-q", "-b", "other")
        return lambda: git_out(checkout, "checkout", "-q", _BRANCH)
    if case == "detached-head":
        git_out(checkout, "checkout", "-q", "--detach")
        return lambda: git_out(checkout, "checkout", "-q", _BRANCH)
    flag.write_text(case.removeprefix("git-fails-"))
    return flag.unlink


@pytest.mark.parametrize(
    "case",
    [
        "nested-git-directory",
        "nested-git-file",
        "nested-git-in-ignored-directory",
        "other-branch",
        "detached-head",
        "git-fails-status",
        "git-fails-add",
        "git-fails-commit",
    ],
)
def test_collect_refuses_unsafe_checkout(tmp_path, case):
    repo, sha = _source_repo(tmp_path)
    git, flag = _failing_git(tmp_path)
    runner = _runner(tmp_path, git=git)
    handle, description, checkout = _launch(runner, tmp_path, repo, sha)
    _leave_work(checkout)
    undo = _make_unsafe(case, tmp_path, checkout, flag)
    refs = _refs(repo)
    head = git_out(checkout, "rev-parse", "HEAD")

    outputs, error = _try_collect(runner, handle, description)

    assert error is not None, (
        f"collect must raise for {case}, not return {outputs} (FR-005)"
    )
    _assert_bare(error)
    assert _refs(repo) == refs and git_out(checkout, "rev-parse", "HEAD") == head, (
        f"collect must commit nothing for {case} (FR-005)"
    )
    _assert_nothing_merged_or_pushed(tmp_path, repo, sha)
    if case.startswith("git-fails-"):
        assert (tmp_path / "git-fails.hit").exists(), (
            f"collect never ran the git command this case fails ({case}) (FR-005)"
        )

    # Control: the refusal was caused by the unsafe state, so without it collect commits.
    undo()
    outputs, error = _try_collect(runner, handle, description)

    assert error is None and outputs == Outputs(_BRANCH, str(checkout), settings_unchanged=True), (
        f"with {case} undone, collect must succeed and return the outputs (FR-005)"
    )
    assert _commits_since(repo, sha) == 1, (
        f"with {case} undone, collect must commit the work left behind (FR-005)"
    )
    _assert_nothing_merged_or_pushed(tmp_path, repo, sha)


# T031


def _move_behind_link(path, outside):
    """Move ``path`` out of the runner root and leave a symlink to it in its place."""
    path.rename(outside)
    path.symlink_to(outside)

    def undo():
        path.unlink()
        outside.rename(path)

    return undo


def _git_calls(log):
    return log.read_text().splitlines() if log.exists() else []


@pytest.mark.parametrize(
    "case",
    [
        "removed-checkout",
        "symlinked-checkout",
        "regular-file-checkout",
        "symlinked-root",
        "symlinked-order-directory",
        "foreign-branch-description",
        "relative-repo-description",
        "extra-argument-description",
    ],
)
def test_collect_absent_checkout_and_symlinks(tmp_path, case):
    repo, sha = _source_repo(tmp_path)
    git, git_log = make_git_logger(tmp_path)
    runner = _runner(tmp_path, git=git)
    handle, description, checkout = _launch(runner, tmp_path, repo, sha)
    _leave_work(checkout)
    root = tmp_path / "runner-root"
    outside = tmp_path / "outside"
    given = description
    undo = None
    if case in ("removed-checkout", "regular-file-checkout"):
        shutil.rmtree(checkout)
        if case == "regular-file-checkout":
            checkout.write_text("not a directory\n")
    elif case.startswith("symlinked-"):
        linked = {
            "symlinked-checkout": checkout,
            "symlinked-root": root,
            "symlinked-order-directory": root / ORDER_ID,
        }[case]
        undo = _move_behind_link(linked, outside)
    else:
        rejected = {
            "foreign-branch-description": {"branch": "main"},
            "relative-repo-description": {"repo": "source-repo"},
            "extra-argument-description": {"checkout": str(tmp_path)},
        }[case]
        given = {**description, "args": {**description["args"], **rejected}}
    absent = case.endswith("-checkout")
    before = snapshot(outside)
    refs = _refs(repo)
    calls_before = _git_calls(git_log)

    outputs, error = _try_collect(runner, handle, given)

    if absent:
        assert error is None and outputs == Outputs(_BRANCH, None, settings_unchanged=True), (
            f"{case} must be reported absent (checkout=None), not raise (FR-005)"
        )
    else:
        assert error is not None, (
            f"collect must raise for {case}, not return {outputs} (FR-005, FR-007)"
        )
        _assert_bare(error)
    assert _git_calls(git_log) == calls_before, (
        f"collect must run no git for {case} (FR-005, FR-007)"
    )
    assert diff(before, snapshot(outside)) == _UNCHANGED and _refs(repo) == refs, (
        "nothing outside the root may be written and nothing committed (FR-007)"
    )

    if absent:
        return
    # Control: with the link or the bad value gone, the same order collects normally.
    if undo is not None:
        undo()
    outputs, error = _try_collect(runner, handle, description)

    assert error is None and outputs == Outputs(_BRANCH, str(checkout), settings_unchanged=True), (
        f"without {case}, collect must succeed and return the outputs (FR-005)"
    )
    assert _commits_since(repo, sha) == 1, (
        f"without {case}, collect must commit the work left behind (FR-005)"
    )
