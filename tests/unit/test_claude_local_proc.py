"""Bounded subprocess layer of the claude-local runner (FR-009, FR-010)."""

import importlib
import json
import os
import sys

import pytest

MIB = 1024 * 1024
KIB = 1024


def _proc():
    return importlib.import_module("software_factory.runners._proc")


def _py(code, *args):
    return [sys.executable, "-c", code, *args]


def _env():
    return dict(os.environ)


def _run_bounded(behaviour):
    run = getattr(_proc(), "run_bounded", None)
    assert run is not None, f"runners._proc must define run_bounded ({behaviour})"
    return run


def _runner_error_and_run():
    mod = _proc()
    error = getattr(mod, "RunnerError", None)
    run = getattr(mod, "run_bounded", None)
    assert error is not None, "runners._proc must define RunnerError (FR-009)"
    assert run is not None, "runners._proc must define run_bounded (FR-010)"
    return error, run


LEAK = "LEAKED-RUNNER-TEXT-/secret/path"


def _assert_bare(exc, error):
    # FR-009: a bare exception carrying no runner text, no chain.
    assert type(exc) is error
    assert exc.args == (), f"RunnerError must carry no args (FR-009), got {exc.args!r}"
    assert exc.__cause__ is None, "RunnerError must have no __cause__ (FR-009)"
    assert exc.__context__ is None, "RunnerError must have no __context__ (FR-009)"
    assert LEAK not in repr(exc) and LEAK not in str(exc), "runner text leaked into exception (FR-009)"
    assert repr(exc) == "RunnerError()", f"repr must be bare, got {exc!r} (FR-009)"


def test_failure_raises_bare_runner_error():
    error, run = _runner_error_and_run()
    assert issubclass(error, Exception)

    # Non-zero exit (FR-009): child writes text to both streams, then exits 3.
    exit_code = (
        f"import sys; sys.stdout.write({LEAK!r}); sys.stderr.write({LEAK!r}); sys.exit(3)"
    )
    caught = None
    try:
        run(_py(exit_code), timeout=10, env=_env())
    except BaseException as exc:  # noqa: BLE001 - inspected below, raised-outside-except check
        caught = exc
    assert caught is not None, "a non-zero exit must raise RunnerError (FR-009)"
    _assert_bare(caught, error)

    # Timeout (FR-010: a timeout is a failure under FR-009).
    hang = f"import sys,time; sys.stdout.write({LEAK!r}); sys.stdout.flush(); time.sleep(60)"
    caught = None
    try:
        run(_py(hang), timeout=1, env=_env())
    except BaseException as exc:  # noqa: BLE001
        caught = exc
    assert caught is not None, "a timeout must raise RunnerError (FR-010)"
    _assert_bare(caught, error)


def test_stdout_bounded_and_stderr_discarded():
    run = _run_bounded("stdout bounded by max_bytes, stderr discarded")
    marker = "STDERR-MARKER-must-not-appear"

    # Default bound is 64 KiB: a 1 MiB child yields at most 64 KiB (FR-009/FR-010).
    big = (
        "import sys;"
        f"sys.stderr.write({marker!r});"
        "sys.stdout.buffer.write(bytes(range(256)) * 4096)"  # 1 MiB
    )
    out = run(_py(big), timeout=30, env=_env())
    assert isinstance(out, bytes)
    assert 0 < len(out) <= 64 * KIB, f"default bound is 64 KiB, got {len(out)} bytes"
    assert out == (bytes(range(256)) * 4096)[: len(out)], "returned bytes must be a stdout prefix"
    assert marker.encode() not in out, "stderr must never appear in the return (FR-009)"

    # Per-call bound: max_bytes=1 MiB returns a 200 KiB output whole.
    mid = (
        "import sys;"
        f"sys.stderr.write({marker!r});"
        "sys.stdout.buffer.write(bytes(range(256)) * 800)"  # 200 KiB
    )
    out = run(_py(mid), timeout=30, env=_env(), max_bytes=MIB)
    assert out == bytes(range(256)) * 800, "max_bytes=1 MiB must return 200 KiB whole"
    assert marker.encode() not in out, "stderr must never appear in the return (FR-009)"


def test_args_are_not_interpreted_by_a_shell():
    run = _run_bounded("argv passed verbatim with no shell")
    args = ["; echo pwned", "$(id)", "`id`", "a && b | c"]
    code = "import sys, json; sys.stdout.write(json.dumps(sys.argv[1:]))"
    out = run(_py(code, *args), timeout=10, env=_env())
    # FR-010: arguments reach the child verbatim, as a list, with no shell.
    assert json.loads(out.decode()) == args
