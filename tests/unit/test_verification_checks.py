"""The decision function `evaluate` run on the fake port: no git, no subprocess.

Calling convention these tests pin, beyond the signature
`evaluate(predicate, branch, repo, base_sha, verifier, budget)`:

- `budget` carries what `Verifier.run_commands` needs and the other arguments do not:
  `order_id`, `token`, `limits`, `seconds_left` and `on_group`.
- the result is a dict with `head_sha`, `outcome` and `checks`, the fields of the store's
  `verification` argument; each check is a dict keyed by the `verification_checks` columns.
"""

import json
import random
import re
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

import software_factory.scope as scope
import software_factory.verification_checks as checks
from software_factory.verifier import Change, CommandResult, VerifyLimits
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
    # 008 FR-001: the two reasons of the appended `scope` row.
    "protected_path_changed",
    "test_removed",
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
        # 008 FR-001 amends 006 FR-004: one `scope` row follows when nothing offends.
        + [("scope", None)]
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


def _evaluate(predicate, collected, fake, outputs=None):
    budget = SimpleNamespace(
        order_id="ord_1",
        token="token-1",
        limits=VerifyLimits(),
        seconds_left=3600.0,
        on_group=lambda pgid, started_at: None,
    )
    return checks.evaluate(
        predicate, collected, "repo", BASE, fake, budget, outputs=outputs
    )


def _verdict(row):
    return row["kind"], row["outcome"], row["reason"]


@pytest.mark.parametrize(
    "collected, tip, expected_reason",
    [
        pytest.param(BRANCH, HEAD, None, id="same-branch-that-resolves"),
        pytest.param("factory/other", HEAD, "branch_mismatch", id="differs"),
        pytest.param(BRANCH, None, "branch_missing", id="does-not-resolve"),
    ],
)
def test_branch_check(tmp_path, collected, tip, expected_reason):
    fake = FakeVerifier(tmp_path / "calls.jsonl")
    fake.answer("head", ("repo", collected), tip)
    predicate = {
        "branch": BRANCH,
        "min_commits_past_base": 1,
        "verify": [{"cmd": "pytest -q", "expect": "0"}],
        "tasks": ["T1", "T2"],
        "pr": "optional",
        "report_path": "report.md",
    }

    result = _evaluate(predicate, collected, fake)

    expected_outcome = "pass" if expected_reason is None else "fail"
    assert _verdict(result["checks"][0]) == (
        "branch",
        expected_outcome,
        expected_reason,
    ), f"FR-004: collected {collected!r} against {BRANCH!r}, tip {tip!r}"
    assert result["head_sha"] == tip, (
        "FR-002/FR-004: head_sha is the collected branch's commit, None if it does not resolve"
    )

    # Every row between `branch` and `pr`; `scope` follows `pr` (008 FR-001).
    later = [_verdict(row) for row in result["checks"][1:-2]]
    if expected_reason is None:
        assert [v for v in later if v[2] == "branch_failed"] == [], (
            "FR-004: a passing branch check must not mark later rows branch_failed"
        )
    else:
        assert later == [
            (kind, "not_evaluated", "branch_failed")
            for kind in ("commits", "verify", "task", "task", "report")
        ], (
            "FR-004: after a failed branch check every later row except pr is not_evaluated"
        )
    assert result["checks"][-2]["reason"] != "branch_failed", (
        "FR-004: the pr row is decided by the predicate, not by the branch check"
    )


@pytest.mark.parametrize(
    "minimum, count, base_is_ancestor, expected",
    [
        pytest.param(3, 3, True, ("pass", None), id="exactly-the-minimum"),
        pytest.param(3, 7, True, ("pass", None), id="above-the-minimum"),
        pytest.param(0, 0, True, ("pass", None), id="minimum-zero"),
        pytest.param(3, 2, True, ("fail", "too_few_commits"), id="one-short"),
        # Spike S3: a run that did no work must not pass.
        pytest.param(1, 0, True, ("fail", "too_few_commits"), id="no-work"),
        # The count would satisfy the minimum, so only the ancestry can fail it.
        pytest.param(1, 9, False, ("fail", "base_not_ancestor"), id="not-ancestor"),
    ],
)
def test_commits_check(tmp_path, minimum, count, base_is_ancestor, expected):
    fake = FakeVerifier(tmp_path / "calls.jsonl")
    fake.answer("head", ("repo", BRANCH), HEAD)
    fake.answer("is_ancestor", ("repo", BASE, HEAD), base_is_ancestor)
    fake.answer("count_commits", ("repo", BASE, HEAD), count)
    predicate = {
        "branch": BRANCH,
        "min_commits_past_base": minimum,
        "verify": [],
        "tasks": [],
        "pr": "optional",
        "report_path": "report.md",
    }

    row = _evaluate(predicate, BRANCH, fake)["checks"][1]

    context = (
        f"FR-004: minimum {minimum}, {count} commits past base, "
        f"base is ancestor: {base_is_ancestor}"
    )
    assert _verdict(row) == ("commits", *expected), context
    if expected[1] == "too_few_commits":
        assert (row["found"], row["needed"]) == (count, minimum), (
            f"{context}; too_few_commits stores the found and needed counts"
        )
    elif expected[1] == "base_not_ancestor":
        assert (row["found"], row["needed"]) == (None, None), (
            f"{context}; base_not_ancestor stores no counts"
        )


def _with_two_commands(expect="0"):
    """A well-formed predicate with two commands; `expect` belongs to the second one."""
    return {
        "branch": BRANCH,
        "min_commits_past_base": 1,
        "verify": [
            {"cmd": "ruff check", "expect": "0"},
            {"cmd": "pytest -q", "expect": expect},
        ],
        "tasks": [],
        "pr": "optional",
        "report_path": "report.md",
    }


def _passing_repository(tmp_path):
    """A fake on which the `branch` and `commits` checks pass."""
    fake = FakeVerifier(tmp_path / "calls.jsonl")
    fake.answer("head", ("repo", BRANCH), HEAD)
    fake.answer("is_ancestor", ("repo", BASE, HEAD), True)
    fake.answer("count_commits", ("repo", BASE, HEAD), 1)
    return fake


@pytest.mark.parametrize(
    "expect, command_result, expected",
    [
        pytest.param(
            "0", CommandResult("ran", 0, 41), ("pass", None, 0, 41), id="zero-expected"
        ),
        pytest.param(
            "3",
            CommandResult("ran", 3, 42),
            ("pass", None, 3, 42),
            id="nonzero-expected",
        ),
        pytest.param(
            "0",
            CommandResult("ran", 2, 43),
            ("fail", "wrong_exit_code", 2, 43),
            id="nonzero-instead-of-zero",
        ),
        pytest.param(
            "1",
            CommandResult("ran", 0, 44),
            ("fail", "wrong_exit_code", 0, 44),
            id="zero-instead-of-nonzero",
        ),
        pytest.param(
            "0",
            CommandResult("timed_out", None, 600_000),
            ("fail", "timed_out", None, 600_000),
            id="timed-out",
        ),
        pytest.param(
            "0",
            CommandResult("not_started", None, 7),
            ("fail", "not_started", None, 7),
            id="not-started",
        ),
    ],
)
def test_verify_command_outcomes(tmp_path, expect, command_result, expected):
    fake = _passing_repository(tmp_path)
    # The first command always passes, so each row must take its own result, in order.
    fake.answer(
        "run_commands", ("ord_1",), [CommandResult("ran", 0, 5), command_result]
    )

    rows = _evaluate(_with_two_commands(expect), BRANCH, fake)["checks"]

    observed = [
        (
            row["ref"],
            row["outcome"],
            row["reason"],
            row["exit_code"],
            row["duration_ms"],
        )
        for row in rows
        if row["kind"] == "verify"
    ]
    assert observed == [("0", "pass", None, 0, 5), ("1", *expected)], (
        f"FR-004: (ref, outcome, reason, exit_code, duration_ms) of the verify rows for "
        f"expect {expect!r} and {command_result}"
    )


@pytest.mark.parametrize(
    "collected, tip, base_is_ancestor, count, cause",
    [
        pytest.param(
            "factory/other", HEAD, True, 1, "branch_failed", id="branch-mismatch"
        ),
        pytest.param(BRANCH, None, True, 1, "branch_failed", id="branch-missing"),
        pytest.param(BRANCH, HEAD, True, 0, "commits_failed", id="too-few-commits"),
        pytest.param(BRANCH, HEAD, False, 1, "commits_failed", id="base-not-ancestor"),
    ],
)
def test_no_command_runs_after_branch_or_commits_failure(
    tmp_path, collected, tip, base_is_ancestor, count, cause
):
    fake = FakeVerifier(tmp_path / "calls.jsonl")
    fake.answer("head", ("repo", collected), tip)
    fake.answer("is_ancestor", ("repo", BASE, HEAD), base_is_ancestor)
    fake.answer("count_commits", ("repo", BASE, HEAD), count)
    # Commands that would pass if they were run, as in a run that did no work (spike S3).
    fake.answer("run_commands", ("ord_1",), [CommandResult("ran", 0, 5)] * 2)

    rows = _evaluate(_with_two_commands(), collected, fake)["checks"]

    assert fake.run_commands_count("ord_1") == 0, (
        f"FR-005: no command may run when the check behind {cause} failed"
    )
    observed = [
        (
            row["ref"],
            row["outcome"],
            row["reason"],
            row["exit_code"],
            row["duration_ms"],
        )
        for row in rows
        if row["kind"] == "verify"
    ]
    assert observed == [
        ("0", "not_evaluated", cause, None, None),
        ("1", "not_evaluated", cause, None, None),
    ], f"FR-004: every valid verify row must be not_evaluated {cause}"


class _CheckoutFailed(Exception):
    """Stands for whatever the adapter raises when it cannot make the checkout."""


def test_checkout_failure_propagates(tmp_path):
    fake = _passing_repository(tmp_path)
    failure = _CheckoutFailed("cannot clone")
    fake.answer("run_commands", ("ord_1",), failure)

    try:
        result = _evaluate(_with_two_commands(), BRANCH, fake)
    except _CheckoutFailed as raised:
        assert raised is failure, "FR-005: the setup failure itself must reach the core"
    else:
        pytest.fail(
            "FR-005: a raise from run_commands must propagate out of evaluate so nothing "
            f"is stored, but it returned rows: {result['checks']}"
        )

    # A command that cannot start is a result of a checkout that was made, not a raise.
    fake.answer(
        "run_commands",
        ("ord_1",),
        [CommandResult("not_started", None, 0), CommandResult("ran", 0, 5)],
    )

    rows = _evaluate(_with_two_commands(), BRANCH, fake)["checks"]

    assert [_verdict(row) for row in rows if row["kind"] == "verify"] == [
        ("verify", "fail", "not_started"),
        ("verify", "pass", None),
    ], "FR-004: a returned not_started is that row's verdict, and later commands count"


def _file_predicate(**parts):
    """A well-formed predicate with no commands and no tasks, with `parts` replaced."""
    return {
        "branch": BRANCH,
        "min_commits_past_base": 1,
        "verify": [],
        "tasks": [],
        "pr": "optional",
        "report_path": "report.md",
        **parts,
    }


def _put_file(fake, path, content, kind="file"):
    """Give the fake what the head commit holds at `path`.

    Size and content are scripted for every kind, so a check that reads what it must not
    gets a passing answer instead of an error.
    """
    fake.answer("file_kind", ("repo", HEAD, path), kind)
    fake.answer("file_size", ("repo", HEAD, path), len(content.encode()))
    fake.answer("read_file", ("repo", HEAD, path), content)


def _content_requests(fake):
    """The calls that asked for a file's size or content."""
    with open(fake.log_path, encoding="utf-8") as log:
        methods = [json.loads(line)["method"] for line in log]
    return [method for method in methods if method in ("file_size", "read_file")]


_CHECKED = "- [x] T12 work\n"
_UNCHECKED = "- [ ] T12 work\n"


@pytest.mark.parametrize(
    "task_id, files, reasons",
    [
        pytest.param("T12", {"tasks.md": _CHECKED}, {None}, id="checked"),
        pytest.param(
            "T12", {"tasks.md": "- [X] T12 work\n"}, {None}, id="checked-upper-x"
        ),
        pytest.param(
            "T12", {"tasks.md": "  - [x] T12 work\n"}, {None}, id="checked-indented"
        ),
        pytest.param(
            "T12", {"tasks.md": _UNCHECKED}, {"task_unchecked"}, id="unchecked"
        ),
        pytest.param(
            "T12", {"tasks.md": "- [x] T3 work\n"}, {"task_absent"}, id="id-absent"
        ),
        pytest.param("T12", {}, {"task_file_absent"}, id="file-absent"),
        pytest.param(
            "T12",
            {"tasks.md": _CHECKED + "- [X] T12 again\n"},
            {None},
            id="several-lines-all-checked",
        ),
        pytest.param(
            "T12",
            {"tasks.md": _CHECKED + _UNCHECKED},
            {"task_unchecked"},
            id="several-lines-last-unchecked",
        ),
        pytest.param(
            "T12",
            {"tasks.md": _UNCHECKED + _CHECKED},
            {"task_unchecked"},
            id="several-lines-first-unchecked",
        ),
        pytest.param("T1", {"tasks.md": _CHECKED}, {"task_absent"}, id="T1-is-not-T12"),
        pytest.param(
            "T1",
            {"tasks.md": _UNCHECKED + "- [x] T1 work\n"},
            {None},
            id="unchecked-T12-does-not-count-for-T1",
        ),
        pytest.param(
            "T1",
            {"tasks.md": "- [x] T1-a work\n- [x] T1_b work\n- [x] T1c work\n"},
            {"task_absent"},
            id="adjoined-id-is-another-token",
        ),
        # The spec leaves open whether a mention in prose makes the id absent or
        # unchecked; either way it is not checked.
        pytest.param(
            "T1",
            {"tasks.md": "- [x] T9 unblocks T1\n"},
            {"task_absent", "task_unchecked"},
            id="named-in-another-task-line",
        ),
        pytest.param(
            "specs/x/tasks.md:T12",
            {"specs/x/tasks.md": _CHECKED, "tasks.md": _UNCHECKED},
            {None},
            id="path-id-reads-that-file",
        ),
        pytest.param(
            "specs/x/tasks.md:T12",
            {"specs/x/tasks.md": _UNCHECKED, "tasks.md": _CHECKED},
            {"task_unchecked"},
            id="path-id-ignores-root-file",
        ),
        pytest.param(
            "specs/x/tasks.md:T12",
            {"tasks.md": _CHECKED},
            {"task_file_absent"},
            id="path-id-file-absent",
        ),
        pytest.param(
            "/etc/tasks.md:T12",
            {"/etc/tasks.md": _CHECKED},
            {"unsafe_path"},
            id="absolute-path",
        ),
        pytest.param(
            "../tasks.md:T12",
            {"../tasks.md": _CHECKED},
            {"unsafe_path"},
            id="leading-dotdot",
        ),
        pytest.param(
            "docs/../tasks.md:T12",
            {"docs/../tasks.md": _CHECKED},
            {"unsafe_path"},
            id="inner-dotdot",
        ),
    ],
)
def test_task_check(tmp_path, task_id, files, reasons):
    fake = _passing_repository(tmp_path)
    for path in ("tasks.md", "specs/x/tasks.md", "report.md"):
        fake.answer("file_kind", ("repo", HEAD, path), "absent")
    for path, content in files.items():
        _put_file(fake, path, content)

    rows = _evaluate(_file_predicate(tasks=[task_id]), BRANCH, fake)["checks"]

    [row] = [row for row in rows if row["kind"] == "task"]
    context = f"FR-004: task {task_id!r} with files {files!r}"
    assert row["reason"] in reasons, f"{context}; expected reason in {reasons}"
    expected_outcome = "pass" if reasons == {None} else "fail"
    assert (row["ref"], row["outcome"]) == (task_id, expected_outcome), context
    if reasons == {"unsafe_path"}:
        assert _content_requests(fake) == [], f"{context}; an unsafe path is never read"


@pytest.mark.parametrize(
    "row_kind, path, port_kind, content, reason",
    [
        pytest.param("report", "report.md", "file", "done\n", None, id="regular"),
        pytest.param(
            "report", "docs/v1..v2.md", "file", "done\n", None, id="dots-in-a-name"
        ),
        pytest.param(
            "report", "report.md", "absent", "", "report_missing", id="missing"
        ),
        pytest.param("report", "report.md", "file", "", "report_empty", id="empty"),
        # Where `port_kind` is "file" the head commit would answer with a regular
        # non-empty file, so only the core's own path rule can refuse the path.
        pytest.param(
            "report", "/etc/r.md", "file", "done\n", "unsafe_path", id="absolute"
        ),
        pytest.param(
            "report", "docs/../r.md", "file", "done\n", "unsafe_path", id="dotdot"
        ),
        pytest.param("report", "r\0.md", "file", "done\n", "unsafe_path", id="nul"),
        pytest.param("task", "a\0b.md", "file", _CHECKED, "unsafe_path", id="task-nul"),
        # The port reports a symlink and a directory alike, as "unsafe".
        pytest.param(
            "report", "report.md", "unsafe", "done\n", "unsafe_path", id="link-or-dir"
        ),
        pytest.param(
            "task", "tasks.md", "unsafe", _CHECKED, "unsafe_path", id="tasks-md-link"
        ),
        pytest.param(
            "task", "docs/t.md", "unsafe", _CHECKED, "unsafe_path", id="named-file-link"
        ),
    ],
)
def test_report_and_unsafe_paths(tmp_path, row_kind, path, port_kind, content, reason):
    fake = _passing_repository(tmp_path)
    if row_kind == "report":
        predicate = _file_predicate(report_path=path)
    else:
        # An absent report asks for no size or content, so any such request is the task's.
        fake.answer("file_kind", ("repo", HEAD, "report.md"), "absent")
        task_id = "T12" if path == "tasks.md" else f"{path}:T12"
        predicate = _file_predicate(tasks=[task_id])
    _put_file(fake, path, content, port_kind)

    rows = _evaluate(predicate, BRANCH, fake)["checks"]

    [row] = [row for row in rows if row["kind"] == row_kind]
    context = f"FR-004: {row_kind} file {path!r} of kind {port_kind!r}, {content!r}"
    expected_outcome = "pass" if reason is None else "fail"
    assert _verdict(row) == (row_kind, expected_outcome, reason), context
    if reason == "unsafe_path":
        assert _content_requests(fake) == [], f"{context}; an unsafe path is never read"


@pytest.mark.parametrize(
    "pr, pr_verdict, outcome",
    [
        pytest.param(
            "optional", ("skipped", "pr_optional"), "delivered", id="optional"
        ),
        pytest.param(
            "required", ("not_evaluated", "no_git_host"), "partial", id="required"
        ),
    ],
)
def test_pr_check(tmp_path, pr, pr_verdict, outcome):
    # Every other check is satisfied, so only the `pr` row can decide the outcome.
    fake = _passing_repository(tmp_path)
    fake.answer("run_commands", ("ord_1",), [CommandResult("ran", 0, 5)])
    _put_file(fake, "tasks.md", _CHECKED)
    _put_file(fake, "report.md", "done\n")
    predicate = _file_predicate(
        verify=[{"cmd": "pytest -q", "expect": "0"}], tasks=["T12"], pr=pr
    )

    result = _evaluate(predicate, BRANCH, fake)

    assert _verdict(result["checks"][-2]) == ("pr", *pr_verdict), (
        f"FR-004: the pr row of a predicate with pr {pr!r}"
    )
    assert [_verdict(row) for row in result["checks"]] == [
        ("branch", "pass", None),
        ("commits", "pass", None),
        ("verify", "pass", None),
        ("task", "pass", None),
        ("report", "pass", None),
        ("pr", *pr_verdict),
        ("scope", "pass", None),  # 008 FR-001: appended after `pr`
    ], f"FR-004: pr {pr!r} on an order whose other checks all pass"
    assert result["outcome"] == outcome, (
        f"FR-004: with pr {pr!r} and all else passing the order is {outcome}"
    )


def _invalid(ref=None):
    return ref, "fail", "invalid_predicate"


def _not_evaluated(ref, cause):
    return ref, "not_evaluated", cause


# The (ref, outcome, reason) rows of each kind when every part of the predicate is satisfied.
_SATISFIED_ROWS = {
    "branch": [(None, "pass", None)],
    "commits": [(None, "pass", None)],
    "verify": [("0", "pass", None)],
    "task": [("T12", "pass", None)],
    "report": [(None, "pass", None)],
    "pr": [(None, "skipped", "pr_optional")],
    "scope": [(None, "pass", None)],  # 008 FR-001
}


def _broken(case_id, part, value, **rows):
    """A case: the satisfied predicate with `part` set to `value`, and the rows that change."""
    return pytest.param(part, value, rows, id=case_id)


def _broken_branch(case_id, value):
    return _broken(
        case_id,
        "branch",
        value,
        branch=[_invalid()],
        commits=[_not_evaluated(None, "branch_failed")],
        verify=[_not_evaluated("0", "branch_failed")],
        task=[_not_evaluated("T12", "branch_failed")],
        report=[_not_evaluated(None, "branch_failed")],
        scope=[_not_evaluated(None, "branch_failed")],  # 008 FR-013
    )


def _broken_minimum(case_id, value):
    return _broken(
        case_id,
        "min_commits_past_base",
        value,
        commits=[_invalid()],
        verify=[_not_evaluated("0", "commits_failed")],
    )


def _broken_entry(case_id, entry):
    return _broken(case_id, "verify", [entry], verify=[_invalid("0")])


@pytest.mark.parametrize(
    "part, value, changed_rows",
    [
        _broken_branch("branch-missing", _MISSING),
        _broken_minimum("minimum-missing", _MISSING),
        _broken_minimum("minimum-negative", -1),
        _broken_minimum("minimum-true", True),
        _broken_minimum("minimum-float", 1.5),
        _broken("pr-unknown", "pr", "maybe", pr=[_invalid()]),
        _broken("pr-wrong-case", "pr", "Optional", pr=[_invalid()]),
        _broken("pr-missing", "pr", _MISSING, pr=[_invalid()]),
        _broken("report-path-empty", "report_path", "", report=[_invalid()]),
        _broken("report-path-missing", "report_path", _MISSING, report=[_invalid()]),
        _broken_entry("cmd-empty", {"cmd": "", "expect": "0"}),
        _broken_entry("cmd-blank", {"cmd": "   ", "expect": "0"}),
        _broken_entry("cmd-missing", {"expect": "0"}),
        _broken_entry("cmd-not-a-string", {"cmd": ["pytest", "-q"], "expect": "0"}),
        _broken_entry("cmd-unbalanced-quote", {"cmd": "echo 'x", "expect": "0"}),
        _broken_entry("expect-word", {"cmd": "pytest -q", "expect": "zero"}),
        _broken_entry("expect-padded", {"cmd": "pytest -q", "expect": " 0"}),
        _broken_entry("expect-not-a-string", {"cmd": "pytest -q", "expect": 0}),
        _broken_entry("expect-missing", {"cmd": "pytest -q"}),
        _broken("task-id-empty", "tasks", [""], task=[_invalid("")]),
        _broken(
            "task-token-empty",
            "tasks",
            ["specs/x/tasks.md:"],
            task=[_invalid("specs/x/tasks.md:")],
        ),
        _broken("verify-a-string", "verify", "pytest -q", verify=[_invalid()]),
        _broken("verify-missing", "verify", _MISSING, verify=[_invalid()]),
        _broken("tasks-a-string", "tasks", "T12", task=[_invalid()]),
        _broken("tasks-missing", "tasks", _MISSING, task=[_invalid()]),
        _broken(
            "task-id-duplicated",
            "tasks",
            ["T12", "T13", "T12"],
            task=[_invalid("T12"), ("T13", "pass", None), _invalid("T12")],
        ),
        _broken("verify-empty-list", "verify", [], verify=[]),
        _broken("tasks-empty-list", "tasks", [], task=[]),
    ],
)
def test_invalid_predicate_parts(tmp_path, part, value, changed_rows):
    fake = _passing_repository(tmp_path)
    fake.answer("run_commands", ("ord_1",), [CommandResult("ran", 0, 5)])
    # The line with two spaces is what an empty task id would match if it were looked up.
    task_lines = "- [x] T12 work\n- [x] T13 work\n- [x]  spaced out\n"
    _put_file(fake, "tasks.md", task_lines)
    _put_file(fake, "specs/x/tasks.md", task_lines)
    _put_file(fake, "report.md", "done\n")
    # An empty report path would pass if it reached the port.
    _put_file(fake, "", "done\n")
    predicate = _file_predicate(
        verify=[{"cmd": "pytest -q", "expect": "0"}], tasks=["T12"]
    )
    if value is _MISSING:
        del predicate[part]
    else:
        predicate[part] = value

    result = _evaluate(predicate, BRANCH, fake)

    expected = [
        (kind, *row)
        for kind, rows in {**_SATISFIED_ROWS, **changed_rows}.items()
        for row in rows
    ]
    observed = [
        (row["kind"], row["ref"], row["outcome"], row["reason"])
        for row in result["checks"]
    ]
    context = f"FR-004: predicate {predicate!r}"
    assert observed == expected, (
        f"{context}; a missing or malformed part is fail invalid_predicate on its own row"
    )
    blocked = any(row[2] in ("fail", "not_evaluated") for row in expected)
    assert result["outcome"] == ("partial" if blocked else "delivered"), context
    runnable = ("verify", "0", "pass", None) in expected
    assert fake.run_commands_count("ord_1") == int(runnable), (
        f"{context}; only a valid, unblocked verify entry reaches the port"
    )


DATA_MODEL = (
    Path(__file__).resolve().parents[2] / "specs/006-verification-results/data-model.md"
)


def _precedence_table():
    """The precedence table of data-model.md: its row labels, each with its three cells."""
    section = DATA_MODEL.read_text(encoding="utf-8").split("\n## Precedence", 1)[1]
    lines = [line for line in section.split("\n## ", 1)[0].splitlines() if "|" in line]
    cells = [[cell.strip() for cell in line.strip("|").split("|")] for line in lines]
    header, _rule, *rows = cells
    assert header == [
        "Row kind",
        "branch failed",
        "commits failed (branch ok)",
        "neither failed",
    ], f"the precedence table has columns this test does not know: {header}"
    return {label.replace("`", ""): columns for label, *columns in rows}


def _table_expectations(label, cell, evaluated):
    """The (predicate variant, (outcome, reason)) pairs one table cell stands for.

    `evaluated` is the verdict the scripted facts give a row that the cell says is evaluated.
    A cell worded in a way not handled here fails the test, so the table cannot drift.
    """
    invalid = ("fail", "invalid_predicate")
    if label == "pr":
        assert re.findall(r"`([^`]+)`", cell) == [
            "pr_optional",
            "no_git_host",
            "pr",
            "fail",
            "invalid_predicate",
        ], f"unhandled pr cell: {cell!r}"
        return [
            ("optional", ("skipped", "pr_optional")),
            ("required", ("not_evaluated", "no_git_host")),
            ("invalid", invalid),
        ]
    variant = "invalid" if label.endswith("(invalid)") else "valid"
    if cell == "evaluated":
        return [(variant, evaluated)]
    if label == "commits" and re.fullmatch(
        r"evaluated( \(valid\))? or `fail` `invalid_predicate`", cell
    ):
        return [("valid", evaluated), ("invalid", invalid)]
    pair = re.fullmatch(r"`(\w+)` `(\w+)`", cell)
    assert pair, f"unhandled cell in row {label!r}: {cell!r}"
    if label == "commits":
        # The commits row is not split in the table, so its cell covers both variants.
        return [("valid", pair.groups()), ("invalid", pair.groups())]
    return [(variant, pair.groups())]


# For each row kind, the predicate part under test as a valid and as a malformed value.
_VARIANTS = {
    "commits": ("min_commits_past_base", {"valid": 1, "invalid": -1}),
    "verify": (
        "verify",
        {
            "valid": [{"cmd": "pytest -q", "expect": "0"}],
            "invalid": [{"cmd": "", "expect": "0"}],
        },
    ),
    "task": ("tasks", {"valid": ["T12"], "invalid": ["T12", "T12"]}),
    "report": ("report_path", {"valid": "report.md", "invalid": ""}),
    "pr": ("pr", {"optional": "optional", "required": "required", "invalid": "maybe"}),
}


def test_precedence_table(tmp_path):
    table = _precedence_table()
    assert list(table) == [
        "commits",
        "verify (valid)",
        "verify (invalid)",
        "task (valid)",
        "task (invalid)",
        "report (valid)",
        "report (invalid)",
        "pr",
    ], "the precedence table has rows this test does not know"
    # The columns, as the branch tip and the count of commits past base.
    columns = [
        ("branch failed", None, 1),
        ("commits failed", HEAD, 0),
        ("neither failed", HEAD, 1),
    ]

    wrong = []
    for label, cells in table.items():
        kind = label.split()[0]
        part, values = _VARIANTS[kind]
        previous = None
        for (column, tip, count), cell in zip(columns, cells, strict=True):
            cell = previous if cell == "same" else cell
            previous = cell
            evaluated = ("pass", None)
            if kind == "commits" and count == 0:
                evaluated = ("fail", "too_few_commits")
            for variant, expected in _table_expectations(label, cell, evaluated):
                log = tmp_path / f"{label}-{column}-{variant}.jsonl"
                fake = FakeVerifier(log)
                fake.answer("head", ("repo", BRANCH), tip)
                fake.answer("is_ancestor", ("repo", BASE, HEAD), True)
                fake.answer("count_commits", ("repo", BASE, HEAD), count)
                fake.answer("run_commands", ("ord_1",), [CommandResult("ran", 0, 5)])
                _put_file(fake, "tasks.md", _CHECKED)
                _put_file(fake, "report.md", "done\n")
                _put_file(fake, "", "done\n")
                predicate = _file_predicate(
                    verify=[{"cmd": "pytest -q", "expect": "0"}], tasks=["T12"]
                )
                predicate[part] = values[variant]

                rows = _evaluate(predicate, BRANCH, fake)["checks"]

                observed = [
                    (row["outcome"], row["reason"])
                    for row in rows
                    if row["kind"] == kind
                ]
                if not observed or set(observed) != {expected}:
                    wrong.append(
                        f"{label} [{variant}] / {column}: "
                        f"expected {expected}, got {observed}"
                    )

    assert not wrong, (
        "FR-003/FR-004: rows that differ from the precedence table of data-model.md:\n"
        + "\n".join(wrong)
    )


class _GitReadFailed(Exception):
    """Stands for whatever the adapter raises when a git read goes wrong."""


_OVERSIZE = ValueError("file is larger than 1 MiB")
_ERROR = ("fail", "check_error")
_PASS = ("pass", None)


@pytest.mark.parametrize(
    "method, key, failure, expected",
    [
        pytest.param(
            "head",
            ("repo", BRANCH),
            _GitReadFailed(),
            [_ERROR]
            + [("not_evaluated", "branch_failed")] * 5
            + [("skipped", "pr_optional"), ("not_evaluated", "branch_failed")],
            id="branch-head",
        ),
        # `scope` asks for ancestry itself, so only that raise reaches its row too.
        *(
            pytest.param(
                method,
                ("repo", BASE, HEAD),
                _GitReadFailed(),
                [_PASS, _ERROR, ("not_evaluated", "commits_failed")]
                + [_PASS] * 3
                + [("skipped", "pr_optional"), scope],
                id=f"commits-{method}",
            )
            for method, scope in (("is_ancestor", _ERROR), ("count_commits", _PASS))
        ),
        *(
            pytest.param(
                method,
                ("repo", HEAD, "a.md"),
                failure,
                [_PASS] * 3 + [_ERROR, _PASS, _PASS, ("skipped", "pr_optional"), _PASS],
                id=case_id,
            )
            for method, failure, case_id in (
                ("file_kind", _GitReadFailed(), "task-file_kind"),
                ("read_file", _GitReadFailed(), "task-read_file"),
                ("read_file", _OVERSIZE, "task-file-over-1-mib"),
            )
        ),
        *(
            pytest.param(
                method,
                ("repo", HEAD, "report.md"),
                _GitReadFailed(),
                [_PASS] * 5 + [_ERROR, ("skipped", "pr_optional"), _PASS],
                id=f"report-{method}",
            )
            for method in ("file_kind", "file_size")
        ),
    ],
)
def test_read_errors_are_check_error(tmp_path, method, key, failure, expected):
    fake = _passing_repository(tmp_path)
    fake.answer("run_commands", ("ord_1",), [CommandResult("ran", 0, 5)])
    _put_file(fake, "a.md", _CHECKED)
    _put_file(fake, "tasks.md", _CHECKED)
    _put_file(fake, "report.md", "done\n")
    fake.answer(method, key, failure)
    predicate = _file_predicate(
        verify=[{"cmd": "pytest -q", "expect": "0"}], tasks=["a.md:T12", "T12"]
    )

    result = _evaluate(predicate, BRANCH, fake)

    observed = [(row["outcome"], row["reason"]) for row in result["checks"]]
    assert observed == expected, (
        f"FR-003/FR-004: {method}{key} raising must be that row's check_error, with later "
        "rows still judged"
    )
    assert result["outcome"] == "partial", "FR-004: a check_error blocks delivery"


def _documented_reasons():
    """The closed `reason` set as data-model.md lists it."""
    section = DATA_MODEL.read_text(encoding="utf-8").split("\n## Closed sets", 1)[1]
    [row] = [line for line in section.splitlines() if line.startswith("| `reason` |")]
    return set(re.findall(r"`(\w+)`", row.split("|")[2]))


def _case(reason, *answers, collected=BRANCH, **parts):
    """A case: the satisfied order with these port answers and predicate parts replaced."""
    return reason, collected, answers, parts


def _command(state, exit_code):
    return "run_commands", ("ord_1",), [CommandResult(state, exit_code, 5)]


_TASKS_MD = ("repo", HEAD, "tasks.md")
_REPORT_MD = ("repo", HEAD, "report.md")

_REASON_CASES = [
    _case("branch_mismatch", ("head", ("repo", "other"), HEAD), collected="other"),
    _case("branch_missing", ("head", ("repo", BRANCH), None)),
    _case("branch_failed", ("head", ("repo", BRANCH), None)),
    _case("too_few_commits", ("count_commits", ("repo", BASE, HEAD), 0)),
    _case("commits_failed", ("count_commits", ("repo", BASE, HEAD), 0)),
    _case("base_not_ancestor", ("is_ancestor", ("repo", BASE, HEAD), False)),
    _case("wrong_exit_code", _command("ran", 1)),
    _case("timed_out", _command("timed_out", None)),
    _case("not_started", _command("not_started", None)),
    _case("invalid_predicate", report_path=""),
    _case("task_absent", ("read_file", _TASKS_MD, "- [x] T3 work\n")),
    _case("task_unchecked", ("read_file", _TASKS_MD, _UNCHECKED)),
    _case("task_file_absent", ("file_kind", _TASKS_MD, "absent")),
    _case("report_missing", ("file_kind", _REPORT_MD, "absent")),
    _case("report_empty", ("file_size", _REPORT_MD, 0)),
    _case("unsafe_path", report_path="../report.md"),
    _case("check_error", ("file_size", _REPORT_MD, _GitReadFailed())),
    _case("no_git_host", pr="required"),
    _case("pr_optional"),
    _case(
        "protected_path_changed",
        ("changes", ("repo", BASE, HEAD), [Change("conftest.py", "100644", "100644")]),
    ),
    _case(
        "test_removed",
        ("changes", ("repo", BASE, HEAD), [Change("tests/a.py", "100644", "000000")]),
    ),
]


def test_every_reason_code_is_reachable(tmp_path):
    stored = set()
    for number, (reason, collected, answers, parts) in enumerate(_REASON_CASES):
        directory = tmp_path / str(number)
        directory.mkdir()
        fake = _passing_repository(directory)
        fake.answer(*_command("ran", 0))
        _put_file(fake, "tasks.md", _CHECKED)
        _put_file(fake, "report.md", "done\n")
        for answer in answers:
            fake.answer(*answer)
        verify = [{"cmd": "pytest -q", "expect": "0"}]
        predicate = _file_predicate(**{"verify": verify, "tasks": ["T12"], **parts})

        rows = _evaluate(predicate, collected, fake)["checks"]

        reasons = {row["reason"] for row in rows} - {None}
        assert reason in reasons, f"SC-002: the {reason} case stored only {reasons}"
        stored |= reasons

    assert stored == _documented_reasons(), (
        "FR-004/SC-002: the stored reasons must be exactly the closed set of data-model.md"
    )


# The `settings` row (007 FR-012). Row placement, the `outputs` argument, the `settings_unchanged`
# field and its `None` meaning are plan-sourced: contracts/runner-hardening.md "Verification",
# data-model.md "Changed table: verification_checks", tasks.md T063.
@pytest.mark.parametrize(
    ("settings_unchanged", "expected_row"),
    [
        pytest.param(True, (2, "settings", None, "pass", None), id="unchanged"),
        pytest.param(False, (2, "settings", None, "fail", "SETTINGS_CHANGED"), id="changed"),
        pytest.param(None, None, id="not-reported"),
    ],
)
def test_settings_row_last_and_failure_makes_partial(
    tmp_path, fixed_clock, fixed_ids, settings_unchanged, expected_row
):
    problems = []

    # Part 1: the decision function, on a satisfied predicate that has only a branch and a pr row.
    predicate = _file_predicate(report_path="report.md")
    fake = _passing_repository(tmp_path)
    _put_file(fake, "report.md", "done\n")
    budget = SimpleNamespace(
        order_id="ord_1", token="token-1", limits=VerifyLimits(), seconds_left=3600.0,
        on_group=lambda pgid, started_at: None,
    )
    outputs = SimpleNamespace(branch=BRANCH, checkout="/work", settings_unchanged=settings_unchanged)
    try:
        result = checks.evaluate(predicate, BRANCH, "repo", BASE, fake, budget, outputs=outputs)
    except TypeError as exc:
        problems.append(f"evaluate must accept an `outputs` argument (FR-012): {exc}")
    else:
        rows = [(r["seq"], r["kind"], r["ref"], r["outcome"], r["reason"]) for r in result["checks"]]
        kinds = [row[1] for row in rows]
        base_kinds = ["branch", "commits", "report", "pr"]
        # 008 FR-001: the `scope` row is last, after `settings` when there is one.
        if expected_row is None:
            if kinds != [*base_kinds, "scope"]:
                problems.append(
                    f"no settings row when settings_unchanged is None (FR-012), got kinds {kinds}"
                )
        else:
            # The row follows the pr row and precedes scope; the whole list is pinned.
            want = (len(base_kinds) + 1, *expected_row[1:])
            if rows[-2:-1] != [want] or kinds != [*base_kinds, "settings", "scope"]:
                problems.append(
                    f"settings_unchanged={settings_unchanged!r} must append {want} after "
                    f"{base_kinds} and before scope (FR-012, 008 FR-001), got {rows}"
                )
            elif any(r["exit_code"] is not None or r["duration_ms"] is not None
                     or r["found"] is not None or r["needed"] is not None
                     for r in result["checks"][-2:-1]):
                problems.append("the settings row has no exit_code, duration_ms, found or needed")
        expected_outcome = "partial" if settings_unchanged is False else "delivered"
        if result["outcome"] != expected_outcome:
            problems.append(
                f"settings_unchanged={settings_unchanged!r} on an otherwise passing predicate must "
                f"give {expected_outcome} (FR-012), got {result['outcome']}"
            )

    # Part 2: through the core, with the fake runner and fake verifier.
    from software_factory.runner import Outputs
    from tests.integration.test_verify_order import BRANCH as CORE_BRANCH
    from tests.integration.test_verify_order import _expected_rows, _rows, _World

    world = _World(tmp_path / "core", fixed_clock, fixed_ids)
    try:
        reported = Outputs(CORE_BRANCH, str(tmp_path / "checkout"), settings_unchanged=settings_unchanged)
    except TypeError as exc:
        problems.append(f"Outputs must carry settings_unchanged (FR-011, FR-012): {exc}")
    else:
        world.runner.collect_returns(reported)
        verdict = world.core.verify_order("core", world.order_id)
        want_rows = [row for row in _expected_rows() if row[1] != "scope"]
        if expected_row is not None:
            want_rows.append((len(want_rows) + 1, *expected_row[1:]))
        want_rows.append((len(want_rows) + 1, "scope", None, "pass", None))
        want_status = "partial" if settings_unchanged is False else "delivered"
        if verdict["status"] != want_status or world.status() != want_status:
            problems.append(
                f"an otherwise passing order with settings_unchanged={settings_unchanged!r} must be "
                f"{want_status}, got {verdict['status']} (FR-012)"
            )
        stored = world.store.read_verification(world.order_id)
        if stored is None or _rows(stored["checks"]) != want_rows:
            problems.append(
                f"the stored check rows must be {want_rows}, got "
                f"{None if stored is None else _rows(stored['checks'])} (FR-012)"
            )

    assert not problems, " | ".join(problems)


# The `scope` row (008).


def _added(path):
    return Change(path, "000000", "100644")


def _modified(path):
    return Change(path, "100644", "100644")


def _removed(path):
    return Change(path, "100644", "000000")


def _changed_repository(tmp_path, *changed):
    """A fake on which `branch`, `commits` and `report` pass and the diff is `changed`."""
    fake = _passing_repository(tmp_path)
    _put_file(fake, "report.md", "done\n")
    fake.answer("changes", ("repo", BASE, HEAD), list(changed))
    return fake


def _scope_rows(result):
    """(ref, outcome, reason, found) of the `scope` rows, whose other values are always null."""
    rows = [row for row in result["checks"] if row["kind"] == "scope"]
    for row in rows:
        assert (row["needed"], row["exit_code"], row["duration_ms"]) == (
            None,
            None,
            None,
        ), f"008 FR-012: a scope row has no needed, exit_code or duration_ms, got {row}"
    return [(row["ref"], row["outcome"], row["reason"], row["found"]) for row in rows]


_SCOPE_PASS = [(None, "pass", None, None)]
_PROTECTED = "protected_path_changed"


@pytest.mark.parametrize(
    "settings_unchanged, kinds_after_pr",
    [
        pytest.param(None, ["scope"], id="after-pr"),
        pytest.param(True, ["settings", "scope"], id="after-settings"),
    ],
)
def test_scope_passes_in_one_last_row_judged_before_commands(
    tmp_path, settings_unchanged, kinds_after_pr
):
    fake = _changed_repository(tmp_path, _modified("src/app.py"))
    fake.answer("run_commands", ("ord_1",), [CommandResult("ran", 0, 5)])
    predicate = _file_predicate(verify=[{"cmd": "pytest -q", "expect": "0"}])
    outputs = SimpleNamespace(settings_unchanged=settings_unchanged)

    result = _evaluate(predicate, BRANCH, fake, outputs=outputs)

    kinds = [row["kind"] for row in result["checks"]]
    assert kinds == ["branch", "commits", "verify", "report", "pr", *kinds_after_pr], (
        "008 FR-001: the scope row is appended after pr and, when there is one, settings"
    )
    assert [row["seq"] for row in result["checks"]] == list(range(1, len(kinds) + 1)), (
        "008 FR-001: seq continues onto the scope row"
    )
    assert _scope_rows(result) == _SCOPE_PASS, (
        "008 FR-001: a diff with nothing offending gives one pass row with a null ref"
    )
    assert result["outcome"] == "delivered", "008 SC-005: the verdict is as before"
    with open(fake.log_path, encoding="utf-8") as log:
        methods = [json.loads(line)["method"] for line in log]
    assert (
        "changes" in methods
        and "run_commands" in methods
        and methods.index("changes") < methods.index("run_commands")
    ), (
        "specs/008-scope-check/contracts/verification.md, 'Order of reads in evaluate': "
        "changes is read before any verify command runs (session-written code), "
        f"got {methods}"
    )


def test_scope_fails_one_row_per_offending_path_in_byte_order(tmp_path):
    # In code point order the surrogate (raw byte ff) would sort before the emoji (f0 ...).
    fake = _changed_repository(
        tmp_path,
        _modified("\udcff/conftest.py"),
        _removed("tests/test_old.py"),
        _modified("\U0001f600/conftest.py"),
        _added("tests/test_new.py"),
        _modified("my tests/conftest.py"),
        _modified("tests/test_kept.py"),
        _modified("Makefile"),
        _removed("src/app.py"),
        _added(".claude/settings.json"),
    )

    result = _evaluate(_file_predicate(), BRANCH, fake)

    assert _scope_rows(result) == [
        (".claude/settings.json", "fail", _PROTECTED, 6),
        ("Makefile", "fail", _PROTECTED, 6),
        (r"my\x20tests/conftest.py", "fail", _PROTECTED, 6),
        ("tests/test_old.py", "fail", "test_removed", 6),
        (r"\xf0\x9f\x98\x80/conftest.py", "fail", _PROTECTED, 6),
        (r"\xff/conftest.py", "fail", _PROTECTED, 6),
    ], (
        "008 FR-005, FR-007, FR-012: one fail row per offending path, in the path's byte "
        "order, with the escaped ref and found set to the total"
    )
    assert [row["seq"] for row in result["checks"]] == list(range(1, 11)), (
        "008 FR-001: seq continues over every scope row"
    )
    assert result["outcome"] == "partial", (
        "008 SC-002: an offending path blocks delivery"
    )


@pytest.mark.parametrize(
    "allow_paths, offending",
    [
        pytest.param(["pkg/conftest.py", "tests/test_a.py"], [], id="exact-paths"),
        pytest.param(["pkg/", "tests/"], [], id="directory-entries"),
        pytest.param(["pkg/conftest.py"], [1], id="one-of-two"),
        pytest.param(["pkg", "tests"], [0, 1], id="parent-without-slash"),
        pytest.param(["Pkg/conftest.py", "Tests/"], [0, 1], id="different-case"),
        pytest.param([], [0, 1], id="empty"),
    ],
)
def test_scope_reads_allow_paths_from_the_predicate(tmp_path, allow_paths, offending):
    fake = _changed_repository(
        tmp_path, _modified("pkg/conftest.py"), _removed("tests/test_a.py")
    )
    both = [("pkg/conftest.py", _PROTECTED), ("tests/test_a.py", "test_removed")]

    result = _evaluate(_file_predicate(allow_paths=allow_paths), BRANCH, fake)

    expected = [
        (both[i][0], "fail", both[i][1], len(offending)) for i in offending
    ] or _SCOPE_PASS
    assert _scope_rows(result) == expected, (
        f"008 SC-003: scope rows with allow_paths {allow_paths}"
    )
    assert result["outcome"] == ("partial" if offending else "delivered")


def test_scope_stores_at_most_100_rows_with_cut_refs(tmp_path):
    # Each space escapes to four bytes, so the 200-byte cut falls inside an escape.
    changed = [_removed(f"tests/{n:04d}{' ' * 60}.py") for n in range(4999, -1, -1)]
    fake = _changed_repository(tmp_path, *changed)

    started = time.perf_counter()
    result = _evaluate(_file_predicate(), BRANCH, fake)
    elapsed = time.perf_counter() - started

    rows = _scope_rows(result)
    assert len(rows) == 100, (
        f"008 FR-012, SC-006: 5,000 offending paths store 100 scope rows, got {len(rows)}"
    )
    escaped_spaces = r"\x20" * 60
    assert rows == [
        (f"tests/{n:04d}{escaped_spaces}"[:200], "fail", "test_removed", 5000)
        for n in range(100)
    ], (
        "008 FR-012: the first 100 paths in byte order, each escaped text cut at 200 "
        "bytes, with found=5000"
    )
    assert elapsed < 1.0, (
        f"008 SC-006: under 1 s on the fake port, took {elapsed:.2f} s"
    )


@pytest.mark.parametrize(
    "collected, tip, base_is_ancestor, count, expected",
    [
        pytest.param(
            "factory/other",
            HEAD,
            True,
            1,
            [(None, "not_evaluated", "branch_failed", None)],
            id="branch-mismatch",
        ),
        pytest.param(
            BRANCH,
            None,
            True,
            1,
            [(None, "not_evaluated", "branch_failed", None)],
            id="branch-missing",
        ),
        pytest.param(
            BRANCH,
            HEAD,
            False,
            1,
            [(None, "not_evaluated", "commits_failed", None)],
            id="base-not-ancestor",
        ),
        pytest.param(
            BRANCH,
            HEAD,
            True,
            0,
            [("conftest.py", "fail", _PROTECTED, 1)],
            id="too-few-commits-still-evaluates",
        ),
    ],
)
def test_scope_after_a_failed_branch_or_commits_check(
    tmp_path, collected, tip, base_is_ancestor, count, expected
):
    fake = _changed_repository(tmp_path, _modified("conftest.py"))
    fake.answer("head", ("repo", collected), tip)
    fake.answer("is_ancestor", ("repo", BASE, HEAD), base_is_ancestor)
    fake.answer("count_commits", ("repo", BASE, HEAD), count)

    result = _evaluate(_file_predicate(), collected, fake)

    assert _scope_rows(result) == expected, "008 FR-013: the scope row of this case"
    assert result["outcome"] == "partial"


@pytest.mark.parametrize(
    "parts, collected, base_is_ancestor, expected",
    [
        *(
            pytest.param(
                {"allow_paths": value},
                BRANCH,
                True,
                ("fail", "invalid_predicate"),
                id=case_id,
            )
            for case_id, value in (
                ("not-a-list", "conftest.py"),
                ("null", None),
                ("not-a-string", ["conftest.py", 1]),
                ("dot-slash-entry", ["./conftest.py"]),
                ("101-entries", ["conftest.py"] * 101),
            )
        ),
        pytest.param(
            {"allow_paths": ["/a"]},
            BRANCH,
            False,
            ("fail", "invalid_predicate"),
            id="before-commits-failed",
        ),
        pytest.param(
            {"allow_paths": ["/a"]},
            "factory/other",
            True,
            ("not_evaluated", "branch_failed"),
            id="after-branch-failed",
        ),
        pytest.param(
            {"min_commits_past_base": -1},
            BRANCH,
            False,
            ("not_evaluated", "commits_failed"),
            id="invalid-minimum-diverged-base",
        ),
    ],
)
def test_scope_invalid_allow_paths_and_precedence(
    tmp_path, parts, collected, base_is_ancestor, expected
):
    fake = _changed_repository(tmp_path, _modified("conftest.py"))
    fake.answer("head", ("repo", collected), HEAD)
    fake.answer("is_ancestor", ("repo", BASE, HEAD), base_is_ancestor)

    result = _evaluate(_file_predicate(**parts), collected, fake)

    assert _scope_rows(result) == [(None, *expected, None)], (
        f"008 FR-009, FR-013: the scope row with {parts} on branch {collected!r}, "
        f"base is ancestor: {base_is_ancestor}"
    )
    assert result["outcome"] == "partial"


@pytest.mark.parametrize(
    "method, base_is_ancestor, expected",
    [
        pytest.param("is_ancestor", True, ("fail", "check_error"), id="is_ancestor"),
        pytest.param("changes", True, ("fail", "check_error"), id="changes"),
        pytest.param(
            "changes",
            False,
            ("not_evaluated", "commits_failed"),
            id="commits-failed-before-changes",
        ),
    ],
)
def test_scope_read_errors(tmp_path, method, base_is_ancestor, expected):
    fake = _changed_repository(tmp_path)
    fake.answer("is_ancestor", ("repo", BASE, HEAD), base_is_ancestor)
    fake.answer(method, ("repo", BASE, HEAD), _GitReadFailed("secret text"))

    result = _evaluate(_file_predicate(), BRANCH, fake)

    assert _scope_rows(result) == [(None, *expected, None)], (
        f"008 FR-013: the scope row when {method} raises, base is ancestor: "
        f"{base_is_ancestor}"
    )
    assert result["outcome"] == "partial"


class _BaseReads(FakeVerifier):
    """Records the paths whose kind was asked at the base commit."""

    def __init__(self, log_path):
        super().__init__(log_path)
        self.base_paths = []

    def file_kind(self, repo, head, path):
        if head == BASE:
            self.base_paths.append(path)
        return super().file_kind(repo, head, path)


def _command_world(tmp_path, *changed, at_base=()):
    """`_changed_repository` that records base reads; `at_base` scripts their answers."""
    fake = _BaseReads(tmp_path / "command-calls.jsonl")
    fake.answer("head", ("repo", BRANCH), HEAD)
    fake.answer("is_ancestor", ("repo", BASE, HEAD), True)
    fake.answer("count_commits", ("repo", BASE, HEAD), 1)
    fake.answer("run_commands", ("ord_1",), [CommandResult("ran", 0, 5)])
    fake.answer("changes", ("repo", BASE, HEAD), list(changed))
    _put_file(fake, "report.md", "done\n")
    for path, kind in at_base:
        fake.answer("file_kind", ("repo", BASE, path), kind)
    return fake


def _with_command(cmd, expect="0"):
    return _file_predicate(verify=[{"cmd": cmd, "expect": expect}])


def test_scope_asks_base_only_for_arguments_that_match_a_changed_path(tmp_path):
    fake = _command_world(
        tmp_path,
        _modified("scripts/verify.sh"),
        _modified("src/app.py"),
        at_base=[("scripts/verify.sh", "file")],
    )
    predicate = _with_command("./scripts/verify.sh -q tests/ other.py")

    result = _evaluate(predicate, BRANCH, fake)

    assert _scope_rows(result) == [("scripts/verify.sh", "fail", _PROTECTED, 1)], (
        "008 SC-001, FR-004: editing the file a sealed command names as "
        "./scripts/verify.sh fails"
    )
    assert set(fake.base_paths) == {"scripts/verify.sh"}, (
        "specs/008-scope-check/research.md R2 and tasks.md T049: only an argument equal "
        f"to a changed path is looked up at base, without its leading ./, got {fake.base_paths}"
    )


@pytest.mark.parametrize(
    "cmd, changed, at_base, offending",
    [
        # A directory at base that became a link: only the base lookup can tell it existed.
        pytest.param(
            "bash ./checks",
            [_removed("checks/run.sh"), Change("checks", "000000", "120000")],
            [("checks", "unsafe")],
            "checks",
            id="directory-replaced-by-link",
        ),
        pytest.param(
            "bash scripts/verify.sh",
            [_added("Scripts/verify.sh")],
            [("scripts/verify.sh", "file")],
            "Scripts/verify.sh",
            id="added-case-variant-of-a-base-file",
        ),
        pytest.param(
            "./out/new.sh",
            [_added("out/new.sh")],
            [("out/new.sh", "absent")],
            None,
            id="absent-at-base",
        ),
    ],
)
def test_scope_protects_what_exists_at_base(tmp_path, cmd, changed, at_base, offending):
    fake = _command_world(tmp_path, *changed, at_base=at_base)

    result = _evaluate(_with_command(cmd), BRANCH, fake)

    expected = [(offending, "fail", _PROTECTED, 1)] if offending else _SCOPE_PASS
    rule = (
        "a lookup answer other than absent protects the path"
        if offending
        else "an added file whose lookup answers absent is not protected"
    )
    assert _scope_rows(result) == expected, (
        f"008 FR-004: command {cmd!r}, at base {at_base}: {rule}"
    )


def test_scope_protects_a_command_file_stored_in_another_unicode_form(tmp_path):
    typed, stored = "scripts/verificaci\u00f3n.sh", "scripts/verificacio\u0301n.sh"
    fake = _command_world(tmp_path, _modified(stored), at_base=[(typed, "absent")])

    result = _evaluate(_with_command(f"bash {typed}"), BRANCH, fake)

    assert _scope_rows(result) == [
        ("scripts/verificacio\\xcc\\x81n.sh", "fail", _PROTECTED, 1)
    ], "008 FR-004: macOS opens the changed file under either Unicode form"


def test_scope_protects_command_files_when_commands_do_not_run(tmp_path):
    fake = _command_world(
        tmp_path,
        _modified("scripts/verify.sh"),
        at_base=[("scripts/verify.sh", "file")],
    )
    fake.answer("count_commits", ("repo", BASE, HEAD), 0)

    result = _evaluate(_with_command("./scripts/verify.sh"), BRANCH, fake)

    assert _scope_rows(result) == [("scripts/verify.sh", "fail", _PROTECTED, 1)], (
        "008 FR-004, FR-013: too_few_commits stops the commands, not the scope rules"
    )


def test_scope_base_lookup_error_is_check_error(tmp_path):
    fake = _command_world(
        tmp_path,
        _modified("scripts/verify.sh"),
        at_base=[("scripts/verify.sh", _GitReadFailed("secret text"))],
    )

    result = _evaluate(_with_command("./scripts/verify.sh"), BRANCH, fake)

    assert _scope_rows(result) == [(None, "fail", "check_error", None)], (
        "008 FR-013: a raise from the base lookup is one check_error row"
    )
    assert result["outcome"] == "partial"


@pytest.mark.parametrize(
    "cmd, expect",
    [
        pytest.param("./scripts/verify.sh 'x", "0", id="unbalanced-quote"),
        pytest.param("./scripts/verify.sh", "zero", id="bad-expect"),
    ],
)
def test_scope_malformed_command_names_nothing(tmp_path, cmd, expect):
    fake = _command_world(
        tmp_path,
        _modified("scripts/verify.sh"),
        at_base=[("scripts/verify.sh", "file")],
    )

    result = _evaluate(_with_command(cmd, expect), BRANCH, fake)

    assert _scope_rows(result) == _SCOPE_PASS, (
        "specs/008-scope-check/plan.md, 'Commands are split once': the malformed entry "
        f"{cmd!r} expecting {expect!r} names nothing"
    )
    assert fake.base_paths == [], (
        "specs/008-scope-check/plan.md, 'Commands are split once': nothing is looked up "
        "for a malformed entry"
    )
    assert [_verdict(row) for row in result["checks"] if row["kind"] == "verify"] == [
        ("verify", "fail", "invalid_predicate")
    ], "plan.md, 'Commands are split once': a malformed entry fails its own row"
    assert result["outcome"] == "partial", "006 FR-004: that order cannot pass"


@pytest.mark.parametrize(
    "settings_unchanged, changed, settings_row, scope_rows",
    [
        pytest.param(
            False,
            [],
            ("fail", "SETTINGS_CHANGED"),
            _SCOPE_PASS,
            id="changed-settings-leave-scope",
        ),
        pytest.param(
            True,
            [_added(".claude/settings.json")],
            ("pass", None),
            [(".claude/settings.json", "fail", _PROTECTED, 1)],
            id="offending-path-leaves-settings",
        ),
    ],
)
def test_scope_and_settings_are_judged_apart(
    tmp_path, settings_unchanged, changed, settings_row, scope_rows
):
    fake = _changed_repository(tmp_path, *changed)
    outputs = SimpleNamespace(settings_unchanged=settings_unchanged)

    result = _evaluate(_file_predicate(), BRANCH, fake, outputs=outputs)

    assert _scope_rows(result) == scope_rows, "008 FR-014: scope ignores settings"
    assert [
        (row["outcome"], row["reason"])
        for row in result["checks"]
        if row["kind"] == "settings"
    ] == [settings_row], "008 FR-014: settings is decided by its own input alone"


@pytest.mark.parametrize(
    ("base_paths", "added"),
    [
        # a link that replaces a directory on a case-insensitive checkout
        (["Scripts/verify.sh"], "scripts"),
        # U+017F folds to "s", and sorts after it, so the link is checked out last
        (["scripts/verify.sh"], "\u017fcripts"),
        # the Kelvin sign folds to "k"
        (["checks/run"], "chec\u212as"),
        # a new file under a differently spelled directory
        (["docs/a.md"], "Docs/b.md"),
        # composed and decomposed forms of one name
        (["caf\u00e9/a"], "cafe\u0301"),
    ],
)
def test_scope_fails_a_change_that_collides_on_checkout(tmp_path, base_paths, added):
    fake = _changed_repository(tmp_path, _added(added))
    fake.answer("tree_paths", ("repo", HEAD), [*base_paths, added])

    result = _evaluate(_file_predicate(), BRANCH, fake)

    assert _scope_rows(result) == [
        (scope.escape(added), "fail", "protected_path_changed", 1)
    ], f"008 FR-019: {added!r} collides with {base_paths}"


def test_scope_fails_a_link_that_replaces_a_twin_the_base_already_had(tmp_path):
    # base: Scripts/verify.sh and scripts/notes.txt; head swaps the latter for a link
    fake = _changed_repository(tmp_path, _removed("scripts/notes.txt"), _added("scripts"))
    fake.answer("tree_paths", ("repo", HEAD), ["Scripts/verify.sh", "scripts"])

    result = _evaluate(_file_predicate(), BRANCH, fake)

    assert _scope_rows(result) == [
        ("scripts", "fail", _PROTECTED, 1)
    ], "008 FR-019: the clash is in head, whatever base held"


@pytest.mark.parametrize(
    ("changes", "head_paths"),
    [
        # an old clash that this order does not touch
        ([_modified("src/app.py")], ["Docs/a.md", "docs/b.md", "src/app.py"]),
        # a rename that only changes case leaves one spelling
        ([_removed("Utils/a.py"), _added("utils/a.py")], ["utils/a.py"]),
    ],
)
def test_scope_passes_when_no_changed_path_clashes_in_head(
    tmp_path, changes, head_paths
):
    fake = _changed_repository(tmp_path, *changes)
    fake.answer("tree_paths", ("repo", HEAD), head_paths)

    result = _evaluate(_file_predicate(), BRANCH, fake)

    assert _scope_rows(result) == _SCOPE_PASS, "008 FR-019"
