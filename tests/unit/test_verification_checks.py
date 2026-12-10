"""The decision function `evaluate` run on the fake port: no git, no subprocess.

Calling convention these tests pin, beyond the signature
`evaluate(predicate, branch, repo, base_sha, verifier, budget)`:

- `budget` carries what `Verifier.run_commands` needs and the other arguments do not:
  `order_id`, `token`, `limits`, `seconds_left` and `on_group`.
- the result is a dict with `head_sha`, `outcome` and `checks`, the fields of the store's
  `verification` argument; each check is a dict keyed by the `verification_checks` columns.
"""

import random
from types import SimpleNamespace

import software_factory.verification_checks as checks
from software_factory.verifier import CommandResult, VerifyLimits
from tests.fakes.verifier import FakeVerifier

SWEEP_SEED = 6006
SWEEP_SIZE = 300

BRANCH = "factory/x"
HEAD = "a" * 40
BASE = "b" * 40

# Copied from data-model.md "Closed sets", not from the code under test.
CHECK_OUTCOMES = {"pass", "fail", "skipped", "not_evaluated"}
REASONS = {
    "branch_mismatch",
    "branch_missing",
    "too_few_commits",
    "base_not_ancestor",
    "wrong_exit_code",
    "timed_out",
    "not_started",
    "invalid_predicate",
    "task_absent",
    "task_unchecked",
    "task_file_absent",
    "report_missing",
    "report_empty",
    "unsafe_path",
    "check_error",
    "branch_failed",
    "commits_failed",
    "no_git_host",
    "pr_optional",
}

_MISSING = object()


def _usually(rng, clean, good, *others):
    """`good` for a clean case; otherwise mostly `good`, sometimes one of `others`."""
    if clean or rng.random() < 0.7:
        return good
    return rng.choice(others)


def _verify_entry(rng, clean):
    good = {"cmd": "pytest -q", "expect": "0"}
    return _usually(
        rng,
        clean,
        good,
        {"cmd": "", "expect": "0"},
        {"cmd": "echo 'unbalanced", "expect": "0"},
        {"cmd": "pytest -q", "expect": "zero"},
        {"cmd": "pytest -q"},
    )


def _verify_part(rng, clean):
    entries = [_verify_entry(rng, clean) for _ in range(rng.randint(0, 3))]
    return _usually(rng, clean, entries, "pytest -q", None, _MISSING)


def _tasks_part(rng, clean):
    ids = [f"T{n}" for n in range(1, rng.randint(0, 3) + 1)]
    return _usually(
        rng, clean, ids, ids + ["T1", "T1"], ids + [""], "T1", None, _MISSING
    )


def _predicate(rng, clean):
    parts = {
        "branch": _usually(rng, clean, BRANCH, _MISSING),
        "min_commits_past_base": _usually(rng, clean, 1, 0, 5, -1, True, 1.5, _MISSING),
        "verify": _verify_part(rng, clean),
        "tasks": _tasks_part(rng, clean),
        "pr": rng.choice(["optional", "required"]) if not clean else "optional",
        "report_path": _usually(rng, clean, "report.md", "", "../report.md", _MISSING),
    }
    if not clean and rng.random() < 0.05:
        parts["pr"] = "maybe"
    return {key: value for key, value in parts.items() if value is not _MISSING}


def _command_result(rng, clean):
    return _usually(
        rng,
        clean,
        CommandResult("ran", 0, 12),
        CommandResult("ran", 1, 12),
        CommandResult("timed_out", None, 600_000),
        CommandResult("not_started", None, 0),
    )


def _script_repository(rng, clean, fake, repo, order_id, predicate):
    """Give the fake one consistent set of repository facts; return the collected branch."""
    collected = _usually(rng, clean, BRANCH, "factory/other")
    head = _usually(rng, clean, HEAD, None)
    fake.answer("head", (repo, collected), head)
    fake.answer("is_ancestor", (repo, BASE, HEAD), _usually(rng, clean, True, False))
    fake.answer("count_commits", (repo, BASE, HEAD), _usually(rng, clean, 2, 0, 1))

    task_lines = "".join(
        f"- [{_usually(rng, clean, 'x', 'X', ' ')}] T{n} work\n" for n in (1, 2, 3)
    )
    task_kind = _usually(rng, clean, "file", "absent", "unsafe")
    fake.answer("file_kind", (repo, HEAD, "tasks.md"), task_kind)
    fake.answer("file_size", (repo, HEAD, "tasks.md"), len(task_lines))
    fake.answer("read_file", (repo, HEAD, "tasks.md"), task_lines)

    report_kind = _usually(rng, clean, "file", "absent", "unsafe")
    fake.answer("file_kind", (repo, HEAD, "report.md"), report_kind)
    fake.answer("file_size", (repo, HEAD, "report.md"), _usually(rng, clean, 40, 0))
    fake.answer("file_kind", (repo, HEAD, "../report.md"), "unsafe")

    verify = predicate.get("verify")
    runnable = [
        entry
        for entry in (verify if isinstance(verify, list) else [])
        if entry.get("cmd") == "pytest -q" and entry.get("expect") == "0"
    ]
    fake.answer(
        "run_commands", (order_id,), [_command_result(rng, clean) for _ in runnable]
    )
    return collected


def _expected_kinds_and_refs(predicate):
    """FR-004's rows for a predicate, derived from the requirement alone."""
    verify = predicate.get("verify")
    tasks = predicate.get("tasks")
    verify_refs = (
        [str(i) for i in range(len(verify))] if isinstance(verify, list) else [None]
    )
    task_refs = list(tasks) if isinstance(tasks, list) else [None]
    return (
        [("branch", None), ("commits", None)]
        + [("verify", ref) for ref in verify_refs]
        + [("task", ref) for ref in task_refs]
        + [("report", None), ("pr", None)]
    )


def test_seeded_sweep_properties(tmp_path):
    assert hasattr(checks, "evaluate"), (
        "FR-004: software_factory.verification_checks must define evaluate() returning one "
        "row per predicate part in the order branch, commits, verify, task, report, pr"
    )

    rng = random.Random(SWEEP_SEED)
    fake = FakeVerifier(tmp_path / "calls.jsonl")

    for case in range(SWEEP_SIZE):
        # Every fifth case is fully satisfiable with `pr: optional`, so a skipped row can
        # coexist with delivery once every check is implemented.
        clean = case % 5 == 0
        repo, order_id = f"repo-{case}", f"ord_{case}"
        predicate = _predicate(rng, clean)
        collected = _script_repository(rng, clean, fake, repo, order_id, predicate)
        budget = SimpleNamespace(
            order_id=order_id,
            token=f"token-{case}",
            limits=VerifyLimits(),
            seconds_left=3600.0,
            on_group=lambda pgid, started_at: None,
        )

        result = checks.evaluate(predicate, collected, repo, BASE, fake, budget)

        context = f"case {case} (seed {SWEEP_SEED}), predicate {predicate!r}"
        rows = result["checks"]
        expected = _expected_kinds_and_refs(predicate)

        assert len(rows) == len(expected), (
            f"SC-002: expected {len(expected)} rows, got {len(rows)}; {context}"
        )
        assert [(row["kind"], row["ref"]) for row in rows] == expected, (
            f"FR-004: wrong row order or ref; {context}"
        )
        assert [row["seq"] for row in rows] == list(range(1, len(expected) + 1)), (
            f"FR-004: seq must count the rows from 1; {context}"
        )
        for row in rows:
            assert row["outcome"] in CHECK_OUTCOMES, (
                f"FR-003: unknown check outcome in {row}; {context}"
            )
            if row["outcome"] == "pass":
                assert row["reason"] is None, (
                    f"FR-003: a passing check has no reason, got {row}; {context}"
                )
            else:
                assert row["reason"] in REASONS, (
                    f"FR-003: a non-pass check needs a fixed reason, got {row}; {context}"
                )

        blocking = [r for r in rows if r["outcome"] in ("fail", "not_evaluated")]
        assert result["outcome"] == ("partial" if blocking else "delivered"), (
            f"SC-001/FR-004: outcome {result['outcome']!r} with blocking rows {blocking}; "
            f"only fail and not_evaluated block delivery, skipped does not; {context}"
        )
