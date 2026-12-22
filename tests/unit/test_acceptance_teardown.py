"""Acceptance teardown helper (spec FR-013; S4 findings rows 31-33).

FR-013: teardown "MUST stop every session it started with the stop method S4 records, assert 0
sessions remain for its order ids, and remove its worktrees; a teardown failure fails the run."
S4 rows 31-33: `claude stop <short id>` then `claude rm <short id>` (addressed by the short `id`,
never the uuid, row 26); `rm` leaves the worktree, so the order is stop, rm, `git worktree remove`,
`git branch -D`.

Seam pinned here for the GREEN task (T083), in `acceptance/teardown.py`::

    teardown(*, claude: str, order_ids: Sequence[str], root: str | PathLike, repo: str | PathLike)
        -> None

* `claude` is the executable path; the sessions to end are the ones `claude agents --json --all`
  lists with name `factory/<order_id>` for each order id; the worktree is `<root>/<order_id>/work`
  and the branch `factory/<order_id>` (the runner layout, plan.md).
* returns None when every session is stopped, removed, the worktree and branch are gone and the
  listing shows 0 sessions for the order ids; raises (any exception) when `stop` fails.

The stand-in `claude` gains `stop <id>` and `rm <id>` verbs (T083): `rm` drops the session from the
listing; both record their argv in the call log.
"""

import importlib
import json
import os
import shutil
import stat
import subprocess

import pytest

from tests.integration._claude_local_helpers import (
    ORDER_ID,
    branch_names,
    calls,
    git_out,
    launch_description,
    make_repo,
    make_runner,
    make_wrapper,
)

SECOND_ORDER_ID = "ord-0002"


def _teardown_fn():
    try:
        module = importlib.import_module("acceptance.teardown")
    except ImportError:
        pytest.fail("acceptance/teardown.py must exist and define teardown() (FR-013)")
    fn = getattr(module, "teardown", None)
    assert fn is not None, "acceptance.teardown must define teardown() (FR-013)"
    return fn


def _listing(claude, repo):
    out = subprocess.run(
        [str(claude), "agents", "--json", "--all"],
        capture_output=True,
        text=True,
        check=True,
        cwd=repo,
    ).stdout
    return json.loads(out)


def _launch_two(tmp_path, claude):
    repo, sha = make_repo(tmp_path)
    runner = make_runner(tmp_path, claude, {"PATH": os.environ["PATH"]})
    handles = {
        oid: runner.launch(oid, launch_description(repo, sha, order_id=oid))
        for oid in (ORDER_ID, SECOND_ORDER_ID)
    }
    return repo, tmp_path / "runner-root", handles


def _verbs(log):
    """(verb, id) for every recorded stop or rm call."""
    return [
        (c["argv"][0], c["argv"][1:])
        for c in calls(log)
        if c["argv"] and c["argv"][0] in ("stop", "rm")
    ]


def test_teardown_stops_removes_and_asserts_zero_remain(tmp_path):
    claude, log, _ = make_wrapper(tmp_path)
    repo, root, handles = _launch_two(tmp_path, claude)
    assert len(_listing(claude, repo)) == 2, "precondition: two sessions are listed"
    assert branch_names(repo) == sorted(
        ["main", f"factory/{ORDER_ID}", f"factory/{SECOND_ORDER_ID}"]
    ), "precondition: both order branches exist"

    teardown = _teardown_fn()
    teardown(
        claude=str(claude),
        order_ids=[ORDER_ID, SECOND_ORDER_ID],
        root=root,
        repo=repo,
    )

    verbs = _verbs(log)
    for oid, handle in handles.items():
        stops = [i for i, v in enumerate(verbs) if v == ("stop", [handle])]
        rms = [i for i, v in enumerate(verbs) if v == ("rm", [handle])]
        assert stops, (
            f"claude stop <short id> must be called for {oid} ({handle}) (S4 row 31)"
        )
        assert len(rms) == 1, (
            f"claude rm <short id> must be called exactly once for {oid} ({handle}) (S4 row 32)"
        )
        assert max(stops) < rms[0], (
            f"every stop of {handle} must precede its rm (S4 rows 31-33)"
        )

    assert _listing(claude, repo) == [], (
        "0 sessions must remain listed for the order ids after teardown (FR-013, S4 row 32)"
    )
    for oid in (ORDER_ID, SECOND_ORDER_ID):
        assert not (root / oid / "work").exists(), (
            f"the worktree of {oid} must be removed (S4 row 33)"
        )
        assert f"{root / oid / 'work'}" not in git_out(
            repo, "worktree", "list", "--porcelain"
        ), f"git must no longer list the worktree of {oid} (S4 row 33)"
    assert branch_names(repo) == ["main"], (
        "the factory/<order id> branches must be deleted (git branch -D, S4 row 33)"
    )


def test_failing_stop_makes_teardown_raise(tmp_path):
    inner, _log, _ = make_wrapper(tmp_path)
    stop_log = tmp_path / "stop-calls.txt"
    failing = tmp_path / "bin" / "claude-stop-fails"
    failing.write_text(
        f'#!/bin/sh\nif [ "$1" = "stop" ]; then echo "$@" >> "{stop_log}"; '
        'echo "stop failed" >&2; exit 1; fi\n'
        f'exec "{inner}" "$@"\n'
    )
    failing.chmod(failing.stat().st_mode | stat.S_IXUSR)
    repo, root, handles = _launch_two(tmp_path, inner)

    teardown = _teardown_fn()
    with pytest.raises(Exception) as excinfo:
        teardown(
            claude=str(failing),
            order_ids=[ORDER_ID, SECOND_ORDER_ID],
            root=root,
            repo=repo,
        )
    assert not issubclass(
        excinfo.type, (TypeError, AttributeError, NotImplementedError)
    ), (
        f"teardown must raise because `claude stop` failed, not {excinfo.type.__name__} "
        "from a signature mismatch or stub body (FR-013)"
    )
    stopped = stop_log.read_text().splitlines() if stop_log.exists() else []
    assert stopped and stopped[0].split() in (
        [["stop", h] for h in handles.values()]
    ), (
        f"`claude stop <short id>` must have been invoked for a started session, got {stopped}"
    )
    assert len(_listing(inner, repo)) == 2, (
        "sessions whose stop failed must not be reported as removed (FR-013)"
    )


def _release(claude, repo, root, order_id, handle):
    """What the factory's own teardown leaves behind: no session and no checkout, the branch kept."""
    for verb in ("stop", "rm"):
        subprocess.run([str(claude), verb, handle], cwd=repo, check=True)
    git_out(repo, "worktree", "remove", "--force", str(root / order_id / "work"))


def test_teardown_tolerates_a_released_order(tmp_path):
    """005 FR-018: the acceptance run cleans up after orders the factory already tore down, and a
    missing checkout never hides a session that is still listed."""
    claude, _log, _ = make_wrapper(tmp_path)
    repo, root, handles = _launch_two(tmp_path, claude)
    _release(claude, repo, root, ORDER_ID, handles[ORDER_ID])
    assert not (root / ORDER_ID / "work").exists(), "precondition: checkout removed"
    assert [s["id"] for s in _listing(claude, repo)] == [handles[SECOND_ORDER_ID]], (
        "precondition: only the second order's session is still listed"
    )

    teardown = _teardown_fn()
    try:
        teardown(
            claude=str(claude),
            order_ids=[ORDER_ID, SECOND_ORDER_ID],
            root=root,
            repo=repo,
        )
    except RuntimeError as exc:
        pytest.fail(
            "teardown must succeed when an order's checkout and session were already "
            f"removed (FR-018), but raised: {exc}"
        )

    assert _listing(claude, repo) == [], "the unreleased order's session must be ended"
    assert not (root / SECOND_ORDER_ID / "work").exists(), (
        "the unreleased order's checkout must be removed"
    )
    assert branch_names(repo) == ["main"], (
        "both order branches must be deleted, the released order's included"
    )

    # A released checkout whose session is still listed (`rm` exits 0 but does nothing) must raise.
    remaining = tmp_path / "session-remains"
    remaining.mkdir()
    inner, _log, _ = make_wrapper(remaining)
    stubborn = remaining / "bin" / "claude-rm-does-nothing"
    stubborn.write_text(
        f'#!/bin/sh\nif [ "$1" = "rm" ]; then exit 0; fi\nexec "{inner}" "$@"\n'
    )
    stubborn.chmod(stubborn.stat().st_mode | stat.S_IXUSR)
    repo, root, handles = _launch_two(remaining, inner)
    git_out(repo, "worktree", "remove", "--force", str(root / ORDER_ID / "work"))

    teardown = _teardown_fn()
    with pytest.raises(RuntimeError) as excinfo:
        teardown(claude=str(stubborn), order_ids=[ORDER_ID], root=root, repo=repo)
    assert handles[ORDER_ID] in str(excinfo.value), (
        f"the error must name the session that remains, got: {excinfo.value}"
    )


def _log_git(tmp_path, monkeypatch):
    """Put a `git` on PATH that records each argv and then runs the real git; return the log."""
    log = tmp_path / "git-calls.txt"
    shim_dir = tmp_path / "git-shim"
    shim_dir.mkdir()
    shim = shim_dir / "git"
    shim.write_text(
        f'#!/bin/sh\necho "$*" >> "{log}"\nexec "{shutil.which("git")}" "$@"\n'
    )
    shim.chmod(0o755)
    monkeypatch.setenv("PATH", f"{shim_dir}{os.pathsep}{os.environ['PATH']}")
    return log


def test_absent_branch_is_skipped(tmp_path, monkeypatch):
    """004 FR-013 (teardown is part of the acceptance test; a teardown failure fails the run).

    Cleaning up an order whose launch failed (no session, checkout or branch) is not a teardown error, so it cannot fail the acceptance run; the other order is still cleaned up."""
    claude, _log, _ = make_wrapper(tmp_path)
    repo, sha = make_repo(tmp_path)
    runner = make_runner(tmp_path, claude, {"PATH": os.environ["PATH"]})
    runner.launch(
        SECOND_ORDER_ID, launch_description(repo, sha, order_id=SECOND_ORDER_ID)
    )
    root = tmp_path / "runner-root"
    assert branch_names(repo) == sorted(["main", f"factory/{SECOND_ORDER_ID}"]), (
        f"precondition: only the launched order has a branch; {ORDER_ID} never had one"
    )
    teardown = _teardown_fn()
    git_log = _log_git(tmp_path, monkeypatch)

    try:
        teardown(
            claude=str(claude),
            order_ids=[ORDER_ID, SECOND_ORDER_ID],
            root=root,
            repo=repo,
        )
    except RuntimeError as exc:
        pytest.fail(
            "teardown must raise nothing for an order whose factory/<id> branch was never "
            f"created (004 FR-013), but raised: {exc}"
        )

    ran = git_log.read_text().splitlines()
    assert ran, "precondition: teardown's git calls are recorded"
    deletions = [
        line
        for line in ran
        if line.split()[:1] == ["branch"]
        and f"factory/{ORDER_ID}" in line.split()
        and {"-D", "-d", "--delete"} & set(line.split())
    ]
    assert deletions == [], (
        f"no `git branch -D` may run for the branch that never existed; ran {deletions}"
    )
    assert branch_names(repo) == ["main"], (
        "the existing order branch must still be deleted"
    )


def test_failed_branch_listing_is_raised_and_the_delete_still_runs(tmp_path, monkeypatch):
    """004 FR-013: a failed listing is a teardown failure, never read as "no such branch"."""
    claude, _log, _ = make_wrapper(tmp_path)
    repo, sha = make_repo(tmp_path)
    runner = make_runner(tmp_path, claude, {"PATH": os.environ["PATH"]})
    runner.launch(ORDER_ID, launch_description(repo, sha, order_id=ORDER_ID))
    teardown = _teardown_fn()
    module = importlib.import_module("acceptance.teardown")
    real_run = module._run

    def failing_listing(argv, *args, **kwargs):
        if list(argv[:2]) == ["git", "for-each-ref"]:
            raise subprocess.CalledProcessError(128, argv)
        return real_run(argv, *args, **kwargs)

    monkeypatch.setattr(module, "_run", failing_listing)
    with pytest.raises(RuntimeError, match=f"branch of {ORDER_ID}"):
        teardown(
            claude=str(claude),
            order_ids=[ORDER_ID],
            root=tmp_path / "runner-root",
            repo=repo,
        )
    assert branch_names(repo) == ["main"], "the delete must still be attempted"
