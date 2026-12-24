"""The factory's commit of a run's leftovers takes none of the operator's git settings (009 FR-010).

The excludes-file check also follows 009 plan.md:67: global and system git config are off.

The operator's settings are a ``.gitconfig`` written under ``tmp_path``; nothing here runs
``git config``, and no real home or system setting is read or written.
"""

import os
import shlex
import subprocess

from software_factory.runners._proc import RunnerError
from tests.integration._claude_local_helpers import (
    ORDER_ID,
    git_out,
    launch_description,
    make_repo,
    make_runner,
    make_wrapper,
)

_BRANCH = f"factory/{ORDER_ID}"


def test_global_filter_not_run(tmp_path):
    repo, _ = make_repo(tmp_path)
    source = tmp_path / "source-repo"
    # The repository's files choose the filter; only the operator's settings define it.
    (source / ".gitattributes").write_text("*.dat filter=sentinel\n")
    git_out(repo, "add", "-A")
    git_out(repo, "commit", "-q", "-m", "attributes")
    base = git_out(repo, "rev-parse", "HEAD")

    canary = tmp_path / "filter-ran"
    program = tmp_path / "filter.sh"
    program.write_text(f"#!/bin/sh\necho ran >> {shlex.quote(str(canary))}\ntr a-z A-Z\n")
    program.chmod(0o755)
    ignore = tmp_path / "operator-ignore"
    ignore.write_text("*.keep\n")
    home = tmp_path / "home"
    home.mkdir()
    (home / ".gitconfig").write_text(
        "[user]\n\tname = factory-test\n\temail = factory@example.invalid\n"
        f"[core]\n\texcludesFile = {ignore}\n"
        f'[filter "sentinel"]\n\tclean = {program}\n'
    )

    control = tmp_path / "control"
    env = {"PATH": os.environ["PATH"], "HOME": str(home), "GIT_CONFIG_NOSYSTEM": "1"}
    subprocess.run(["git", "clone", "-q", repo, str(control)], cwd=tmp_path, env=env, check=True)
    (control / "data.dat").write_text("abc\n")
    subprocess.run(["git", "add", "data.dat"], cwd=control, env=env, check=True)
    assert canary.exists(), "setup: an unprotected git add must run the operator's filter"
    canary.unlink()

    wrapper, _, _ = make_wrapper(tmp_path)
    runner = make_runner(
        tmp_path, wrapper, {"PATH": os.environ["PATH"], "HOME": str(home), "USER": "tester"}
    )
    description = launch_description(repo, base)
    handle = runner.launch(ORDER_ID, description)
    checkout = tmp_path / "runner-root" / ORDER_ID / "work"
    (checkout / "data.dat").write_text("abc\n")
    (checkout / "notes.keep").write_text("kept\n")

    try:
        runner.collect(ORDER_ID, handle, description)
        error = None
    except RunnerError as exc:
        error = exc

    assert not canary.exists(), (
        "FR-010: the leftover commit ran a filter defined in the operator's global git config"
    )
    assert error is None, (
        "FR-010: without the operator's settings the leftover commit must still be made "
        "(it needs an identity of its own), but collect raised"
    )
    names = git_out(repo, "ls-tree", "-r", "--name-only", _BRANCH).splitlines()
    assert "notes.keep" in names, (
        f"FR-010: the operator's global core.excludesFile must not apply to the leftover commit (009 plan.md:67), got {names}"
    )
    assert git_out(repo, "show", f"{_BRANCH}:data.dat") == "abc", (
        "FR-010: the committed bytes must be the run's own, not a global filter's output"
    )
