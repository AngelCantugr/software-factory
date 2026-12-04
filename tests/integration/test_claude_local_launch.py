"""Launch of a claude-local session: argument vector and environment (FR-005, FR-006, FR-007).

Expected values come from the spec and the task text, not from the runner:

* FR-005: the sealed brief is the prompt and the sealed model is the model.
* FR-006: user/project/local settings and MCP config are excluded (`--setting-sources ""`,
  `--strict-mcp-config`, S4 rows 7, 15, 24) and the session environment is only the allowlist
  `PATH`, `HOME`, `USER`.
* FR-007: the permission mode is the sealed one; no spend cap is passed (A-001, A-008).

The stand-in `claude` records its argv (without the program), its allowlisted environment and its cwd;
the wrapper additionally dumps the environment it was started with.
"""

import json
import os

from tests.integration._claude_local_helpers import (
    BRIEF,
    MODEL,
    ORDER_ID,
    launch_description,
    make_repo,
    make_runner,
    make_wrapper,
    start_calls,
)


def test_argv_has_isolation_flags_and_brief_after_separator(tmp_path):
    repo, sha = make_repo(tmp_path)
    wrapper, log, _ = make_wrapper(tmp_path)
    env = {"PATH": os.environ["PATH"], "HOME": str(tmp_path), "USER": "tester"}
    runner = make_runner(tmp_path, wrapper, env)

    handle = runner.launch(ORDER_ID, launch_description(repo, sha))

    started = start_calls(log)
    assert len(started) == 1, (
        f"launch must start exactly one --bg session, saw {len(started)}"
    )
    expected_argv = [
        "--bg",
        "--model", MODEL,
        "--permission-mode", "acceptEdits",
        "--setting-sources", "",
        "--strict-mcp-config",
        "-n", f"factory/{ORDER_ID}",
        "--",
        BRIEF,
    ]  # fmt: skip
    assert started[0]["argv"] == expected_argv, (
        "the start call must carry the sealed model and permission mode, exclude settings and MCP "
        "config, name the session factory/<order_id>, and put the brief after `--`"
    )
    assert started[0]["argv"].index("--") == len(expected_argv) - 2, (
        "the brief must be the single argument after the `--` separator, even when it looks like a flag"
    )
    assert not any("budget" in arg for arg in started[0]["argv"][:-1]), (
        "no --max-budget-usd or other budget flag may be passed (FR-007, A-008)"
    )
    worktree = os.path.realpath(tmp_path / "runner-root" / ORDER_ID / "work")
    assert os.path.realpath(started[0]["cwd"]) == worktree, (
        "the session must start with the order's worktree <root>/<order_id>/work as its cwd (FR-004)"
    )
    assert (tmp_path / "wrapper-argv0.txt").read_text() == str(wrapper), (
        "the runner must invoke the claude executable it was given, by its absolute path"
    )
    # Extra guard (FR-003 is not cited by this task): the handle is the started session's id.
    assert isinstance(handle, str) and handle, (
        "launch must return the id the CLI printed"
    )
    printed = json.loads((tmp_path / "stub.log.sessions").read_text())
    assert [s["id"] for s in printed] == [handle], (
        "the returned handle must be the started session's id"
    )


def test_sealed_model_beats_environment_and_env_is_allowlisted(tmp_path, monkeypatch):
    repo, sha = make_repo(tmp_path)
    wrapper, log, envfile = make_wrapper(tmp_path)
    env = {
        "PATH": os.environ["PATH"],
        "HOME": str(tmp_path),
        "USER": "tester",
        "ANTHROPIC_MODEL": "other",
        "ANTHROPIC_API_KEY": "sk-should-not-leak",
        "LOGNAME": "tester",
    }
    for name in ("ANTHROPIC_MODEL", "ANTHROPIC_API_KEY", "LOGNAME"):
        monkeypatch.setenv(
            name, env[name]
        )  # also in the real process, in case the runner reads it
    runner = make_runner(tmp_path, wrapper, env)

    runner.launch(ORDER_ID, launch_description(repo, sha))

    started = start_calls(log)
    assert len(started) == 1, (
        f"launch must start exactly one --bg session, saw {len(started)}"
    )
    argv = started[0]["argv"]
    assert argv[argv.index("--model") + 1] == MODEL, (
        "the sealed model must be passed as --model even when ANTHROPIC_MODEL is set (FR-005)"
    )
    assert started[0]["env"] == {
        "PATH": env["PATH"],
        "HOME": env["HOME"],
        "USER": "tester",
    }, "the stub's recorded environment must hold exactly PATH, HOME, USER (FR-006)"
    received = json.loads(envfile.read_text())
    received.pop(
        "LC_CTYPE", None
    )  # the Python wrapper's own locale coercion, not the runner's
    assert received == {"PATH": env["PATH"], "HOME": env["HOME"], "USER": "tester"}, (
        "the process the runner starts must receive only PATH, HOME, USER; "
        "ANTHROPIC_MODEL, ANTHROPIC_API_KEY and LOGNAME must be absent (FR-006)"
    )
