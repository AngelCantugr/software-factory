"""The fake verifier answers from a table, keeps a durable call log and simulates holders."""

import dataclasses
import inspect
import json
import os
import subprocess
import threading

import pytest

import software_factory.verifier as port
import tests.fakes.verifier as fakes

PORT_PARAMETERS = {
    "head": ["repo", "branch"],
    "is_ancestor": ["repo", "base", "head"],
    "count_commits": ["repo", "base", "head"],
    "file_kind": ["repo", "head", "path"],
    "file_size": ["repo", "head", "path"],
    "read_file": ["repo", "head", "path"],
    "changes": ["repo", "base", "head"],
    "run_commands": [
        "repo",
        "head",
        "order_id",
        "token",
        "argvs",
        "limits",
        "seconds_left",
        "on_group",
        "toolchain_dirs",
    ],
    "holder_alive": ["pid", "started_at"],
    "stop_group": ["pgid", "started_at"],
    "clean": ["order_id"],
}


class _CustomError(Exception):
    pass


def _records(log_path):
    text = log_path.read_text() if log_path.exists() else ""
    return [json.loads(line) for line in text.splitlines()]


def test_fake_verifier_is_scriptable_and_counts(tmp_path, monkeypatch):
    missing = [
        n for n in ("Verifier", "CommandResult", "VerifyLimits") if not hasattr(port, n)
    ]
    assert missing == [], f"FR-017: software_factory.verifier must export {missing}"
    assert hasattr(fakes, "FakeVerifier"), (
        "FR-017: tests.fakes.verifier must define FakeVerifier"
    )

    limits = port.VerifyLimits()
    assert (limits.command_seconds, limits.total_seconds, limits.claim_seconds) == (
        600,
        3600,
        4000,
    ), (
        "FR-017: production limits are 600 s per command, 3600 s in total, 4000 s per claim"
    )
    short = port.VerifyLimits(command_seconds=0.5, total_seconds=1, claim_seconds=2)
    assert (short.command_seconds, short.total_seconds, short.claim_seconds) == (
        0.5,
        1,
        2,
    ), "FR-017: command limits must be injectable"
    ran = port.CommandResult(state="ran", exit_code=3, duration_ms=12)
    assert (ran.state, ran.exit_code, ran.duration_ms) == ("ran", 3, 12)
    for value, field in ((ran, "state"), (limits, "command_seconds")):
        with pytest.raises(dataclasses.FrozenInstanceError):
            setattr(value, field, None)

    for method, parameters in PORT_PARAMETERS.items():
        declared = getattr(port.Verifier, method, None)
        assert declared is not None, f"FR-017: the Verifier port must declare {method}"
        assert list(inspect.signature(declared).parameters) == ["self", *parameters], (
            f"FR-017: Verifier.{method} must take {parameters}"
        )

    # FR-005a: the fake stands in for git and processes, so it spawns and signals nothing.
    def forbidden(*args, **kwargs):
        raise AssertionError(
            "FR-005a: FakeVerifier must not spawn or signal any process"
        )

    monkeypatch.setattr(subprocess, "Popen", forbidden)
    monkeypatch.setattr(os, "kill", forbidden)
    monkeypatch.setattr(os, "killpg", forbidden)

    log = tmp_path / "verifier.jsonl"
    fake = fakes.FakeVerifier(log)
    assert fake.run_commands_count("order-a") == 0
    assert fake.stop_group_count(700) == 0

    # Answers come from a table keyed by the identifying arguments, so two keys never share one.
    results = [
        ran,
        port.CommandResult(state="timed_out", exit_code=None, duration_ms=0),
    ]
    table = [
        ("head", ("/repo", "factory/a"), "a" * 40),
        ("head", ("/repo", "factory/b"), None),
        ("is_ancestor", ("/repo", "base", "tip"), True),
        ("is_ancestor", ("/repo", "other", "tip"), False),
        ("count_commits", ("/repo", "base", "tip"), 3),
        ("file_kind", ("/repo", "tip", "report.md"), "file"),
        ("file_kind", ("/repo", "tip", "link.md"), "unsafe"),
        ("file_size", ("/repo", "tip", "report.md"), 42),
        ("read_file", ("/repo", "tip", "report.md"), "all checks passed\n"),
        ("run_commands", ("order-a",), results),
        ("stop_group", (700,), True),
        ("stop_group", (701,), False),
    ]
    for method, key, value in table:
        fake.answer(method, key, value)

    groups = []

    def run(target, order_id):
        return target.run_commands(
            "/repo",
            "tip",
            order_id,
            "token-1",
            [["true"], ["sleep", "9"]],
            limits,
            3600.0,
            lambda pgid, started_at: groups.append((pgid, started_at)),
        )

    for method, key, value in table:
        if method == "run_commands":
            answered = run(fake, *key)
        elif method == "stop_group":
            answered = fake.stop_group(*key, "started")
        else:
            answered = getattr(fake, method)(*key)
        assert answered == value, (
            f"FR-017: {method}{key} must answer {value!r}, got {answered!r}"
        )

    # Holders are simulated: alive only for a held pid with that start time.
    fake.add_holder(4242, "t1")
    fake.add_holder(4343, None)
    assert fake.holder_alive(4242, "t1") is True, "FR-017: a held holder must be alive"
    assert fake.holder_alive(4242, "t2") is False, (
        "FR-017: another start time is another process"
    )
    assert fake.holder_alive(9999, "t1") is False, (
        "FR-017: a holder never added is gone"
    )
    assert fake.holder_alive(4343, "t9") is True, (
        "FR-017: an unreadable start time is alive"
    )
    fake.end_holder(4242)
    assert fake.holder_alive(4242, "t1") is False, (
        "FR-017: an ended holder must be gone"
    )

    fake.clean("order-a")

    # One durable line per call, in call order, including every port method.
    logged = [r.get("method") for r in _records(log)]
    assert logged == [m for m, _, _ in table] + ["holder_alive"] * 5 + ["clean"], (
        f"FR-017: every port call must be logged once, in order; got {logged}"
    )
    assert [
        (r["method"], r.get("order_id"))
        for r in _records(log)
        if r["method"] in ("run_commands", "clean")
    ] == [("run_commands", "order-a"), ("clean", "order-a")]

    # Counts are read from the log, so a fresh instance sees them.
    fake.stop_group(700, "started")
    fresh = fakes.FakeVerifier(log)
    assert fresh.run_commands_count("order-a") == 1, (
        "FR-017: one run_commands call for order-a"
    )
    assert fresh.run_commands_count("order-b") == 0
    assert fresh.stop_group_count(700) == 2, (
        "FR-017: two stop_group calls for group 700"
    )
    assert fresh.stop_group_count(701) == 1

    # A scripted exception is raised, and the call is still logged.
    error = _CustomError("MARKER-5d1e")
    failing = fakes.FakeVerifier(tmp_path / "raise.jsonl")
    failing.answer("run_commands", ("order-r",), error)
    with pytest.raises(_CustomError) as caught:
        run(failing, "order-r")
    assert caught.value is error
    assert failing.run_commands_count("order-r") == 1, (
        "FR-017: a raising call is still logged"
    )

    # run_commands blocks until the gate opens; the call is logged before it blocks.
    blocking = fakes.FakeVerifier(tmp_path / "block.jsonl")
    blocking.answer("run_commands", ("order-k",), results)
    blocking.block_run_commands()
    outcome = []
    worker = threading.Thread(
        target=lambda: outcome.append(run(blocking, "order-k")), daemon=True
    )
    worker.start()
    worker.join(timeout=0.3)
    assert worker.is_alive(), "FR-017: run_commands must block until the gate opens"
    assert outcome == []
    assert blocking.run_commands_count("order-k") == 1, (
        "FR-017: log the call before blocking"
    )
    blocking.open_run_commands_gate()
    worker.join(timeout=10)
    assert not worker.is_alive(), (
        "FR-017: run_commands must return after the gate opens"
    )
    assert outcome == [results]


def test_fake_verifier_answers_no_changes_unless_scripted(tmp_path):
    log = tmp_path / "changes.jsonl"
    fake = fakes.FakeVerifier(log)
    assert callable(getattr(fake, "changes", None)), (
        "FR-017: FakeVerifier must define changes(repo, base, head)"
    )

    assert fake.changes("/repo", "base", "tip") == [], (
        "FR-017: the fake must answer changes with [] when nothing is scripted"
    )
    scripted = [
        port.Change("tests/test_a.py", "100644", "000000"),
        port.Change(".github/workflows/ci.yml", "000000", "100644"),
    ]
    fake.answer("changes", ("/repo", "base", "tip"), scripted)
    assert fake.changes("/repo", "base", "tip") == scripted, (
        "FR-017: the fake must answer changes with the scripted list"
    )
    assert fake.changes("/repo", "base", "other-tip") == [], (
        "FR-017: a scripted answer belongs to its own (repo, base, head) only"
    )
    assert [r.get("method") for r in _records(log)] == ["changes"] * 3, (
        "FR-017: every changes call must be logged once, like every other port call"
    )
