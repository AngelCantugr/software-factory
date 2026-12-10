"""Pure decision: a predicate and facts become check rows and an outcome (006)."""

from typing import Any

from software_factory.verifier import Verifier

# A skipped check does not block delivery; one the core could not evaluate does.
_BLOCKING_OUTCOMES = frozenset({"fail", "not_evaluated"})


def evaluate(
    predicate: dict[str, Any],
    branch: str,
    repo: str,
    base_sha: str,
    verifier: Verifier,
    budget: Any,
) -> dict[str, Any]:
    """Judge `predicate` against the repository facts of `branch`.

    Returns `head_sha` (None if the branch does not resolve), `outcome` (`delivered` or
    `partial`) and `checks`, one dict per `verification_checks` row.
    """
    try:
        head_sha = verifier.head(repo, branch)
    except Exception:  # the port may raise anything, and none of its text is kept
        head_sha = None

    checks = [
        _check_row(seq, kind, ref)
        for seq, (kind, ref) in enumerate(_kinds_and_refs(predicate), start=1)
    ]
    blocked = any(check["outcome"] in _BLOCKING_OUTCOMES for check in checks)
    return {
        "head_sha": head_sha,
        "outcome": "partial" if blocked else "delivered",
        "checks": checks,
    }


def _kinds_and_refs(predicate: dict[str, Any]) -> list[tuple[str, str | None]]:
    """The rows a predicate calls for, in order.

    A `verify` or `tasks` part that is not a list still gets one row, so it cannot vanish
    from the verdict.
    """
    verify = predicate.get("verify")
    tasks = predicate.get("tasks")
    verify_refs = (
        [str(i) for i in range(len(verify))] if isinstance(verify, list) else [None]
    )
    task_refs = tasks if isinstance(tasks, list) else [None]
    return [
        ("branch", None),
        ("commits", None),
        *(("verify", ref) for ref in verify_refs),
        *(("task", ref) for ref in task_refs),
        ("report", None),
        ("pr", None),
    ]


def _check_row(seq: int, kind: str, ref: str | None) -> dict[str, Any]:
    # Conservative stub: until a kind has its own check it fails, so nothing is delivered
    # on evidence nobody looked at.
    return {
        "seq": seq,
        "kind": kind,
        "ref": ref,
        "outcome": "fail",
        "reason": "check_error",
        "exit_code": None,
        "duration_ms": None,
        "found": None,
        "needed": None,
    }
