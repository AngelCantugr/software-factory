"""Teardown for the acceptance run (spec FR-013; S4 findings rows 31-33).

Stops and removes every session the run started (addressed by the short ``id``), removes each order's
worktree and branch, and asserts the listing shows none of the orders' sessions. A session or checkout
that is already gone, as after the factory's own teardown, is not an error (005 FR-018), nor is a
branch that was never created. Best effort:
every step is attempted for every order id, the errors are collected and raised together at the end.
"""

import json
import os
import subprocess
from collections.abc import Mapping, Sequence
from os import PathLike
from pathlib import Path


def _run(
    argv: Sequence[str],
    cwd: str | PathLike[str],
    env: Mapping[str, str] | None = None,
) -> str:
    return subprocess.run(
        list(argv),
        cwd=cwd,
        env=None if env is None else dict(env),
        check=True,
        capture_output=True,
        text=True,
    ).stdout


def _session_ids(
    claude: str,
    names: set[str],
    repo: str | PathLike[str],
    env: Mapping[str, str] | None = None,
) -> list[str]:
    listing = json.loads(_run([claude, "agents", "--json", "--all"], repo, env))
    try:
        return [s["id"] for s in listing if s.get("name") in names]
    except (AttributeError, KeyError, TypeError) as exc:
        raise ValueError("malformed session listing") from exc


def _check_order_id(order_id: str) -> None:
    if (
        not order_id
        or "/" in order_id
        or "\\" in order_id
        or "\0" in order_id
        or order_id.startswith(("-", "."))
        or ".." in order_id
    ):
        raise ValueError("invalid order id")


def _worktree(root: str | PathLike[str], order_id: str) -> Path:
    base = Path(root).resolve()
    worktree = (base / order_id / "work").resolve()
    if not worktree.is_relative_to(base):
        raise ValueError("worktree path escapes the runner root")
    return worktree


def _checkout_is_gone(worktree: Path, repo: str | PathLike[str]) -> bool:
    """True only when nothing is on disk and git no longer registers the worktree."""
    try:
        os.lstat(worktree)  # unlike exists(), a path that cannot be inspected raises
    except FileNotFoundError:
        listing = _run(["git", "worktree", "list", "--porcelain", "-z"], repo)
        return f"worktree {worktree}" not in listing.split("\0")
    return False


def _branch_exists(branch: str, repo: str | PathLike[str]) -> bool:
    ref = f"refs/heads/{branch}"
    return ref in _run(["git", "for-each-ref", "--format=%(refname)", ref], repo).splitlines()


def teardown(
    *,
    claude: str,
    order_ids: Sequence[str],
    root: str | PathLike[str],
    repo: str | PathLike[str],
    env: Mapping[str, str] | None = None,
) -> None:
    """Raise one error after attempting everything when any step failed or a session remains.

    ``env`` is the environment of every ``claude`` call: the acceptance run passes the runner's, with
    ``HOME`` the runner home, so the sessions the runner started are the ones listed and removed.
    """
    for oid in order_ids:
        _check_order_id(oid)
    worktrees = {oid: _worktree(root, oid) for oid in order_ids}
    names = {f"factory/{oid}" for oid in order_ids}
    errors: list[str] = []

    def attempt(argv: Sequence[str]) -> None:
        try:
            _run(argv, repo, env if argv[0] == claude else None)
        except (OSError, subprocess.CalledProcessError) as exc:
            errors.append(f"{' '.join(argv[:2])}: {exc}")

    try:
        ids = _session_ids(claude, names, repo, env)
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        ids = []
        errors.append(f"initial listing: {exc}")
    for session_id in ids:
        try:
            _run([claude, "stop", session_id], repo, env)
        except (OSError, subprocess.CalledProcessError) as exc:
            errors.append(f"stop {session_id}: {exc}")
        else:
            attempt([claude, "rm", session_id])
    for oid in order_ids:
        try:
            gone = _checkout_is_gone(worktrees[oid], repo)
        except (OSError, subprocess.CalledProcessError) as exc:
            gone = False
            errors.append(f"checkout of {oid}: {exc}")
        if not gone:
            attempt(["git", "worktree", "remove", "--force", str(worktrees[oid])])
        branch = f"factory/{oid}"
        try:
            exists = _branch_exists(branch, repo)
        except (OSError, subprocess.CalledProcessError) as exc:
            exists = True
            errors.append(f"branch of {oid}: {exc}")
        if exists:
            attempt(["git", "branch", "-D", branch])
    try:
        remaining = _session_ids(claude, names, repo, env)
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        errors.append(f"final listing: {exc}")
    else:
        if remaining:
            errors.append(f"sessions remain after teardown: {remaining}")
    if errors:
        raise RuntimeError("; ".join(errors))
