"""Toolchain directories come only from operator configuration (009 FR-010).

The real `sf` handlers and core, a fake runner, and throwaway homes under ``tmp_path``. No command
of an order is ever executed: the run-time case records what would reach the verifier.
"""

import json
from types import SimpleNamespace

import pytest

from software_factory import cli
from software_factory.errors import FactoryError, ReasonCode
from software_factory.hashing import request_hash
from software_factory.runner import Outputs, Poll
from tests.fakes.runner import FakeRunner
from tests.fakes.verifier import FakeVerifier
from tests.integration.test_cli_journey import _git
from tests.support.raw_db import raw

RUNNER_ID = "claude@local"
OPERATOR = "operator"


@pytest.fixture
def installation(tmp_path, monkeypatch):
    for name in ("SF_RUNNER_CONTEXT", "SF_RUNNER_ROOT"):
        monkeypatch.delenv(name, raising=False)
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q")
    (repo / "README.md").write_text("hello\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "c")

    home, data = tmp_path / "pwhome", tmp_path / "state" / "sfhome"
    for location in (".ssh/keys", ".aws/sso", ".config/gh", ".claude", "Library/Keychains"):
        (home / location).mkdir(parents=True)
    (data / "artefacts").mkdir(parents=True)
    sdk, inside_home = tmp_path / "tools" / "sdk", home / "toolchains" / "go"
    sdk.mkdir(parents=True)
    inside_home.mkdir(parents=True)

    def configure(toolchain_dirs):
        (data / "config.json").write_text(
            json.dumps({"default_model": "model-x", "toolchain_dirs": [str(d) for d in toolchain_dirs]})
        )

    log = tmp_path / "runner.jsonl"
    log.touch()
    runner = FakeRunner(log)
    monkeypatch.setattr(cli, "_runners", lambda data_dir, settings: {RUNNER_ID: runner})
    monkeypatch.setenv("SF_HOME", str(data))
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setattr("pwd.getpwuid", lambda uid: SimpleNamespace(pw_dir=str(home), pw_name="sfuser"))
    monkeypatch.chdir(repo)
    configure([sdk])
    return SimpleNamespace(
        tmp=tmp_path, repo=repo, home=home, data=data, sdk=sdk, inside_home=inside_home,
        log=log, runner=runner, configure=configure,
    )


def _sf(capsys, *argv):
    status = cli.main(list(argv))
    out, err = capsys.readouterr()
    fields = dict(line.split("=", 1) for line in out.splitlines() if "=" in line)
    return status, fields, out + err


def _new(capsys):
    status, fields, text = _sf(
        capsys, "order", "new", "--intent", "Add health", "--brief", "Do it",
        "--verify", "true", "--report", "report.md",
    )
    assert status == 0, f"FR-010: setup, order new must create a draft, got {text!r}"
    return fields


def _sealed_request(order_id):
    core = cli._core()
    try:
        return core._store.read_request(order_id)
    finally:
        core._store.close()


def _order_status(data, order_id):
    with raw(data) as conn:
        (status,) = conn.execute("SELECT status FROM orders WHERE order_id=?", (order_id,)).fetchone()
    return status


def test_sealed_and_printed(installation, capsys):
    configured = [installation.sdk, installation.inside_home]
    installation.configure(configured)

    new = _new(capsys)
    printed = new.get("toolchain_dirs", "")
    assert all(str(d) in printed for d in configured), (
        f"FR-010: order new must print the configured toolchain_dirs {configured}, got {new}"
    )

    status, sealed, text = _sf(capsys, "order", "seal", new["order_id"])
    assert status == 0, f"FR-010: a toolchain directory with no credential location must seal, got {text!r}"
    printed = sealed.get("toolchain_dirs", "")
    assert all(str(d) in printed for d in configured), (
        f"FR-010: order seal must print the sealed toolchain_dirs {configured}, got {text!r}"
    )

    request = _sealed_request(new["order_id"])
    assert request.get("toolchain_dirs") == [str(d) for d in configured], (
        f"FR-010: the sealed request must hold the configured toolchain_dirs, got {request.get('toolchain_dirs')}"
    )
    assert request_hash(request) == sealed["request_hash"], (
        "FR-010: the printed hash must be the hash of the request that holds toolchain_dirs"
    )


def test_draft_cannot_set(installation, capsys):
    wanted = installation.tmp / "tools" / "from-the-model"
    wanted.mkdir()
    # A config file inside the checkout is not operator configuration.
    (installation.repo / "config.json").write_text(json.dumps({"toolchain_dirs": [str(wanted)]}))
    order_id = _new(capsys)["order_id"]

    status, _, text = _sf(
        capsys, "order", "new", "--intent", "i", "--brief", "b", "--verify", "true",
        "--report", "report.md", "--toolchain-dirs", str(wanted),
    )
    assert status != 0, f"FR-010: order new must offer no way to set toolchain_dirs, got {text!r}"

    core = cli._core()
    draft = {"toolchain_dirs": [str(wanted)]}
    for attempt in (
        lambda: core.create_order(OPERATOR, draft),
        lambda: core.update_draft(OPERATOR, order_id, draft),
    ):
        with pytest.raises(FactoryError) as refused:
            attempt()
        assert refused.value.code is ReasonCode.INVALID_FIELD, (
            f"FR-010: a draft field toolchain_dirs must be refused, got {refused.value.code}"
        )
    # Free-form parts of a draft are accepted as written, and must have no say either.
    launch = core._store.read_order(order_id)["draft"]["launch_description"]
    core.update_draft(
        OPERATOR, order_id, {"launch_description": {**launch, "toolchain_dirs": [str(wanted)]}}
    )
    core._store.close()

    status, sealed, text = _sf(capsys, "order", "seal", order_id)
    assert status == 0, f"FR-010: setup, the order must seal, got {text!r}"
    request = _sealed_request(order_id)
    assert request.get("toolchain_dirs") == [str(installation.sdk)], (
        "FR-010: the sealed toolchain_dirs must be the operator's configuration only, "
        f"got {request.get('toolchain_dirs')}"
    )
    assert str(wanted) not in sealed.get("toolchain_dirs", ""), (
        f"FR-010: order seal must not print a directory the draft asked for, got {text!r}"
    )


def _link(installation, target):
    link = installation.tmp / "tools" / "innocent-name"
    link.symlink_to(target, target_is_directory=True)
    return link


UNSAFE = {
    "credential-location": lambda i: i.home / ".ssh",
    "inside-credential-location": lambda i: i.home / ".aws" / "sso",
    "holds-credential-location": lambda i: i.home / ".config",
    "claude-sign-in": lambda i: i.home / ".claude",
    "login-keychain": lambda i: i.home / "Library" / "Keychains",
    "other-case": lambda i: i.home / ".SSH",
    "symlink-to-credential-location": lambda i: _link(i, i.home / ".ssh"),
    "data-directory": lambda i: i.data,
    "inside-data-directory": lambda i: i.data / "artefacts",
    "holds-data-directory": lambda i: i.data.parent,
    "data-directory-other-case": lambda i: i.data.parent / i.data.name.upper(),
    "home": lambda i: i.home,
    "symlink-to-home": lambda i: _link(i, i.home),
}


@pytest.mark.parametrize("case", list(UNSAFE))
def test_unsafe_entry_refused(installation, capsys, case):
    order_id = _new(capsys)["order_id"]
    entry = UNSAFE[case](installation)
    installation.configure([installation.sdk, entry])

    status, _, text = _sf(capsys, "order", "seal", order_id)

    assert status == cli.EXIT_REFUSED, (
        f"FR-010: seal must refuse the toolchain directory {entry} ({case}), got exit {status}: {text!r}"
    )
    assert _order_status(installation.data, order_id) == "draft", (
        f"FR-010: a refused seal of {case} must leave the order a draft"
    )
    installation.configure([installation.sdk])
    status, _, text = _sf(capsys, "order", "seal", order_id)
    assert status == 0, f"FR-010: without the unsafe entry the same draft must seal, got {text!r}"


def _sealed_and_finished(installation, capsys, monkeypatch, toolchain_dir):
    """A running order whose run has finished, sealed while `toolchain_dir` was safe."""
    installation.configure([toolchain_dir])
    order_id = _new(capsys)["order_id"]
    status, sealed, text = _sf(capsys, "order", "seal", order_id)
    assert status == 0, f"FR-010: setup, the order must seal, got {text!r}"
    core = cli._core()
    core.dispatch(OPERATOR, order_id, {"request_hash": sealed["request_hash"], "source": "operator_signal"})
    request = core._store.read_request(order_id)
    core._store.close()

    branch, repo, base = request["target_branch"], request["repo"], request["base_sha"]
    head = "c" * 40
    installation.runner.poll_returns(Poll("finished", None))
    installation.runner.collect_returns(Outputs(branch, repo))
    verifier = FakeVerifier(installation.tmp / f"verifier-{order_id}.jsonl")
    verifier.answer("head", (repo, branch), head)
    verifier.answer("is_ancestor", (repo, base, head), True)
    verifier.answer("count_commits", (repo, base, head), 1)
    verifier.answer("file_kind", (repo, head, "report.md"), "file")
    verifier.answer("file_size", (repo, head, "report.md"), 10)
    verifier.answer("read_file", (repo, head, "report.md"), "done\n")
    # Reaching the commands is all that matters here, so they end without a result.
    verifier.answer("run_commands", (order_id,), FactoryError(ReasonCode.CONFINEMENT_UNAVAILABLE))
    monkeypatch.setattr(cli, "LocalGitVerifier", lambda *args, **kwargs: verifier)
    return order_id, verifier


@pytest.mark.parametrize("target", ["credential-location", "data-directory", "home"])
def test_unsafe_entry_refused_at_run_time(installation, capsys, monkeypatch, target):
    control, verifier = _sealed_and_finished(installation, capsys, monkeypatch, installation.sdk)
    _, _, text = _sf(capsys, "order", "status", control)
    assert verifier.run_commands_count(control) == 1, (
        f"FR-010: setup, with a safe toolchain directory the commands must be reached, got {text!r}"
    )

    order_id, verifier = _sealed_and_finished(installation, capsys, monkeypatch, installation.sdk)
    # Safe when sealed; by run time the same path leads somewhere it must not.
    installation.sdk.rmdir()
    installation.sdk.symlink_to(UNSAFE[target](installation), target_is_directory=True)

    _, _, text = _sf(capsys, "order", "status", order_id)

    assert verifier.run_commands_count(order_id) == 0, (
        f"FR-010: a sealed toolchain directory that now leads to the {target} must be refused at run "
        f"time, but the commands were started: {text!r}"
    )
    assert _order_status(installation.data, order_id) != "delivered", (
        "FR-010: an order refused at run time must not be delivered"
    )
