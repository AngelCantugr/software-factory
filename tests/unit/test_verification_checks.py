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
from types import SimpleNamespace

import pytest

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


def _evaluate(predicate, collected, fake):
    budget = SimpleNamespace(
        order_id="ord_1",
        token="token-1",
        limits=VerifyLimits(),
        seconds_left=3600.0,
        on_group=lambda pgid, started_at: None,
    )
    return checks.evaluate(predicate, collected, "repo", BASE, fake, budget)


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

    # Every row between `branch` and `pr`.
    later = [_verdict(row) for row in result["checks"][1:-1]]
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
    assert result["checks"][-1]["reason"] != "branch_failed", (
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

    assert _verdict(result["checks"][-1]) == ("pr", *pr_verdict), (
        f"FR-004: the pr row of a predicate with pr {pr!r}"
    )
    assert [_verdict(row) for row in result["checks"]] == [
        ("branch", "pass", None),
        ("commits", "pass", None),
        ("verify", "pass", None),
        ("task", "pass", None),
        ("report", "pass", None),
        ("pr", *pr_verdict),
    ], f"FR-004: pr {pr!r} on an order whose other checks all pass"
    assert result["outcome"] == outcome, (
        f"FR-004: with pr {pr!r} and all else passing the order is {outcome}"
    )
