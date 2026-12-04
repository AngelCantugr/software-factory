"""Teardown for the acceptance run (spec FR-013; S4 findings rows 31-33).

Stops and removes every session the run started (addressed by the short ``id``), removes each order's
worktree and branch, and asserts the listing shows none of the orders' sessions. Best effort: every step
is attempted for every order id, the errors are collected and raised together at the end.
"""

import json
import subprocess
from collections.abc import Sequence
from os import PathLike
from pathlib import Path


def _run(argv: Sequence[str], cwd: str | PathLike[str]) -> str:
    return subprocess.run(
        list(argv), cwd=cwd, check=True, capture_output=True, text=True
    ).stdout


def _session_ids(claude: str, names: set[str], repo: str | PathLike[str]) -> list[str]:
    listing = json.loads(_run([claude, "agents", "--json", "--all"], repo))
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


def teardown(
    *,
    claude: str,
    order_ids: Sequence[str],
    root: str | PathLike[str],
    repo: str | PathLike[str],
) -> None:
    """Raise one error after attempting everything when any step failed or a session remains."""
    for oid in order_ids:
        _check_order_id(oid)
    worktrees = {oid: _worktree(root, oid) for oid in order_ids}
    names = {f"factory/{oid}" for oid in order_ids}
    errors: list[str] = []

    def attempt(argv: Sequence[str]) -> None:
        try:
            _run(argv, repo)
        except (OSError, subprocess.CalledProcessError) as exc:
            errors.append(f"{' '.join(argv[:2])}: {exc}")

    try:
        ids = _session_ids(claude, names, repo)
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        ids = []
        errors.append(f"initial listing: {exc}")
    for session_id in ids:
        try:
            _run([claude, "stop", session_id], repo)
        except (OSError, subprocess.CalledProcessError) as exc:
            errors.append(f"stop {session_id}: {exc}")
        else:
            attempt([claude, "rm", session_id])
    for oid in order_ids:
        attempt(["git", "worktree", "remove", "--force", str(worktrees[oid])])
        attempt(["git", "branch", "-D", f"factory/{oid}"])
    try:
        remaining = _session_ids(claude, names, repo)
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        errors.append(f"final listing: {exc}")
    else:
        if remaining:
            errors.append(f"sessions remain after teardown: {remaining}")
    if errors:
        raise RuntimeError("; ".join(errors))
