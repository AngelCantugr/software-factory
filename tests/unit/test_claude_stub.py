"""The stand-in `claude` executable (spec FR-012, research R8).

FR-012: "The default test suite (`uv run pytest -q`) MUST cover FR-003 to FR-011 with a stand-in
`claude` executable (a script that records how it was invoked and its environment, and can be told to
fail, hang or print a canary), starting no real session and spending nothing."
SC-002 needs a canary in every failing component's output (CLI, listing).

Contract pinned here (tests/fakes/claude_stub.py, run as a subprocess):

* ``STUB_MODE`` selects ``ok`` (default), ``fail``, ``hang``, ``canary``, ``dup``, ``badjson``, ``delay``.
* ``STUB_LOG`` is the path of a JSONL call log; every invocation appends one object with the keys
  ``argv`` (list), ``env`` (the selected environment: at least ``HOME`` and ``USER`` when set) and
  ``cwd``.
* The runner clears every variable but ``PATH``, ``HOME`` and ``USER``, so PR 2 and 3 launch the stub
  through a per-test wrapper script that sets ``STUB_*`` and execs it; the log therefore records only
  the allowlisted keys, and the stub must be directly executable (shebang, executable bit).
* ``STUB_CANARY`` is the canary string; ``STUB_DELAY`` is N, the number of listing calls that list
  nothing in mode ``delay``.
* ``claude --bg -n <name> ...`` prints ``backgrounded · <8 hex> · <name>`` (S4 row 18).
* ``claude agents --json --all --cwd <dir>`` prints a JSON array of the sessions started with that
  realpath cwd, each with the keys of S4 row 21.
"""

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

STUB = Path(__file__).resolve().parent.parent / "fakes" / "claude_stub.py"
KEYS = {"pid", "id", "cwd", "kind", "startedAt", "sessionId", "name", "status", "state"}
BACKGROUNDED = re.compile(r"^backgrounded · ([0-9a-f]{8}) · (.+)$")
CANARY = "CANARY-7f3a91"


def _env(tmp_path, mode="ok", **extra):
    env = {
        "PATH": os.environ["PATH"],
        "HOME": "/home/stub-user",
        "USER": "stub-user",
        "STUB_MODE": mode,
        "STUB_LOG": str(tmp_path / "calls.jsonl"),
    }
    env.update(extra)
    return env


def _run(args, env, cwd, timeout=20):
    return subprocess.run(
        [sys.executable, str(STUB), *args],
        env=env,
        cwd=cwd,
        check=False,
        capture_output=True,
        text=True,
        timeout=timeout,
    )


def _work(tmp_path):
    work = tmp_path / "work"
    work.mkdir(exist_ok=True)
    return work


def _start(env, work, name="factory/o1"):
    return _run(["--bg", "-n", name, "--", "do the task"], env, work)


def _list(env, work):
    return _run(["agents", "--json", "--all", "--cwd", str(work)], env, work)


def _entries(env, work):
    result = _list(env, work)
    try:
        return json.loads(result.stdout)
    except ValueError:
        pytest.fail(f"agents must print a JSON array, got {result.stdout!r}")


def test_ok_mode_records_and_lists(tmp_path):
    work = _work(tmp_path)
    env = _env(tmp_path)

    started = _start(env, work)

    assert started.returncode == 0, (
        f"--bg in mode ok must exit 0, got {started.returncode}"
    )
    match = BACKGROUNDED.match(started.stdout.strip())
    assert match, (
        f"--bg must print 'backgrounded · <8 hex> · <name>', got {started.stdout!r}"
    )
    short_id, name = match.groups()
    assert name == "factory/o1", f"printed name must be the -n value, got {name!r}"

    lines = (
        (tmp_path / "calls.jsonl").read_text().splitlines()
        if (tmp_path / "calls.jsonl").exists()
        else []
    )
    assert len(lines) == 1, (
        f"one invocation must append exactly one log line, got {len(lines)}"
    )
    record = json.loads(lines[0])
    assert "--bg" in record["argv"] and "factory/o1" in record["argv"], (
        "log must record argv"
    )
    assert record["env"].get("HOME") == "/home/stub-user", (
        "log must record the HOME it was given"
    )
    assert record["env"].get("USER") == "stub-user", (
        "log must record the USER it was given"
    )
    assert os.path.realpath(record["cwd"]) == os.path.realpath(work), (
        "log must record the cwd"
    )
    assert set(record["env"]) <= {"PATH", "HOME", "USER"}, (
        "log must record only the selected environment (PATH, HOME, USER), never the STUB_* "
        f"configuration variables; got {sorted(record['env'])}"
    )

    # The runner launches the stub directly as `claude=<path>` (PR 2 and 3), not via sys.executable.
    direct_dir = tmp_path / "direct"
    direct_dir.mkdir()
    direct = subprocess.run(
        [str(STUB), "--bg", "-n", "factory/direct", "--", "do the task"],
        env=_env(direct_dir),
        cwd=work,
        check=False,
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert direct.returncode == 0 and BACKGROUNDED.match(direct.stdout.strip()), (
        "the stub must be directly executable (shebang and executable bit), "
        f"got rc={direct.returncode} stdout={direct.stdout!r} stderr={direct.stderr!r}"
    )

    listed = _list(env, work)
    assert listed.returncode == 0, f"agents must exit 0, got {listed.returncode}"
    entries = _entries(env, work)
    assert len(entries) == 1, (
        f"agents must list the one started session, got {entries!r}"
    )
    entry = entries[0]
    assert KEYS <= set(entry), (
        f"entry must have keys {sorted(KEYS)}, got {sorted(entry)}"
    )
    assert entry["id"] == short_id, "listed id must be the id --bg printed"
    assert entry["name"] == "factory/o1"
    assert entry["kind"] == "background"
    assert os.path.realpath(entry["cwd"]) == os.path.realpath(work)

    other = tmp_path / "elsewhere"
    other.mkdir()
    assert _entries(env, other) == [], "--cwd must filter to that directory only"


def test_fail_hang_and_canary_modes(tmp_path):
    work = _work(tmp_path)

    failed = _start(_env(tmp_path, "fail"), work)
    assert failed.returncode != 0, "mode fail must exit non-zero"

    hang = subprocess.Popen(
        [sys.executable, str(STUB), "--bg", "-n", "factory/o1", "--", "x"],
        env=_env(tmp_path, "hang"),
        cwd=work,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    try:
        hang.wait(timeout=2)
        pytest.fail(
            f"mode hang must still be running after 2 s, but exited {hang.returncode}"
        )
    except subprocess.TimeoutExpired:
        pass
    finally:
        hang.kill()
        hang.communicate()

    env = _env(tmp_path, "canary", STUB_CANARY=CANARY)
    for args in (
        ["--bg", "-n", "factory/o1", "--", "x"],
        ["agents", "--json", "--all", "--cwd", str(work)],
    ):
        result = _run(args, env, work)
        assert result.returncode != 0, f"mode canary must exit non-zero for {args[0]}"
        assert CANARY in result.stdout, (
            f"canary must be printed on stdout for {args[0]}"
        )
        assert CANARY in result.stderr, (
            f"canary must be printed on stderr (exit text) for {args[0]}"
        )


def test_listing_modes(tmp_path):
    work = _work(tmp_path)

    dup_env = _env(tmp_path, "dup")
    assert _start(dup_env, work).returncode == 0
    dup = _entries(dup_env, work)
    assert len(dup) == 2, f"mode dup must list two entries, got {len(dup)}"
    assert dup[0]["name"] == dup[1]["name"] == "factory/o1", (
        "both dup entries must share one name"
    )
    assert dup[0]["id"] != dup[1]["id"], "dup entries must be distinct sessions"

    bad_env = _env(tmp_path, "badjson")
    bad = _list(bad_env, work)
    with pytest.raises(ValueError):
        json.loads(bad.stdout)
    assert bad.stdout.strip() != "", (
        "mode badjson must print something that is not JSON, not nothing"
    )

    delay_dir = tmp_path / "delay"
    delay_dir.mkdir()
    delay_env = _env(delay_dir, "delay", STUB_DELAY="2")
    dwork = _work(delay_dir)
    assert _start(delay_env, dwork).returncode == 0
    counts = [len(_entries(delay_env, dwork)) for _ in range(3)]
    assert counts == [0, 0, 1], (
        f"delay N=2 must list nothing for 2 calls, then the session; got {counts}"
    )
