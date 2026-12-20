"""RED tests for the acceptance wrapper `scripts/acceptance_claude_local.py` (004, FR-013, FR-014).

The wrapper runs as a subprocess. Seams (documented for the GREEN task; each is an environment variable
the wrapper must honour, because the spec and plan name none):

- ``SF_ACCEPTANCE``: opt-in; only the value ``1`` opts in (spec FR-013).
- ``SF_ACCEPTANCE_TARGET`` (005, FR-018): unset runs ``acceptance/test_claude_local_real.py`` and
  appends to ``specs/004-claude-local-runner/acceptance-runs.md``; ``observe`` runs
  ``acceptance/test_claude_local_observe_real.py`` and appends to
  ``specs/005-claude-local-observation/acceptance-runs.md``.
- ``SF_ACCEPTANCE_RUNS_FILE``: path of the runs file the wrapper appends to; overrides the target's.
- ``SF_ACCEPTANCE_PYTEST``: shell-split command that replaces ``python -m pytest``; the wrapper appends
  its arguments (the target's test file and ``-p no:cacheprovider``, research R8a) to it.
- Confirmation is read from a real terminal: tests give the wrapper a pty (stdin, stdout and stderr on
  the slave end) and type the answer through the master. A pipe or /dev/null never confirms.
- ``SF_ACCEPTANCE_MODEL``: the model the prompt names; default is the wrapper's small model.
- ``SF_ACCEPTANCE_RESULT``: set BY the wrapper for pytest (research R8a); pytest writes
  ``{cli_version, tokens, seconds}`` JSON there.
"""

import json
import os
import pty
import re
import selectors
import subprocess
import sys
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
WRAPPER = REPO / "scripts" / "acceptance_claude_local.py"
MODEL = "sentinel-model-7"
HEADER = "# Acceptance runs\n\n| date | cli | tokens | seconds | result |\n"
TEST_004 = "acceptance/test_claude_local_real.py"
TEST_005 = "acceptance/test_claude_local_observe_real.py"
RUNS_004 = "specs/004-claude-local-runner/acceptance-runs.md"
RUNS_005 = "specs/005-claude-local-observation/acceptance-runs.md"

# Stand-in for pytest: records argv and whether SF_ACCEPTANCE_RESULT was given, writes the result JSON
# the real acceptance test would write, and exits with the code in STUB_PYTEST_EXIT.
PYTEST_STUB = """\
import json, os, sys
log = os.environ["STUB_PYTEST_LOG"]
with open(log, "a") as f:
    f.write(json.dumps({"argv": sys.argv[1:], "result": os.environ.get("SF_ACCEPTANCE_RESULT")}) + "\\n")
mode = os.environ.get("STUB_PYTEST_RESULT", "ok")
path = os.environ.get("SF_ACCEPTANCE_RESULT")
if path and mode == "ok":
    with open(path, "w") as f:
        json.dump({"cli_version": "9.8.7-test", "tokens": 65304, "seconds": 137}, f)
elif path and mode == "garbage":
    with open(path, "w") as f:
        f.write("not json {")
sys.exit(int(os.environ.get("STUB_PYTEST_EXIT", "0")))
"""


class Env:
    def __init__(self, tmp_path: Path):
        tmp_path.mkdir(parents=True, exist_ok=True)
        self.tmp = tmp_path
        self.wrapper = WRAPPER
        self.runs = tmp_path / "acceptance-runs.md"
        self.runs.write_text(HEADER)
        self.log = tmp_path / "pytest-calls.jsonl"
        stub = tmp_path / "pytest_stub.py"
        stub.write_text(PYTEST_STUB)
        self.bin = tmp_path / "bin"
        self.bin.mkdir()
        claude = self.bin / "claude"
        claude.write_text("#!/bin/sh\necho '9.8.7-test (Claude Code)'\n")
        claude.chmod(0o755)
        py_dir = str(Path(sys.executable).parent)
        self.path_with_cli = f"{self.bin}{os.pathsep}{py_dir}"
        self.path_without_cli = py_dir
        self.base = {
            "PATH": self.path_with_cli,
            "HOME": str(tmp_path),
            "SF_ACCEPTANCE_RUNS_FILE": str(self.runs),
            "SF_ACCEPTANCE_PYTEST": f"{sys.executable} {stub}",
            "SF_ACCEPTANCE_MODEL": MODEL,
            "STUB_PYTEST_LOG": str(self.log),
        }
        # 007 FR-008: a confirmed run needs a runner home in the factory config.
        sf_home = tmp_path / "sf-home"
        sf_home.mkdir()
        (sf_home / "config.json").write_text(
            json.dumps({"runner_home": str(tmp_path / "runner-home")})
        )
        self.base["SF_HOME"] = str(sf_home)

    def _env(self, env: dict) -> dict:
        full = {**self.base, **env}
        return {k: v for k, v in full.items() if v is not None}

    def run(self, stdin: str | None, **env) -> subprocess.CompletedProcess:
        """Run the wrapper with a pipe (or /dev/null) on stdin: no TTY."""
        return subprocess.run(
            [sys.executable, str(self.wrapper)],
            input=stdin,
            stdin=None if stdin is not None else subprocess.DEVNULL,
            capture_output=True,
            text=True,
            cwd=REPO,
            env=self._env(env),
            timeout=60,
            check=False,
        )

    def run_tty(self, answer: str, **env) -> subprocess.CompletedProcess:
        """Run the wrapper on a pseudo-terminal and type `answer` into it."""
        master, slave = pty.openpty()
        proc = subprocess.Popen(
            [sys.executable, str(self.wrapper)],
            stdin=slave,
            stdout=slave,
            stderr=slave,
            cwd=REPO,
            env=self._env(env),
            close_fds=True,
        )
        os.close(slave)
        os.write(master, answer.encode())
        chunks = []
        deadline = time.monotonic() + 60
        # DefaultSelector (epoll/kqueue) has no FD_SETSIZE limit, unlike select.select.
        selector = selectors.DefaultSelector()
        selector.register(master, selectors.EVENT_READ)
        try:
            while time.monotonic() < deadline:
                if selector.select(0.2):
                    try:
                        data = os.read(master, 4096)
                    except OSError:
                        break
                    if not data:
                        break
                    chunks.append(data)
                elif proc.poll() is not None:
                    break
            rc = proc.wait(timeout=max(0.1, deadline - time.monotonic()))
        except subprocess.TimeoutExpired:
            proc.kill()
            rc = proc.wait()
        finally:
            selector.close()
            os.close(master)
        return subprocess.CompletedProcess(
            proc.args, rc, b"".join(chunks).decode(errors="replace"), ""
        )

    def pytest_calls(self) -> list[dict]:
        if not self.log.exists():
            return []
        return [json.loads(x) for x in self.log.read_text().splitlines()]

    def appended(self) -> list[str]:
        text = self.runs.read_text()
        assert text.startswith(HEADER), (
            "the wrapper must only append; the runs file header changed"
        )
        return text[len(HEADER) :].splitlines()


def _out(p: subprocess.CompletedProcess) -> str:
    return p.stdout + p.stderr


def _test_paths(argv: list[str], repo: Path) -> list[str]:
    """The repo-relative acceptance paths pytest was pointed at, relative or absolute on the argv."""
    root = repo.resolve()
    return [
        os.path.relpath((root / a).resolve(), root)
        for a in argv
        if a.endswith(".py") or Path(a).name == "acceptance"
    ]


@pytest.mark.parametrize("opt_in", [None, "", "0", "yes"])
def test_no_opt_in_runs_nothing(tmp_path, opt_in):
    """FR-013/FR-014: without SF_ACCEPTANCE=1 print why, exit 0, run no pytest, append no line."""
    e = Env(tmp_path)
    p = e.run_tty("yes\n", SF_ACCEPTANCE=opt_in)
    out = _out(p)
    assert p.returncode == 0, (
        f"without SF_ACCEPTANCE=1 the wrapper must exit 0, got {p.returncode}: {out!r}"
    )
    assert "SF_ACCEPTANCE" in out, (
        f"the wrapper must say why it ran nothing (name SF_ACCEPTANCE): {out!r}"
    )
    assert e.pytest_calls() == [], "without the opt-in the wrapper must run no pytest"
    assert e.appended() == [], (
        "without the opt-in the wrapper must append no line to the runs file"
    )
    assert MODEL not in out, (
        "without the opt-in the wrapper must not ask the paid-run confirmation"
    )


def _assert_refused(e, p):
    out = _out(p)
    assert p.returncode == 2, (
        f"no TTY or an answer other than `yes` must exit 2, got {p.returncode}: {out!r}"
    )
    assert e.pytest_calls() == [], "an unconfirmed run must start no pytest"
    assert e.appended() == [], "an unconfirmed run must append no line"


def test_confirmation_required_and_shows_the_cap(tmp_path):
    """FR-013: with the opt-in but no TTY (devnull, or a piped `yes`), or on a TTY with an answer other than
    `yes`, the wrapper exits 2, runs no pytest, appends no line; where a prompt is shown (the TTY cases) it
    names the model and says the run is paid (ruling 2026-12-03: no spend cap is asserted either way)."""
    for i, stdin in enumerate([None, "yes\n"]):
        e = Env(tmp_path / f"notty{i}")
        _assert_refused(e, e.run(stdin, SF_ACCEPTANCE="1"))

    for i, answer in enumerate(["no\n", "y\n", "YES\n", "\n"]):
        e = Env(tmp_path / f"tty{i}")
        p = e.run_tty(answer, SF_ACCEPTANCE="1")
        out = _out(p)
        assert MODEL in out, (
            f"the prompt shown for answer {answer!r} must name the model {MODEL!r}: {out!r}"
        )
        assert re.search(r"\bpaid\b", out, re.IGNORECASE), (
            f"the prompt shown for answer {answer!r} must say the run is paid: {out!r}"
        )
        _assert_refused(e, p)


def test_run_appends_one_line_and_propagates_exit(tmp_path):
    """FR-014: after `yes` run pytest on the target's test file, append exactly one line, exit with pytest's code;
    a failing pytest (the real acceptance test fails when the CLI is missing or logged out, T085) gives
    exit 1 and a fail line; unreadable token usage fails closed. Typed `yes` goes through a pty."""
    now = datetime.now(tz=UTC).date()
    dates = {(now + timedelta(days=d)).isoformat() for d in (-1, 0, 1)}
    yes = {"SF_ACCEPTANCE": "1"}

    def fields(line):
        return [f.strip() for f in line.strip().strip("|").split("|")]

    # pass: pytest exits 0 and writes {cli_version, tokens, seconds}
    e = Env(tmp_path / "pass")
    p = e.run_tty("yes\n", **yes, STUB_PYTEST_EXIT="0")
    calls = e.pytest_calls()
    assert len(calls) == 1, (
        f"after `yes` the wrapper must run pytest exactly once, ran {len(calls)}: {_out(p)!r}"
    )
    assert _test_paths(calls[0]["argv"], REPO) == [TEST_004], (
        f"with no SF_ACCEPTANCE_TARGET pytest must be run on {TEST_004} only, "
        f"argv was {calls[0]['argv']}"
    )
    assert calls[0]["result"], (
        "the wrapper must hand pytest a SF_ACCEPTANCE_RESULT path to write usage to"
    )
    assert p.returncode == 0, (
        f"a passing run must exit with pytest's 0, got {p.returncode}: {_out(p)!r}"
    )
    lines = e.appended()
    assert len(lines) == 1, f"exactly one line must be appended per run, got {lines!r}"
    line = lines[0]
    f = fields(line)
    assert f[0] in dates, (
        f"the line's date field must be today (UTC, +-1 day) {sorted(dates)}: {line!r}"
    )
    assert "9.8.7-test" in f, (
        f"the line must carry the CLI version from the result: {line!r}"
    )
    assert "65304" in f, (
        f"the line must carry the token usage from the result: {line!r}"
    )
    assert "137" in f, (
        f"the line must carry the duration in seconds from the result: {line!r}"
    )
    assert f[-1] == "pass", f"a passing run must be recorded as pass: {line!r}"

    # fail: pytest's exit code is propagated and the line says fail
    e = Env(tmp_path / "fail")
    p = e.run_tty("yes\n", **yes, STUB_PYTEST_EXIT="1", STUB_PYTEST_RESULT="none")
    assert p.returncode == 1, (
        f"a failing acceptance run (e.g. missing CLI) must exit 1, got {p.returncode}"
    )
    lines = e.appended()
    assert len(lines) == 1, (
        f"a failing run must still append exactly one line, got {lines!r}"
    )
    assert fields(lines[0])[-1] == "fail", (
        f"a failing run must be recorded as fail: {lines[0]!r}"
    )
    assert fields(lines[0])[0] in dates, (
        f"the fail line's date field must be today: {lines[0]!r}"
    )

    # pytest's own non-zero code (not just 1) is propagated
    e = Env(tmp_path / "five")
    p = e.run_tty("yes\n", **yes, STUB_PYTEST_EXIT="5", STUB_PYTEST_RESULT="none")
    assert p.returncode == 5, (
        f"the wrapper must exit with pytest's code 5, got {p.returncode}"
    )

    # CLI absent from PATH while pytest fails (as the real acceptance test does, T085): exit 1, one fail
    # line. This does NOT show the wrapper detects the CLI itself, only that a failing run is recorded.
    e = Env(tmp_path / "nocli")
    p = e.run_tty(
        "yes\n",
        **yes,
        PATH=e.path_without_cli,
        STUB_PYTEST_EXIT="1",
        STUB_PYTEST_RESULT="none",
    )
    assert p.returncode == 1, (
        f"a missing CLI must exit 1, got {p.returncode}: {_out(p)!r}"
    )
    lines = e.appended()
    assert len(lines) == 1 and fields(lines[0])[-1] == "fail", (
        f"a missing CLI must append exactly one fail line, got {lines!r}"
    )

    # unreadable token usage fails closed even though pytest exited 0
    for mode in ("garbage", "none"):
        e = Env(tmp_path / mode)
        p = e.run_tty("yes\n", **yes, STUB_PYTEST_EXIT="0", STUB_PYTEST_RESULT=mode)
        assert p.returncode != 0, (
            f"unreadable token usage ({mode}) must fail closed with a non-zero exit, got 0: {_out(p)!r}"
        )
        lines = e.appended()
        assert len(lines) == 1, (
            f"unreadable usage ({mode}) must still append one line, got {lines!r}"
        )
        assert fields(lines[0])[-1] == "fail", (
            f"unreadable usage ({mode}) must be recorded as fail, not pass: {lines[0]!r}"
        )


def _fake_repo_env(tmp_path: Path) -> tuple[Env, Path, dict[str, Path]]:
    """An Env running a copy of the wrapper inside a throwaway repo, so the default runs files are
    exercised without touching the checked-in ones (and no real acceptance test is reachable)."""
    e = Env(tmp_path)
    repo = tmp_path / "repo"
    e.wrapper = repo / "scripts" / WRAPPER.name
    e.wrapper.parent.mkdir(parents=True)
    e.wrapper.write_text(WRAPPER.read_text())
    # The copied wrapper puts <repo>/src on sys.path to import the config; make the package visible there.
    (repo / "src").symlink_to(REPO / "src", target_is_directory=True)
    runs = {name: repo / name for name in (RUNS_004, RUNS_005)}
    for path in runs.values():
        path.parent.mkdir(parents=True)
        path.write_text(HEADER)
    e.base["SF_ACCEPTANCE_RUNS_FILE"] = None
    return e, repo, runs


@pytest.mark.parametrize(
    ("target", "test_file", "runs_file"),
    [(None, TEST_004, RUNS_004), ("observe", TEST_005, RUNS_005)],
    ids=["default", "observe"],
)
def test_target_selects_test_and_runs_file(tmp_path, target, test_file, runs_file):
    """005 FR-018: SF_ACCEPTANCE_TARGET picks the one pytest file and the runs file (default: 004's),
    and the opt-in, typed `yes`, model and paid rules hold for each target."""
    selected = {"SF_ACCEPTANCE_TARGET": target}

    e, repo, runs = _fake_repo_env(tmp_path / "confirmed")
    p = e.run_tty("yes\n", SF_ACCEPTANCE="1", **selected)
    calls = e.pytest_calls()
    assert len(calls) == 1, (
        f"after `yes` the wrapper must run pytest exactly once, ran {len(calls)}: {_out(p)!r}"
    )
    assert _test_paths(calls[0]["argv"], repo) == [test_file], (
        f"target {target!r} must run {test_file} only (neither task pays for the other's "
        f"sessions), argv was {calls[0]['argv']}"
    )
    assert p.returncode == 0, f"a passing run must exit 0: {_out(p)!r}"
    for name, path in runs.items():
        added = path.read_text().removeprefix(HEADER).splitlines()
        if name == runs_file:
            assert len(added) == 1 and added[0].endswith("| pass |"), (
                f"target {target!r} must append one pass line to {name}, got {added!r}"
            )
        else:
            assert added == [], (
                f"target {target!r} must leave {name} untouched, got {added!r}"
            )

    def assert_nothing_ran(env, files, returncode, proc, why):
        assert proc.returncode == returncode, (
            f"{why}: target {target!r} must exit {returncode}, got {proc.returncode}: {_out(proc)!r}"
        )
        assert env.pytest_calls() == [], f"{why}: target {target!r} must run no pytest"
        for name, path in files.items():
            assert path.read_text() == HEADER, f"{why}: {name} must gain no line"

    e, _, runs = _fake_repo_env(tmp_path / "no-opt-in")
    assert_nothing_ran(e, runs, 0, e.run_tty("yes\n", **selected), "no opt-in")

    e, _, runs = _fake_repo_env(tmp_path / "no-tty")
    proc = e.run("yes\n", SF_ACCEPTANCE="1", **selected)
    assert_nothing_ran(e, runs, 2, proc, "piped `yes`")

    e, _, runs = _fake_repo_env(tmp_path / "not-yes")
    proc = e.run_tty("y\n", SF_ACCEPTANCE="1", **selected)
    assert MODEL in _out(proc) and re.search(r"\bpaid\b", _out(proc), re.IGNORECASE), (
        f"target {target!r}: the prompt must name the model and say the run is paid: {_out(proc)!r}"
    )
    assert_nothing_ran(e, runs, 2, proc, "answer other than `yes`")


# 007 FR-008. Seam chosen by this test, not stated in the spec or plan (the plan only says the wrapper
# "reads `runner_home` from `config.json`", contracts/runner-hardening.md): the wrapper hands the two
# values to the acceptance pytest run as these environment variables, which the GREEN task (T068) must
# honour and the acceptance tests then build the runner and verifier from.
ENV_RUNNER_HOME = "SF_ACCEPTANCE_RUNNER_HOME"
ENV_ARTEFACT_ROOT = "SF_ACCEPTANCE_ARTEFACT_ROOT"

# A pytest stand-in that also records the two seam variables, then behaves like PYTEST_STUB.
ENV_PYTEST_STUB = (
    "import json, os\n"
    'with open(os.environ["STUB_ENV_LOG"], "a") as _f:\n'
    '    _f.write(json.dumps({k: os.environ.get(k) for k in '
    f'["{ENV_RUNNER_HOME}", "{ENV_ARTEFACT_ROOT}"]}}) + "\\n")\n'
) + PYTEST_STUB

# A `claude` stand-in that records every call; the real CLI is never reachable from these tests.
LOGGING_CLAUDE = """#!/bin/sh
echo "$@" >> "$STUB_CLAUDE_LOG"
echo '9.8.7-test (Claude Code)'
"""


def _config_env(tmp_path: Path) -> tuple[Env, Path, Path]:
    e = Env(tmp_path)
    stub = tmp_path / "pytest_env_stub.py"
    stub.write_text(ENV_PYTEST_STUB)
    e.base["SF_ACCEPTANCE_PYTEST"] = f"{sys.executable} {stub}"
    e.base["STUB_ENV_LOG"] = str(tmp_path / "env-calls.jsonl")
    e.base["STUB_CLAUDE_LOG"] = str(tmp_path / "claude-calls.log")
    claude = e.bin / "claude"
    claude.write_text(LOGGING_CLAUDE)
    claude.chmod(0o755)
    data_dir = tmp_path.resolve() / "data"
    data_dir.mkdir()
    return e, data_dir, tmp_path / "env-calls.jsonl"


def test_wrapper_reads_runner_home_from_config(tmp_path):
    """FR-008: the wrapper reads `runner_home` and `artefact_root` from `<data dir>/config.json` (data dir
    from SF_HOME, else the password database, never $HOME) and passes them to the acceptance run; a missing
    `runner_home` exits non-zero printing RUNNER_HOME_UNSET and makes no `claude` call.

    plan-sourced (contracts/runner-hardening.md "The real auth probe"; tasks.md T067): reading `config.json`
    and the data-dir rule. Not plan-sourced, chosen here: the two pass-through variables above, that
    RUNNER_HOME_UNSET goes to stdout or stderr, and that the confirmation need not come first.
    """
    yes = {"SF_ACCEPTANCE": "1"}

    # present: the values in config.json reach the run, whatever else is in the environment
    e, data_dir, env_log = _config_env(tmp_path / "present")
    runner_home = data_dir / "my-runner-home"
    artefacts = data_dir / "my-artefacts"
    runner_home.mkdir()
    artefacts.mkdir()
    (data_dir / "config.json").write_text(
        json.dumps({"runner_home": str(runner_home), "artefact_root": str(artefacts)})
    )
    p = e.run_tty("yes\n", **yes, SF_HOME=str(data_dir))
    assert p.returncode == 0, (
        f"with runner_home configured the run must go ahead and exit 0, got {p.returncode}: {_out(p)!r}"
    )
    assert "RUNNER_HOME_UNSET" not in _out(p), (
        f"a configured runner_home must not be reported unset: {_out(p)!r}"
    )
    seen = [json.loads(x) for x in env_log.read_text().splitlines()] if env_log.exists() else []
    assert seen == [
        {ENV_RUNNER_HOME: str(runner_home), ENV_ARTEFACT_ROOT: str(artefacts)}
    ], (
        "the wrapper must pass runner_home and artefact_root from <SF_HOME>/config.json to the "
        f"acceptance run, exactly once, got {seen!r}"
    )

    # missing: no config file, or a file without runner_home, refuses before anything runs
    for case, content in (
        ("no-file", None),
        ("no-key", json.dumps({"artefact_root": str(artefacts)})),
    ):
        e, data_dir, env_log = _config_env(tmp_path / case)
        if content is not None:
            (data_dir / "config.json").write_text(content)
        p = e.run_tty("yes\n", **yes, SF_HOME=str(data_dir))
        assert p.returncode != 0, (
            f"({case}) a missing runner_home must exit non-zero, got {p.returncode}: {_out(p)!r}"
        )
        assert "RUNNER_HOME_UNSET" in _out(p), (
            f"({case}) a missing runner_home must print RUNNER_HOME_UNSET: {_out(p)!r}"
        )
        assert e.pytest_calls() == [] and not env_log.exists(), (
            f"({case}) a missing runner_home must start no acceptance pytest run"
        )
        assert not Path(e.base["STUB_CLAUDE_LOG"]).exists(), (
            f"({case}) a missing runner_home must make no `claude` call"
        )

    # without SF_HOME the data dir is the password database's, never $HOME's
    e, data_dir, env_log = _config_env(tmp_path / "decoy")
    decoy_home = tmp_path.resolve() / "decoy" / "operator-home"
    (decoy_home / ".software-factory").mkdir(parents=True)
    (decoy_home / ".software-factory" / "config.json").write_text(
        json.dumps(
            {
                "runner_home": str(decoy_home / "decoy-runner"),
                "artefact_root": str(decoy_home / "decoy-artefacts"),
            }
        )
    )
    p = e.run_tty("yes\n", **yes, SF_HOME=None, HOME=str(decoy_home))
    leaked = env_log.exists() and str(decoy_home) in env_log.read_text()
    assert not leaked, (
        "with SF_HOME unset the wrapper must find the data dir through the password database, "
        f"not $HOME, but it used the config under $HOME: {_out(p)!r}"
    )


TEST_007 = "acceptance/test_sf_real.py"
RUNS_007 = "specs/007-order-cli/acceptance-runs.md"


def test_sf_target(tmp_path):
    """SC-001, SC-003 (tasks.md T162, T163): ``SF_ACCEPTANCE_TARGET=sf`` runs pytest on
    ``acceptance/test_sf_real.py`` only, handing it the config's runner home (and artefact root), and
    appends its one line to the 007 runs file; without a configured runner home it prints
    RUNNER_HOME_UNSET, exits non-zero and starts no pytest.

    plan-sourced (tasks.md T162/T163; the wrapper's existing runner-home seam, tests above): the target
    name `sf`, the test file, the pass-through of runner_home and the refusal. Chosen here, not stated
    in the plan: the 007 runs file path (the plan places acceptance-runs.md in specs/007-order-cli/).
    """
    sf = {"SF_ACCEPTANCE": "1", "SF_ACCEPTANCE_TARGET": "sf"}

    def setup(case: str, config: dict | None):
        e, repo, runs = _fake_repo_env(tmp_path / case)
        runs007 = repo / RUNS_007
        runs007.parent.mkdir(parents=True)
        runs007.write_text(HEADER)
        stub = tmp_path / case / "pytest_env_stub.py"
        stub.write_text(ENV_PYTEST_STUB)
        e.base["SF_ACCEPTANCE_PYTEST"] = f"{sys.executable} {stub}"
        e.base["STUB_ENV_LOG"] = str(tmp_path / case / "env-calls.jsonl")
        config_file = Path(e.base["SF_HOME"]) / "config.json"
        if config is None:
            config_file.unlink()
        else:
            config_file.write_text(json.dumps(config))
        return e, repo, runs007, Path(e.base["STUB_ENV_LOG"])

    # configured: pytest runs on the sf test file only, with the config's runner home
    runner_home = tmp_path / "configured-runner-home"
    artefacts = tmp_path / "configured-artefacts"
    e, repo, runs007, env_log = setup(
        "configured",
        {"runner_home": str(runner_home), "artefact_root": str(artefacts)},
    )
    p = e.run_tty("yes\n", **sf)
    calls = e.pytest_calls()
    assert len(calls) == 1, (
        f"target sf must run pytest exactly once after `yes`, ran {len(calls)}: {_out(p)!r}"
    )
    assert _test_paths(calls[0]["argv"], repo) == [TEST_007], (
        f"target sf must run {TEST_007} only, argv was {calls[0]['argv']}"
    )
    assert p.returncode == 0, f"a passing sf run must exit 0: {_out(p)!r}"
    seen = [json.loads(x) for x in env_log.read_text().splitlines()] if env_log.exists() else []
    assert seen == [
        {ENV_RUNNER_HOME: str(runner_home), ENV_ARTEFACT_ROOT: str(artefacts)}
    ], f"target sf must pass the config's runner_home and artefact_root to pytest, got {seen!r}"
    added = runs007.read_text().removeprefix(HEADER).splitlines()
    assert len(added) == 1 and added[0].endswith("| pass |"), (
        f"target sf must append one pass line to {RUNS_007}, got {added!r}"
    )
    for name in (RUNS_004, RUNS_005):
        assert (repo / name).read_text() == HEADER, f"target sf must leave {name} untouched"

    # no runner home configured (no file, or a file without the key): refused before pytest
    for case, config in (("no-file", None), ("no-key", {"artefact_root": str(artefacts)})):
        e, repo, runs007, env_log = setup(case, config)
        p = e.run_tty("yes\n", **sf)
        assert p.returncode != 0, (
            f"({case}) target sf without a runner_home must exit non-zero, got {p.returncode}: {_out(p)!r}"
        )
        assert "RUNNER_HOME_UNSET" in _out(p), (
            f"({case}) target sf without a runner_home must print RUNNER_HOME_UNSET: {_out(p)!r}"
        )
        assert e.pytest_calls() == [] and not env_log.exists(), (
            f"({case}) target sf without a runner_home must start no pytest"
        )
        assert runs007.read_text() == HEADER, (
            f"({case}) a refused sf run must append no line to {RUNS_007}"
        )
