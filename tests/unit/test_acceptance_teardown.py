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
import stat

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
    import subprocess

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
