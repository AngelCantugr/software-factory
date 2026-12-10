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
    head_sha, branch_verdict = _check_branch(predicate, branch, repo, verifier)
    branch_failed = branch_verdict["outcome"] == "fail"

    checks = []
    for seq, (kind, ref) in enumerate(_kinds_and_refs(predicate), start=1):
        if kind == "branch":
            verdict = branch_verdict
        elif branch_failed and kind != "pr":
            verdict = _verdict("not_evaluated", "branch_failed")
        elif kind == "commits":
            verdict = _check_commits(predicate, repo, base_sha, head_sha, verifier)
        else:
            # Conservative stub: until a kind has its own check it fails, so nothing is
            # delivered on evidence nobody looked at.
            verdict = _verdict("fail", "check_error")
        checks.append(_check_row(seq, kind, ref, verdict))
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


def _check_branch(
    predicate: dict[str, Any], branch: str, repo: str, verifier: Verifier
) -> tuple[str | None, dict[str, Any]]:
    """The head commit of the collected branch, and the verdict of the `branch` row."""
    try:
        head_sha = verifier.head(repo, branch)
    except Exception:  # the port may raise anything, and none of its text is kept
        # A read that failed says nothing about whether the branch exists.
        return None, _verdict("fail", "check_error")

    if branch != predicate.get("branch"):
        return head_sha, _verdict("fail", "branch_mismatch")
    if head_sha is None:
        return head_sha, _verdict("fail", "branch_missing")
    return head_sha, _verdict("pass")


def _check_commits(
    predicate: dict[str, Any],
    repo: str,
    base_sha: str,
    head_sha: str,
    verifier: Verifier,
) -> dict[str, Any]:
    try:
        # Ancestry first: past a rewritten history the count means nothing.
        if not verifier.is_ancestor(repo, base_sha, head_sha):
            return _verdict("fail", "base_not_ancestor")
        found = verifier.count_commits(repo, base_sha, head_sha)
        needed = predicate.get("min_commits_past_base")
        if found < needed:
            return _verdict("fail", "too_few_commits", found=found, needed=needed)
        return _verdict("pass")
    except Exception:  # an error inside a check is that check's failure, never a raise
        return _verdict("fail", "check_error")


def _verdict(
    outcome: str,
    reason: str | None = None,
    found: int | None = None,
    needed: int | None = None,
) -> dict[str, Any]:
    return {"outcome": outcome, "reason": reason, "found": found, "needed": needed}


def _check_row(
    seq: int, kind: str, ref: str | None, verdict: dict[str, Any]
) -> dict[str, Any]:
    return {
        "seq": seq,
        "kind": kind,
        "ref": ref,
        "exit_code": None,
        "duration_ms": None,
        **verdict,
    }
