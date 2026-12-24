"""Pure decision: a predicate and facts become check rows and an outcome (006)."""

import re
import shlex
from typing import Any, Literal

from software_factory import scope
from software_factory.verifier import CommandResult, Verifier

# A skipped check does not block delivery; one the core could not evaluate does.
_BLOCKING_OUTCOMES = frozenset({"fail", "not_evaluated"})
# Stricter than `int()`, which would also take "1_000", " 1 " and "+1".
_INTEGER = re.compile(r"-?[0-9]+")
# 008 FR-012: a session chooses how many paths offend and how long their names are.
_MAX_SCOPE_ROWS = 100
_MAX_REF_BYTES = 200


def evaluate(
    predicate: dict[str, Any],
    branch: str,
    repo: str,
    base_sha: str,
    verifier: Verifier,
    budget: Any,
    outputs: Any = None,
) -> dict[str, Any]:
    """Judge `predicate` against the repository facts of `branch`.

    Returns `head_sha` (None if the branch does not resolve), `outcome` (`delivered` or
    `partial`) and `checks`, one dict per `verification_checks` row.
    """
    head_sha, branch_verdict = _check_branch(predicate, branch, repo, verifier)
    branch_failed = branch_verdict["outcome"] == "fail"

    commits_verdict = (
        _verdict("not_evaluated", "branch_failed")
        if branch_failed
        else _check_commits(predicate, repo, base_sha, head_sha, verifier)
    )
    commands = _parse_commands(predicate)
    # Judged before any command: they run session-written code that can reach the objects
    # this reads. Its rows are still stored last.
    scope_rows = (
        [(None, _verdict("not_evaluated", "branch_failed"))]
        if branch_failed
        else _check_scope(predicate, commands, repo, base_sha, head_sha, verifier)
    )
    # A run with no work must not be able to pass a command that proves nothing.
    verify_blocker = None
    if branch_failed:
        verify_blocker = "branch_failed"
    elif commits_verdict["outcome"] != "pass":
        verify_blocker = "commits_failed"
    verify_verdicts = iter(
        _check_verify(commands, repo, head_sha, verifier, budget, verify_blocker)
    )

    checks = []
    for seq, (kind, ref) in enumerate(_kinds_and_refs(predicate), start=1):
        if kind == "branch":
            verdict = branch_verdict
        elif kind == "commits":
            verdict = commits_verdict
        elif kind == "verify":
            verdict = next(verify_verdicts)
        elif kind == "pr":  # decided by the predicate alone, so no branch needed
            verdict = _check_pr(predicate)
        elif branch_failed:
            verdict = _verdict("not_evaluated", "branch_failed")
        elif kind == "task":
            verdict = _check_task(predicate, ref, repo, head_sha, verifier)
        else:
            verdict = _check_report(predicate, repo, head_sha, verifier)
        checks.append(_check_row(seq, kind, ref, verdict))
    settings_unchanged = getattr(outputs, "settings_unchanged", None)
    if settings_unchanged is not None:
        verdict = (
            _verdict("pass")
            if settings_unchanged
            else _verdict("fail", "SETTINGS_CHANGED")
        )
        checks.append(_check_row(len(checks) + 1, "settings", None, verdict))
    for ref, verdict in scope_rows:
        checks.append(_check_row(len(checks) + 1, "scope", ref, verdict))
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

    wanted = predicate.get("branch")
    if not _is_filled_string(wanted):
        return head_sha, _verdict("fail", "invalid_predicate")
    if branch != wanted:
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
    needed = predicate.get("min_commits_past_base")
    # `type`, not `isinstance`: `True` is an `int` and would pass as a minimum of 1.
    if type(needed) is not int or needed < 0:
        return _verdict("fail", "invalid_predicate")
    try:
        # Ancestry first: past a rewritten history the count means nothing.
        if not verifier.is_ancestor(repo, base_sha, head_sha):
            return _verdict("fail", "base_not_ancestor")
        found = verifier.count_commits(repo, base_sha, head_sha)
        if found < needed:
            return _verdict("fail", "too_few_commits", found=found, needed=needed)
        return _verdict("pass")
    except Exception:  # an error inside a check is that check's failure, never a raise
        return _verdict("fail", "check_error")


def _parse_commands(predicate: dict[str, Any]) -> list[tuple[list[str], int] | None]:
    """The `verify` entries, parsed once for both the `verify` rows and the `scope` rules."""
    entries = predicate.get("verify")
    if not isinstance(entries, list):
        entries = [None]  # the single row of a part that is not a list
    return [_parse_command(entry) for entry in entries]


def _check_verify(
    commands: list[tuple[list[str], int] | None],
    repo: str,
    head_sha: str | None,
    verifier: Verifier,
    budget: Any,
    blocker: str | None,
) -> list[dict[str, Any]]:
    """The verdicts of the `verify` rows, in row order; runs commands only with no `blocker`.

    A raise from `run_commands` is deliberately not caught: it means the checkout could not be
    made, and the caller must store nothing.
    """
    if blocker:
        return [_verdict("not_evaluated", blocker) for _ in commands]

    argvs = [command[0] for command in commands if command]
    results = []
    if argvs:
        toolchain_dirs = getattr(budget, "toolchain_dirs", ())
        # Named only when there are any, so that the port's default stands otherwise.
        options = {"toolchain_dirs": toolchain_dirs} if toolchain_dirs else {}
        results = verifier.run_commands(
            repo,
            head_sha,
            budget.order_id,
            budget.token,
            argvs,
            budget.limits,
            budget.seconds_left,
            budget.on_group,
            **options,
        )
    remaining = iter(results)
    return [
        _judge_command(command[1], next(remaining))
        if command
        else _verdict("fail", "invalid_predicate")
        for command in commands
    ]


def _parse_command(entry: Any) -> tuple[list[str], int] | None:
    """The argv and expected exit code of a `verify` entry, None if it is malformed."""
    if not isinstance(entry, dict):
        return None
    cmd, expect = entry.get("cmd"), entry.get("expect")
    if not isinstance(cmd, str) or not isinstance(expect, str):
        return None
    if not _INTEGER.fullmatch(expect):
        return None
    try:
        argv = shlex.split(cmd)  # no shell ever sees the string
        expected_code = int(expect)  # raises on more digits than Python will convert
    except ValueError:
        return None
    return (argv, expected_code) if argv else None


def _judge_command(expected_code: int, result: CommandResult) -> dict[str, Any]:
    if result.state != "ran":
        # `timed_out` and `not_started` are also the stored reasons.
        verdict = _verdict("fail", result.state)
    elif result.exit_code != expected_code:
        verdict = _verdict("fail", "wrong_exit_code")
    else:
        verdict = _verdict("pass")
    return {**verdict, "exit_code": result.exit_code, "duration_ms": result.duration_ms}


def _file_kind(
    repo: str, head_sha: str, path: str, verifier: Verifier
) -> Literal["file", "absent", "unsafe"]:
    """What `path` is at the head commit; a path that could leave the checkout is "unsafe".

    The path comes from the predicate, so it is refused here, before the port sees it.
    """
    if "\0" in path or "\\" in path or path.startswith("/") or ".." in path.split("/"):
        return "unsafe"
    return verifier.file_kind(repo, head_sha, path)


def _check_scope(
    predicate: dict[str, Any],
    commands: list[tuple[list[str], int] | None],
    repo: str,
    base_sha: str,
    head_sha: str,
    verifier: Verifier,
) -> list[tuple[str | None, dict[str, Any]]]:
    """The `ref` and verdict of each `scope` row of a branch that passed its check (008)."""
    allow_paths = predicate.get("allow_paths", [])
    if scope.allow_paths_problem(allow_paths):
        return [(None, _verdict("fail", "invalid_predicate"))]
    try:
        # Asked again here: the `commits` row may have stopped before asking.
        if not verifier.is_ancestor(repo, base_sha, head_sha):
            return [(None, _verdict("not_evaluated", "commits_failed"))]
        changes = verifier.changes(repo, base_sha, head_sha)
        argvs = [
            [argument.removeprefix("./") for argument in command[0]]
            for command in commands
            if command
        ]
        # Only a changed path can offend, so no other argument is looked up at base. One
        # that matches a path git listed cannot leave the tree, so it goes to the port as is.
        changed = {scope.checkout_name(change.path) for change in changes}
        named = {
            argument
            for argv in argvs
            for argument in argv
            if scope.checkout_name(argument) in changed
        }
        existing = {
            argument
            for argument in named
            if verifier.file_kind(repo, base_sha, argument) != "absent"
        }
        colliding = scope.colliding_paths(
            changes, verifier.tree_paths(repo, head_sha)
        )
        offences = scope.offences(changes, argvs, existing, allow_paths, colliding)
    except Exception:  # an error inside a check is that check's failure, never a raise
        return [(None, _verdict("fail", "check_error"))]
    if not offences:
        return [(None, _verdict("pass"))]
    return [
        (
            scope.escape(path)[:_MAX_REF_BYTES],  # escaped text is ASCII
            _verdict("fail", reason, found=len(offences)),
        )
        for path, reason in offences[:_MAX_SCOPE_ROWS]
    ]


def _check_task(
    predicate: dict[str, Any],
    task_id: Any,
    repo: str,
    head_sha: str,
    verifier: Verifier,
) -> dict[str, Any]:
    """Judge a `T012` or `<path>:T012` id against the task lines that carry it."""
    # A `task_id` that is not a string includes the None row of a non-list `tasks`.
    if not isinstance(task_id, str) or predicate["tasks"].count(task_id) > 1:
        return _verdict("fail", "invalid_predicate")
    try:
        path, separator, token = task_id.rpartition(":")
        # An empty token would match any line with a blank where the id goes.
        if not token:
            return _verdict("fail", "invalid_predicate")
        if not separator:
            path = "tasks.md"
        kind = _file_kind(repo, head_sha, path, verifier)
        if kind == "unsafe":
            return _verdict("fail", "unsafe_path")
        if kind == "absent":
            return _verdict("fail", "task_file_absent")
        task_line = re.compile(rf"\s*- \[([^]]*)\] {re.escape(token)}(?![\w-])")
        lines = verifier.read_file(repo, head_sha, path).splitlines()
        marks = [match[1] for line in lines if (match := task_line.match(line))]
        if not marks:
            return _verdict("fail", "task_absent")
        if any(mark not in ("x", "X") for mark in marks):
            return _verdict("fail", "task_unchecked")
        return _verdict("pass")
    except Exception:  # an error inside a check is that check's failure, never a raise
        return _verdict("fail", "check_error")


def _check_report(
    predicate: dict[str, Any], repo: str, head_sha: str, verifier: Verifier
) -> dict[str, Any]:
    path = predicate.get("report_path")
    if not _is_filled_string(path):
        return _verdict("fail", "invalid_predicate")
    try:
        kind = _file_kind(repo, head_sha, path, verifier)
        if kind == "unsafe":
            return _verdict("fail", "unsafe_path")
        if kind == "absent":
            return _verdict("fail", "report_missing")
        if verifier.file_size(repo, head_sha, path) == 0:
            return _verdict("fail", "report_empty")
        return _verdict("pass")
    except Exception:  # an error inside a check is that check's failure, never a raise
        return _verdict("fail", "check_error")


def _check_pr(predicate: dict[str, Any]) -> dict[str, Any]:
    """No git host exists yet, so a pull request is never confirmed."""
    wanted = predicate.get("pr")
    if wanted == "optional":
        return _verdict("skipped", "pr_optional")
    if wanted == "required":
        return _verdict("not_evaluated", "no_git_host")
    return _verdict("fail", "invalid_predicate")


def _is_filled_string(value: Any) -> bool:
    return isinstance(value, str) and value != ""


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
