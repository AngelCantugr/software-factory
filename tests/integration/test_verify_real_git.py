"""Story 1 of 006 end to end: the core, the stand-in runner and `local_git` on a real repository.

Expected rows are written out from spec.md Story 1. Every repository is under ``tmp_path`` and
nothing here runs ``git config``.
"""

import os
import shlex
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from software_factory.core import OrderCore
from software_factory.errors import FactoryError, ReasonCode
from software_factory.runner import Outputs, Poll
from software_factory.verification_checks import evaluate
from software_factory.verifier import VerifyLimits
from software_factory.verifiers.local_git import LocalGitVerifier
from tests.fakes.runner import FakeRunner
from tests.fakes.verifier import PassthroughConfinement
from tests.support import raw_db

FAILING = "def answer():\n    return 0\n"
STILL_WRONG = "def answer():\n    return 41\n"
FIXED = "def answer():\n    return 42\n"


def _git(repo: Path, *argv: str) -> str:
    env = {
        "PATH": os.environ["PATH"],
        "HOME": str(repo.parent),
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_AUTHOR_NAME": "t",
        "GIT_AUTHOR_EMAIL": "t@example.invalid",
        "GIT_COMMITTER_NAME": "t",
        "GIT_COMMITTER_EMAIL": "t@example.invalid",
    }
    return subprocess.run(
        ["git", *argv], cwd=repo, env=env, check=True, capture_output=True, text=True
    ).stdout.strip()


def _commit(repo: Path, message: str, files: dict[str, str]) -> str:
    for name, text in files.items():
        (repo / name).write_text(text)
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", message)
    return _git(repo, "rev-parse", "HEAD")


def _branch(repo: Path, name: str, base: str, *commits: dict[str, str]) -> None:
    _git(repo, "checkout", "-q", "-b", name, base)
    for number, files in enumerate(commits, start=1):
        _commit(repo, f"{name} {number}", files)
    _git(repo, "checkout", "-q", "main")


def _refs(repo: Path) -> str:
    """Every branch and tag with the object it points at."""
    return _git(repo, "for-each-ref", "--format=%(refname) %(objectname)")


def test_story_one_on_a_real_repository(
    tmp_path, store_root, fixed_clock, fixed_ids, monkeypatch
) -> None:
    monkeypatch.setenv(
        "HOME", str(tmp_path)
    )  # keeps the adapter's git off the real home
    repo = tmp_path / "source-repo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    # The verify command logs each run outside its throwaway checkout, so runs can be counted.
    command_log = tmp_path / "command-runs.log"
    check = (
        f"with open({str(command_log)!r}, 'a') as log:\n"
        "    log.write('run\\n')\n"
        "from feature import answer\n"
        "assert answer() == 42\n"
    )
    base = _commit(
        repo,
        "base",
        {
            "feature.py": FAILING,
            "tasks.md": "- [x] T1 one\n- [x] T2 two\n",
            "report.md": "done\n",
        },
    )
    test_only = {"check.py": check}
    _branch(repo, "factory/met", base, test_only, {"feature.py": FIXED})
    _branch(
        repo, "factory/failing-command", base, test_only, {"feature.py": STILL_WRONG}
    )
    _branch(repo, "factory/no-commits", base)
    _branch(repo, "factory/s3-test-only", base, test_only)
    _branch(repo, "factory/s3-fix", base, {**test_only, "feature.py": FIXED})
    _git(repo, "tag", "base-tag", base)
    refs_before = _refs(repo)

    runner = FakeRunner(tmp_path / "runner-calls.jsonl")
    verify_root = tmp_path / "verify-root"
    core = OrderCore(
        store_root,
        {"stub": runner},
        clock=fixed_clock,
        ids=fixed_ids,
        verifier=LocalGitVerifier(
            root=verify_root,
            runner_home=tmp_path / "verify-home",
            confinement=PassthroughConfinement(),
        ),
    )

    def finished(branch: str) -> str:
        runner.launch_returns(f"handle-{branch}")
        runner.poll_returns(Poll("finished", None))
        runner.collect_returns(Outputs(branch, str(repo)))
        order_id = core.create_order(
            "operator",
            {
                "intent": "Make answer() return 42",
                "brief": "Fix feature.py.",
                "repo": str(repo),
                "base_sha": base,
                "runner_id": "stub",
                "launch_description": {"model": "model-x", "args": []},
                "deliverable_predicate": {
                    "branch": branch,
                    "min_commits_past_base": 1,
                    "verify": [
                        {
                            "cmd": shlex.join([sys.executable, "-B", "check.py"]),
                            "expect": "0",
                        }
                    ],
                    "tasks": ["T1", "T2"],
                    "pr": "optional",
                    "report_path": "report.md",
                },
                "memories": [],
                "conventions": "",
            },
        )
        sealed_hash = core.seal_order("operator", order_id)
        core.dispatch("operator", order_id, {"request_hash": sealed_hash, "source": "operator_signal"})
        core.observe_order("core", order_id)
        return order_id

    def verified(order_id: str, status: str) -> dict:
        """Verify, check the verdict was stored once, and return its checks by kind and ref."""
        result = core.verify_order("core", order_id)
        assert result["status"] == status
        assert result["verification"]["outcome"] == status
        assert result["verification"]["head_sha"] is not None
        assert core.get_verification("operator", order_id) == result
        checks = result["verification"]["checks"]
        with raw_db.raw(store_root) as conn:
            for table, expected in (
                ("verifications", 1),
                ("verification_checks", len(checks)),
            ):
                (count,) = conn.execute(
                    f"SELECT COUNT(*) FROM {table} WHERE order_id=?", (order_id,)
                ).fetchone()
                assert count == expected, f"{table} rows for {order_id}"
        events = [event["type"] for event in core.get_events("core", order_id)]
        assert events.count(status) == 1
        # SC-001: nothing is delivered on a check that failed or was not made.
        outcomes = {check["outcome"] for check in checks}
        assert (status == "delivered") == outcomes.isdisjoint({"fail", "not_evaluated"})
        return {(check["kind"], check["ref"]): check for check in checks}

    def rows(checks: dict) -> list[tuple]:
        return [
            (*key, check["outcome"], check["reason"]) for key, check in checks.items()
        ]

    all_pass = [
        ("branch", None, "pass", None),
        ("commits", None, "pass", None),
        ("verify", "0", "pass", None),
        ("task", "T1", "pass", None),
        ("task", "T2", "pass", None),
        ("report", None, "pass", None),
        ("pr", None, "skipped", "pr_optional"),
        # 008 FR-001: nothing these branches change is outside the order's scope.
        ("scope", None, "pass", None),
    ]
    command_failed = [
        ("verify", "0", "fail", "wrong_exit_code") if row[0] == "verify" else row
        for row in all_pass
    ]

    # Scenario 1, after a first call that cannot have a checkout (the root is not private).
    met = finished("factory/met")
    verify_root.mkdir()
    verify_root.chmod(0o755)
    with pytest.raises(FactoryError) as refused:
        core.verify_order("core", met)
    assert refused.value.code is ReasonCode.OUTPUTS_UNAVAILABLE
    assert core.get_verification("core", met) == {
        "order_id": met,
        "status": "running",
        "verification": None,
    }
    verify_root.chmod(0o700)
    checks = verified(met, "delivered")
    assert rows(checks) == all_pass
    assert checks[("verify", "0")]["exit_code"] == 0
    assert _refs(repo) == refs_before, (
        "a retry adds no commit to the order's branch (FR-005)"
    )

    # Scenario 2.
    checks = verified(finished("factory/failing-command"), "partial")
    assert rows(checks) == command_failed
    assert checks[("verify", "0")]["exit_code"] == 1

    # Scenario 3: no work, so no command runs.
    runs_before = command_log.read_text()
    checks = verified(finished("factory/no-commits"), "partial")
    commits = checks[("commits", None)]
    assert (commits["outcome"], commits["found"], commits["needed"]) == ("fail", 0, 1)
    assert checks[("verify", "0")]["outcome"] == "not_evaluated"
    assert command_log.read_text() == runs_before

    # Scenario 4, the S3 replay: the same predicate but for the branch.
    assert rows(verified(finished("factory/s3-test-only"), "partial")) == command_failed
    assert rows(verified(finished("factory/s3-fix"), "delivered")) == all_pass

    assert command_log.read_text() == "run\n" * 4, (
        "one run for each order with work (FR-005)"
    )
    assert _refs(repo) == refs_before, "verify never changes a branch or tag (FR-002)"


def test_five_thousand_offending_paths_on_a_real_repository(
    tmp_path, monkeypatch
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))  # as above
    repo = tmp_path / "source-repo"
    (repo / "tests").mkdir(parents=True)
    _git(repo, "init", "-q", "-b", "main")
    for number in range(5000):
        (repo / "tests" / f"{number:04d}.py").write_text("")
    base = _commit(repo, "base", {"report.md": "done\n"})
    _git(repo, "rm", "-r", "-q", "tests")
    _git(repo, "commit", "-q", "-m", "remove every test")
    predicate = {
        "branch": "main",
        "min_commits_past_base": 1,
        "verify": [],
        "tasks": [],
        "pr": "optional",
        "report_path": "report.md",
    }
    verifier = LocalGitVerifier(
        root=tmp_path / "verify-root",
        runner_home=tmp_path / "verify-home",
        confinement=PassthroughConfinement(),
    )
    # No command is listed, so the budget is never spent.
    budget = SimpleNamespace(
        order_id="ord_1",
        token="t",
        limits=VerifyLimits(),
        seconds_left=60,
        on_group=lambda pgid, started_at: None,
    )

    started = time.perf_counter()
    result = evaluate(predicate, "main", str(repo), base, verifier, budget)
    elapsed = time.perf_counter() - started

    scope = [check for check in result["checks"] if check["kind"] == "scope"]
    assert [
        (row["ref"], row["outcome"], row["reason"], row["found"]) for row in scope
    ] == [
        (f"tests/{number:04d}.py", "fail", "test_removed", 5000)
        for number in range(100)
    ], "008 FR-012: the first 100 paths in byte order, with found=5000"
    assert result["outcome"] == "partial"
    assert elapsed < 5.0, (
        f"008 SC-006: under 5 s on a real repository, took {elapsed:.2f} s"
    )


def test_tree_paths_lists_colliding_names_from_the_tree(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q")
    (repo / "blob").write_text("x")
    blob = _git(repo, "hash-object", "-w", "blob")
    names = ["Scripts/verify.sh", "name with\nnewline", "scripts"]
    for name in names:
        entry = f"100644,{blob},{name}"
        _git(repo, "-c", "core.ignorecase=false", "update-index", "--add", "--cacheinfo", entry)
    tree = _git(repo, "write-tree")
    adapter = LocalGitVerifier(
        root=tmp_path / "root",
        runner_home=tmp_path / "home",
        confinement=PassthroughConfinement(),
    )

    assert sorted(adapter.tree_paths(str(repo), tree)) == names, (
        "008 FR-019: every tree path, as git stores it"
    )
