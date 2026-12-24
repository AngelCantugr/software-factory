"""The factory's own git over a run's files (009 FR-010).

The operator's settings are written to a ``.gitconfig`` under ``tmp_path`` as a file; nothing here
runs ``git config``, and no real home or system setting is read or written.
"""

import os
import shlex
import subprocess
from pathlib import Path
from types import SimpleNamespace

from software_factory.verification_checks import evaluate
from software_factory.verifier import VerifyLimits
from tests.integration.test_local_git_verifier import (
    _adapter,
    _commit,
    _git,
    _new_repo,
    _py,
)

COMMITTED = b"one\ntwo\n"


def _program(path: Path, canary: Path, name: str, then: str = "true") -> str:
    """An executable that records that it ran."""
    path.write_text(f"#!/bin/sh\necho {name} >> {shlex.quote(str(canary))}\n{then}\n")
    path.chmod(0o755)
    return str(path)


def test_no_operator_or_repo_programs_run(tmp_path, monkeypatch):
    """FR-010: no hook, filter, text conversion or external diff, and no user git setting."""
    repo = _new_repo(tmp_path)
    (repo / "report.txt").write_text("base\n")
    base = _commit(repo, "base")
    _git(repo, "checkout", "-q", "-b", "factory/x")
    # The run's own files choose the programs; the operator's settings define them.
    (repo / ".gitattributes").write_text("*.dat filter=sentinel diff=sentinel\n")
    (repo / "data.dat").write_bytes(COMMITTED)
    head = _commit(repo, "work")
    _git(repo, "checkout", "-q", "main")

    canary = tmp_path / "programs-that-ran"
    programs = tmp_path / "programs"
    hooks = programs / "hooks"
    hooks.mkdir(parents=True)
    for hook in ("post-checkout", "reference-transaction"):
        _program(hooks / hook, canary, f"operator-{hook}")
        _program(repo / ".git" / "hooks" / hook, canary, f"repository-{hook}")
    smudge = _program(programs / "smudge", canary, "filter", "cat")
    textconv = _program(programs / "textconv", canary, "textconv", 'cat "$1"')
    external = _program(programs / "external", canary, "external-diff")
    operator_home = tmp_path / "operator-home"
    operator_home.mkdir()
    (operator_home / ".gitconfig").write_text(
        f"[core]\n\thooksPath = {hooks}\n\tautocrlf = true\n"
        f'[filter "sentinel"]\n\tsmudge = {smudge}\n\tclean = {smudge}\n'
        f'[diff]\n\texternal = {external}\n'
        f'[diff "sentinel"]\n\ttextconv = {textconv}\n'
    )
    monkeypatch.setenv("HOME", str(operator_home))

    control = tmp_path / "control-clone"
    env = {"PATH": os.environ["PATH"],"HOME": str(operator_home), "GIT_CONFIG_NOSYSTEM": "1"}
    for argv, cwd in (
        (["clone", "-q", "--no-checkout", str(repo), str(control)], tmp_path),
        (["checkout", "-q", "--detach", head], control),
    ):
        subprocess.run(["git", *argv], cwd=cwd, env=env, check=True)
    assert "filter" in canary.read_text().split(), (
        "setup: an unprotected checkout must run the operator's filter"
    )
    assert (control / "data.dat").read_bytes() == b"one\r\ntwo\r\n", (
        "setup: an unprotected checkout must apply the operator's line-ending setting"
    )
    canary.unlink()

    verifier = _adapter(tmp_path, "its git runs no program and takes no user setting")
    (tmp_path / "verify-root").mkdir(mode=0o700, exist_ok=True)
    source = str(repo)
    verifier.head(source, "factory/x")
    verifier.is_ancestor(source, base, head)
    verifier.count_commits(source, base, head)
    verifier.changes(source, base, head)
    verifier.tree_paths(source, head)
    verifier.file_kind(source, head, "data.dat")
    verifier.file_size(source, head, "data.dat")
    verifier.read_file(source, head, "data.dat")
    exact_bytes = _py(
        f"import sys; sys.exit(0 if open('data.dat', 'rb').read() == {COMMITTED!r} else 1)"
    )
    predicate = {
        "branch": "factory/x",
        "min_commits_past_base": 1,
        "verify": [{"cmd": shlex.join(exact_bytes), "expect": "0"}],
        "tasks": [],
        "pr": "optional",
        "report_path": "report.txt",
    }
    budget = SimpleNamespace(
        order_id="order-1",
        token="token-1",
        limits=VerifyLimits(command_seconds=20),
        seconds_left=60,
        on_group=lambda pgid, started_at: None,
    )
    result = evaluate(predicate, "factory/x", source, base, verifier, budget)

    ran = sorted(set(canary.read_text().split())) if canary.exists() else []
    assert ran == [], (
        f"FR-010: the factory's git over a run's files must run no program, but ran {ran}"
    )
    rows = [
        (row["outcome"], row["exit_code"])
        for row in result["checks"]
        if row["kind"] == "verify"
    ]
    assert rows == [("pass", 0)], (
        "FR-010: the command's checkout must hold the committed bytes, unchanged by the "
        f"operator's git settings; got {rows}"
    )
