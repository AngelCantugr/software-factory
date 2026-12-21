"""Runner home: FR-010 check, credentials check, auth probe and setup (007 FR-008, FR-009, FR-010)."""

import importlib
import json
import os
import stat
import subprocess
import sys
from pathlib import Path

import pytest

FR010_LOCATIONS = [
    ".ssh",
    ".config/gh",
    ".git-credentials",
    ".netrc",
    ".aws",
    ".config/gcloud",
    ".azure",
    ".kube",
    ".docker/config.json",
    ".npmrc",
    ".pypirc",
]

# Contracts/runner-hardening.md "Setup": the one sign-in step, verbatim fragments.
SIGN_IN_FRAGMENTS = (
    " claude",
    "# sign in when asked, then /exit",
    '# if macOS shows "Keychain Not Found", click Cancel, never "Reset To Defaults"',
)

LEAK = "STUB-OUTPUT-MUST-NOT-LEAK-7Q2"
PROMPT = "Reply with exactly the word READY."


# --- helpers ------------------------------------------------------------------------------------


def _module():
    try:
        return importlib.import_module("software_factory.runner_home")
    except ModuleNotFoundError:
        pytest.fail(
            "software_factory.runner_home must exist (FR-008 to FR-010: runner home checks and setup)"
        )


def _fn(name):
    fn = getattr(_module(), name, None)
    if fn is None:
        pytest.fail(
            f"software_factory.runner_home must define {name}() (FR-008 to FR-010)"
        )
    return fn


def _call(name, *args, **kwargs):
    """Call a runner_home function; a refusal raised as an error carrying ``.code`` counts as the result."""
    fn = _fn(name)
    try:
        return fn(*args, **kwargs)
    except Exception as exc:
        if hasattr(exc, "code"):
            return exc
        raise


def _code(result):
    if result is None:
        return None
    code = getattr(result, "code", result)
    return None if code is None else str(getattr(code, "value", code))


def _blob(result) -> str:
    """Every textual surface of a result: repr, str and each public attribute."""
    parts = [repr(result), str(result)]
    for attr in dir(result):
        if attr.startswith("_"):
            continue
        value = getattr(result, attr, None)
        if not callable(value):
            parts.append(str(value))
    return "\n".join(parts)


def _make_home(root: Path, mode: int = 0o700) -> Path:
    home = root / "runner-home"
    home.mkdir()
    home.chmod(mode)
    return home


def _creds(home: Path, mode: int = 0o600) -> Path:
    path = home / ".claude" / ".credentials.json"
    path.parent.mkdir(exist_ok=True)
    path.write_text("{}")
    path.chmod(mode)
    return path


def _plant(home: Path, location: str, kind: str) -> None:
    target = home / location
    target.parent.mkdir(parents=True, exist_ok=True)
    if kind == "file":
        target.write_text("x")
    elif kind == "dir":
        target.mkdir()
    else:
        target.symlink_to(home / "nowhere-at-all")  # dangling


def _tree(home: Path) -> dict:
    snap = {}
    for p in sorted(home.rglob("*")):
        st = p.lstat()
        content = p.read_bytes() if p.is_file() and not p.is_symlink() else None
        snap[str(p.relative_to(home))] = (
            stat.S_IMODE(st.st_mode),
            st.st_mtime_ns,
            content,
        )
    return snap


@pytest.fixture
def stub(tmp_path, monkeypatch):
    """A stub `claude` first on PATH. It records argv, HOME, cwd and env keys, and acts per scenario."""
    bindir = tmp_path / "stubbin"
    bindir.mkdir()
    script = bindir / "claude"
    script.write_text(
        f"#!{sys.executable}\n"
        "import json, os, sys, time\n"
        "from pathlib import Path\n"
        "here = Path(__file__).resolve().parent\n"
        "with open(here / 'calls.jsonl', 'a') as f:\n"
        "    f.write(json.dumps({'argv': sys.argv[1:], 'home': os.environ.get('HOME'),\n"
        "                        'cwd': os.getcwd(), 'env': sorted(os.environ)}) + '\\n')\n"
        "sc = json.loads((here / 'scenario.json').read_text())\n"
        "time.sleep(sc.get('sleep', 0))\n"
        "sys.stdout.write(sc.get('stdout', ''))\n"
        "sys.stderr.write(sc.get('stderr', ''))\n"
        "sys.exit(sc.get('exit', 0))\n"
    )
    script.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bindir}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("SF_TEST_LEAK_VAR", "must-not-reach-claude")

    class Stub:
        def scenario(self, **kw):
            (bindir / "scenario.json").write_text(json.dumps(kw))

        @property
        def calls(self):
            path = bindir / "calls.jsonl"
            if not path.exists():
                return []
            return [json.loads(line) for line in path.read_text().splitlines()]

    s = Stub()
    s.scenario(stdout="READY\n")
    return s


# --- T039 ---------------------------------------------------------------------------------------


@pytest.mark.parametrize("kind", ["file", "dir", "dangling-symlink"])
@pytest.mark.parametrize("location", FR010_LOCATIONS)
def test_check_unset_and_unsafe(tmp_path, location, kind):
    # FR-010: any of the 11 locations in the runner home refuses with RUNNER_HOME_UNSAFE, naming it.
    home = _make_home(tmp_path)
    _plant(home, location, kind)
    result = _call("check", home)
    assert _code(result) == "RUNNER_HOME_UNSAFE", (
        f"check() must return RUNNER_HOME_UNSAFE for {kind} at {location} (a symlink is never followed), got {result!r}"
    )
    assert location in _blob(result), (
        f"RUNNER_HOME_UNSAFE must name the location {location}"
    )


def test_check_unset_when_home_none_or_missing(tmp_path):
    # FR-008: a missing runner home setting (or a home that is not on disk) is RUNNER_HOME_UNSET.
    assert _code(_call("check", None)) == "RUNNER_HOME_UNSET", (
        "check(None) must be RUNNER_HOME_UNSET"
    )
    missing = tmp_path / "no-such-home"
    assert _code(_call("check", missing)) == "RUNNER_HOME_UNSET", (
        "a home missing on disk must be RUNNER_HOME_UNSET"
    )


def test_check_empty_home_is_ok(tmp_path):
    home = _make_home(tmp_path)
    result = _call("check", home)
    assert result is None, (
        f"an empty 0700 runner home must pass check() (return None), got {result!r}"
    )


def test_check_ignores_unlisted_content(tmp_path):
    # FR-010 lists exactly 11 locations; Claude's own state and a bare `.config` are not on it.
    home = _make_home(tmp_path)
    _creds(home)
    (home / ".config").mkdir()
    (home / ".claude.json").write_text("{}")
    result = _call("check", home)
    assert result is None, (
        f"content outside the FR-010 list must not refuse the home, got {result!r}"
    )


# --- T041 ---------------------------------------------------------------------------------------


def _cred_case(home: Path, case: str):
    claude = home / ".claude"
    if case == "missing":
        return
    claude.mkdir()
    target = claude / ".credentials.json"
    if case == "symlink":
        real = home / "real-credentials.json"
        real.write_text("{}")
        real.chmod(0o600)
        target.symlink_to(real)
    elif case == "directory":
        target.mkdir()
        target.chmod(0o700)
    else:
        target.write_text("{}")
        target.chmod(int(case, 8))


@pytest.mark.parametrize(
    "case", ["missing", "symlink", "directory", "0644", "0640", "0666", "0400", "0700"]
)
def test_credentials_file_check(tmp_path, case):
    # FR-009 + edge case: missing, not a regular file or not exactly owner-only -> RUNNER_AUTH_MISSING.
    home = _make_home(tmp_path)
    _cred_case(home, case)
    path = home / ".claude" / ".credentials.json"
    before = (
        stat.S_IMODE(path.lstat().st_mode)
        if path.exists() or path.is_symlink()
        else None
    )
    result = _call("check_credentials", home)
    assert _code(result) == "RUNNER_AUTH_MISSING", (
        f"check_credentials() must return RUNNER_AUTH_MISSING for credentials case {case!r}, got {result!r}"
    )
    after = (
        stat.S_IMODE(path.lstat().st_mode)
        if path.exists() or path.is_symlink()
        else None
    )
    assert after == before, (
        f"check_credentials() must never change the mode (case {case!r}: {before} -> {after})"
    )


def test_credentials_file_check_ok_and_mode_untouched(tmp_path):
    home = _make_home(tmp_path)
    path = _creds(home, 0o600)
    result = _call("check_credentials", home)
    assert result is None, (
        f"a 0600 regular credentials file must pass check_credentials(), got {result!r}"
    )
    assert stat.S_IMODE(path.lstat().st_mode) == 0o600, (
        "check_credentials() must not change the mode"
    )


# --- T043 ---------------------------------------------------------------------------------------


def test_probe_command_and_environment(tmp_path, stub):
    # FR-009 (plan-sourced argv/env: contracts/runner-hardening.md "The real auth probe").
    home = _make_home(tmp_path)
    stub.scenario(stdout="READY\n")
    result = _call("probe", home, "test-model")
    assert result is None, (
        f"exit 0 with READY on stdout must be ok (None), got {result!r}"
    )
    calls = stub.calls
    assert len(calls) == 1, (
        f"probe must run claude exactly once, ran {len(calls)} times"
    )
    call = calls[0]
    assert call["argv"] == [
        "-p",
        "--model",
        "test-model",
        "--setting-sources",
        "",
        "--strict-mcp-config",
        "--permission-mode",
        "dontAsk",
        PROMPT,
    ], f"probe argv differs from the contract: {call['argv']!r}"
    assert call["home"] == str(home), (
        f"probe must set HOME to the runner home, got {call['home']!r}"
    )
    assert os.path.realpath(call["cwd"]) == os.path.realpath(home), (
        "probe cwd must be the runner home"
    )
    assert "PATH" in call["env"], "probe must pass the launch environment (PATH)"
    assert "SF_TEST_LEAK_VAR" not in call["env"], (
        "probe must use the launch environment, not the whole operator env"
    )


@pytest.mark.parametrize("stream", ["stdout", "stderr"])
@pytest.mark.parametrize(
    "matcher", ["API Error: 401", "Failed to authenticate", "Not logged in"]
)
def test_probe_matchers(tmp_path, stub, matcher, stream):
    # FR-009 (plan-sourced matcher strings): an auth failure in stdout or stderr is RUNNER_AUTH_MISSING.
    home = _make_home(tmp_path)
    stub.scenario(exit=1, **{stream: f"prefix {matcher} suffix {LEAK}\n"})
    result = _call("probe", home, "test-model")
    assert _code(result) == "RUNNER_AUTH_MISSING", (
        f"{matcher!r} on {stream} must give RUNNER_AUTH_MISSING, got {result!r}"
    )
    assert LEAK not in _blob(result), "the probe result must carry no stub output"


@pytest.mark.parametrize(
    "scenario",
    [
        {"exit": 0, "stdout": f"hello {LEAK}\n"},
        {"exit": 1, "stdout": f"boom {LEAK}\n", "stderr": f"network down {LEAK}\n"},
        {"exit": 1, "stdout": f"READY {LEAK}\n"},
        {"exit": 0, "stdout": "", "stderr": ""},
    ],
    ids=["other-text", "nonzero-exit", "ready-but-nonzero", "empty"],
)
def test_probe_other_failures(tmp_path, stub, scenario):
    # FR-004/FR-009: no answer for another reason -> RUNNER_PROBE_FAILED (nothing about signing in).
    home = _make_home(tmp_path)
    stub.scenario(**scenario)
    result = _call("probe", home, "test-model")
    assert _code(result) == "RUNNER_PROBE_FAILED", (
        f"{scenario} must give RUNNER_PROBE_FAILED, got {result!r}"
    )
    assert LEAK not in _blob(result), "the probe result must carry no stub output"


def test_probe_timeout_is_probe_failed(tmp_path, stub):
    home = _make_home(tmp_path)
    stub.scenario(sleep=10, stdout=f"READY {LEAK}\n")
    result = _call("probe", home, "test-model", timeout=0.5)
    assert _code(result) == "RUNNER_PROBE_FAILED", (
        f"a probe that times out must be RUNNER_PROBE_FAILED, got {result!r}"
    )
    assert LEAK not in _blob(result), "the probe result must carry no stub output"


# --- T045 ---------------------------------------------------------------------------------------

IDENTITY = {"user.name": "Ada Tester", "user.email": "ada@example.test"}


def test_setup_creates_home_config_gitconfig_and_first_run_state(tmp_path, stub):
    # FR-009: create the home, write missing config keys, a git config with only name+email, first-run state.
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    home = data_dir / "runner-home"
    home.mkdir()
    home.chmod(0o755)  # setup must leave it owner-only
    (home / ".claude.json").write_text(
        json.dumps(
            {"theme": "dark", "projects": {"/already/there": {"allowedTools": ["x"]}}}
        )
    )
    # An existing runner home from the default location: setup is not an uncontrolled create.
    _call(
        "setup", data_dir, "test-model", IDENTITY
    )  # no credentials yet: outcome is covered by T047

    # (a) 0700 (plan-sourced: contracts/runner-hardening.md "Setup")
    assert stat.S_IMODE(home.stat().st_mode) == 0o700, (
        "setup must make the runner home 0700 (owner-only)"
    )

    # (b) config.write_missing ran: config.json holds the runner home and the model
    config = json.loads((data_dir / "config.json").read_text())
    assert config.get("runner_home") == str(home), (
        "setup must write runner_home=<data dir>/runner-home to config.json"
    )
    assert config.get("default_model") == "test-model", (
        "setup --model must set default_model in config.json"
    )

    # (c) .gitconfig holds only user.name and user.email (plan-sourced: tasks.md T045)
    listed = subprocess.run(
        ["git", "config", "--file", str(home / ".gitconfig"), "--list"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.splitlines()
    assert sorted(listed) == ["user.email=ada@example.test", "user.name=Ada Tester"], (
        f".gitconfig must hold only the operator's name and email, got {listed!r}"
    )

    # (d) .claude.json: onboarding flag, a trust flag, and the pre-existing keys kept
    state = json.loads((home / ".claude.json").read_text())
    assert state.get("hasCompletedOnboarding") is True, (
        "setup must write hasCompletedOnboarding: true"
    )
    assert state.get("theme") == "dark", (
        "setup must keep the other keys of .claude.json"
    )
    projects = state.get("projects", {})
    assert projects.get("/already/there") == {"allowedTools": ["x"]}, (
        "setup must keep existing project entries"
    )
    trusted = [
        p
        for p, v in projects.items()
        if p != "/already/there" and v.get("hasTrustDialogAccepted") is True
    ]
    assert trusted, (
        "setup must write a hasTrustDialogAccepted: true entry for the factory root"
    )
    assert stub.calls == [], "creating the home must not start claude"


def test_setup_creates_missing_home_0700(tmp_path, stub):
    data_dir = tmp_path / "data"
    _call("setup", data_dir, "test-model", IDENTITY)
    home = data_dir / "runner-home"
    assert home.is_dir(), (
        "setup must create <data dir>/runner-home when absent (FR-009)"
    )
    assert stat.S_IMODE(home.stat().st_mode) == 0o700, (
        "a created runner home must be 0700"
    )


# --- T047 ---------------------------------------------------------------------------------------


def _ready_home(tmp_path, cred_mode=0o600):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    home = data_dir / "runner-home"
    home.mkdir()
    home.chmod(0o700)
    _creds(home, cred_mode)
    return data_dir, home


def test_setup_credentials_absent_prints_sign_in_and_starts_nothing(tmp_path, stub):
    data_dir = tmp_path / "data"
    result = _call("setup", data_dir, "test-model", IDENTITY)
    assert _code(result) == "RUNNER_AUTH_MISSING", (
        f"no credentials file must give RUNNER_AUTH_MISSING, got {result!r}"
    )
    text = _blob(result)
    for fragment in SIGN_IN_FRAGMENTS:
        assert fragment in text, (
            f"the sign-in step must be printed verbatim; missing {fragment!r}"
        )
    assert f"HOME={data_dir / 'runner-home'}" in text or "HOME=<runner home>" in text, (
        "the sign-in step must start with HOME=<runner home>"
    )
    assert stub.calls == [], (
        "setup must never start claude (no login, no probe) when credentials are absent"
    )


def test_setup_mode_repair_then_probe_ok_then_idempotent(tmp_path, stub):
    data_dir, home = _ready_home(tmp_path, cred_mode=0o644)
    stub.scenario(stdout="READY\n")

    first = _call("setup", data_dir, "test-model", IDENTITY)
    assert _code(first) is None, (
        f"credentials present and probe ok must succeed, got {first!r}"
    )
    assert getattr(first, "auth", None) == "ok", (
        "setup must report auth=ok (plan-sourced: quickstart.md)"
    )
    assert getattr(first, "changed", None) is True, (
        "a first setup that created state must report changed=true"
    )
    creds = home / ".claude" / ".credentials.json"
    assert stat.S_IMODE(creds.lstat().st_mode) == 0o600, (
        "setup must set the credentials file to 0600 (FR-009)"
    )
    assert len(stub.calls) == 1, (
        "setup must make exactly one real probe call once credentials exist"
    )

    snapshot = _tree(home)
    config_before = (data_dir / "config.json").read_bytes()
    config_mtime = (data_dir / "config.json").stat().st_mtime_ns

    second = _call("setup", data_dir, "test-model", IDENTITY)
    assert _code(second) is None and getattr(second, "auth", None) == "ok", (
        f"second run must still be ok: {second!r}"
    )
    assert getattr(second, "changed", None) is False, (
        "a second run must report changed=false (FR-009)"
    )
    assert _tree(home) == snapshot, (
        "a second run must rewrite nothing in the runner home"
    )
    assert (data_dir / "config.json").read_bytes() == config_before, (
        "a second run must not change config.json"
    )
    assert (data_dir / "config.json").stat().st_mtime_ns == config_mtime, (
        "a second run must not rewrite config.json"
    )


@pytest.mark.parametrize(
    ("scenario", "expected"),
    [
        ({"exit": 1, "stderr": "API Error: 401"}, "RUNNER_AUTH_MISSING"),
        ({"exit": 0, "stdout": "Not logged in"}, "RUNNER_AUTH_MISSING"),
        ({"exit": 1, "stderr": "ECONNREFUSED"}, "RUNNER_PROBE_FAILED"),
        ({"exit": 0, "stdout": "something else"}, "RUNNER_PROBE_FAILED"),
    ],
)
def test_setup_outcomes(tmp_path, stub, scenario, expected):
    # FR-009: probe auth failure -> RUNNER_AUTH_MISSING; any other failure -> RUNNER_PROBE_FAILED.
    data_dir, _home = _ready_home(tmp_path)
    stub.scenario(**scenario)
    result = _call("setup", data_dir, "test-model", IDENTITY)
    assert _code(result) == expected, (
        f"probe outcome {scenario} must give {expected}, got {result!r}"
    )
    assert getattr(result, "auth", None) != "ok", (
        "a failed probe must not report auth=ok"
    )


@pytest.mark.parametrize("location", FR010_LOCATIONS)
def test_setup_unsafe_home_names_location_and_writes_nothing(tmp_path, stub, location):
    # FR-009/FR-010: an FR-010 location in the home refuses, naming it; nothing is written into the home.
    data_dir, home = _ready_home(tmp_path)
    _plant(home, location, "dir")
    before = _tree(home)
    result = _call("setup", data_dir, "test-model", IDENTITY)
    assert _code(result) == "RUNNER_HOME_UNSAFE", (
        f"{location} in the home must give RUNNER_HOME_UNSAFE, got {result!r}"
    )
    assert location in _blob(result), f"RUNNER_HOME_UNSAFE must name {location}"
    assert _tree(home) == before, "setup must write nothing into an unsafe runner home"
    assert stub.calls == [], "setup must not probe an unsafe runner home"


# --- T175: regression pins for behaviour setup/probe already have (FR-009) ------------------------


@pytest.mark.parametrize(
    "content", ["{not json", "", "[]", '"x"'], ids=["bad-json", "empty", "list", "string"]
)
def test_setup_refuses_malformed_claude_json_and_leaves_it_unchanged(
    tmp_path, stub, content
):
    # A malformed or non-object .claude.json is refused as INVALID_FIELD (.claude.json), never rewritten.
    data_dir, home = _ready_home(tmp_path)
    path = home / ".claude.json"
    path.write_text(content)
    before = path.read_bytes()
    result = _call("setup", data_dir, "test-model", IDENTITY)
    assert _code(result) == "INVALID_FIELD", (
        f"a .claude.json of {content!r} must be refused with INVALID_FIELD, got {result!r}"
    )
    assert getattr(result, "field", None) == ".claude.json", (
        f"the refusal must name the field .claude.json, got {result!r}"
    )
    assert path.read_bytes() == before, "a refused .claude.json must be left byte-identical"
    assert stub.calls == [], "setup must not probe after refusing .claude.json"


def test_setup_trust_flag_keyed_by_realpath_of_runners_dir(tmp_path, stub):
    # The trust flag is written under exactly realpath(<data dir>/runners), symlinks resolved.
    real = tmp_path / "real-data"
    real.mkdir()
    link = tmp_path / "link-data"
    link.symlink_to(real)
    _call("setup", link, "test-model", IDENTITY)
    state = json.loads((real / "runner-home" / ".claude.json").read_text())
    expected = os.path.realpath(link / "runners")
    assert expected != str(link / "runners"), "test setup: realpath must differ from the raw path"
    trusted = [
        p for p, v in state["projects"].items() if v.get("hasTrustDialogAccepted") is True
    ]
    assert trusted == [expected], (
        f"trust flag must be under exactly {expected!r}, got {trusted!r}"
    )


def test_setup_uses_the_configured_runner_home(tmp_path, stub):
    # FR-009 / data-model.md config.json: a runner_home already in config.json is the home setup acts on.
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    custom = tmp_path / "elsewhere" / "my-home"
    custom.mkdir(parents=True)
    custom.chmod(0o755)
    (data_dir / "config.json").write_text(json.dumps({"runner_home": str(custom)}))
    default = data_dir / "runner-home"

    # An FR-010 location in the configured home is refused, naming it (FR-009/FR-010).
    _plant(custom, ".ssh", "dir")
    unsafe = _call("setup", data_dir, "test-model", IDENTITY)
    assert _code(unsafe) == "RUNNER_HOME_UNSAFE", (
        f"an unsafe configured home must be refused, got {unsafe!r}"
    )
    assert ".ssh" in _blob(unsafe), "the refusal must name the location in the configured home"
    assert not (custom / ".gitconfig").exists(), "nothing may be written into an unsafe configured home"
    assert not default.exists(), "setup must not create <data dir>/runner-home"
    (custom / ".ssh").rmdir()

    result = _call("setup", data_dir, "test-model", IDENTITY)

    assert _code(result) == "RUNNER_AUTH_MISSING", (
        f"no credentials in the configured home must give RUNNER_AUTH_MISSING, got {result!r}"
    )
    assert f"HOME={custom} " in _blob(result) or f"HOME={custom}\n" in _blob(result), (
        f"the sign-in step must name the configured home {custom}, got {_blob(result)!r}"
    )
    assert not default.exists(), (
        "setup must not create <data dir>/runner-home when config.json names another home"
    )
    assert stat.S_IMODE(custom.stat().st_mode) == 0o700, (
        "setup must make the configured runner home 0700"
    )
    listed = subprocess.run(
        ["git", "config", "--file", str(custom / ".gitconfig"), "--list"],
        capture_output=True,
        text=True,
    ).stdout.splitlines()
    assert sorted(listed) == ["user.email=ada@example.test", "user.name=Ada Tester"], (
        f"the configured home must get the .gitconfig, got {listed!r}"
    )
    state = json.loads((custom / ".claude.json").read_text())
    assert state.get("hasCompletedOnboarding") is True, (
        "first-run state must be written in the configured home"
    )
    config = json.loads((data_dir / "config.json").read_text())
    assert config.get("runner_home") == str(custom), (
        "setup must keep the configured runner_home in config.json"
    )
    assert stub.calls == [], "no credentials: setup must not start claude"


def test_setup_probe_has_no_model_flag_without_any_model(tmp_path, stub):
    # model=None and no configured default_model: the probe is run without --model.
    data_dir, _home = _ready_home(tmp_path)
    stub.scenario(stdout="READY\n")
    result = _call("setup", data_dir, None, IDENTITY)
    assert _code(result) is None, f"setup with a READY probe must succeed, got {result!r}"
    calls = stub.calls
    assert len(calls) == 1, f"setup must probe exactly once, probed {len(calls)} times"
    assert "--model" not in calls[0]["argv"], (
        f"no model known: probe argv must carry no --model, got {calls[0]['argv']!r}"
    )
