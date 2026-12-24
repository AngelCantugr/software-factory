"""`sf order new` and `order seal` refuse a repository that uses a git filter (009 FR-010).

The code is that of 009 contracts/cli-output.md:32; the check is planned at plan.md:69.

The real `sf` handlers and core over a throwaway repository under ``tmp_path``. Git settings are
written as files; nothing here runs ``git config``.
"""

from types import SimpleNamespace

import pytest

from software_factory import cli
from software_factory.errors import FactoryError, ReasonCode
from tests.fakes.runner import FakeRunner
from tests.integration.test_cli_journey import _git
from tests.support.raw_db import raw

OPERATOR = "operator"
CODE = "GIT_FILTER_UNSUPPORTED"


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

    home, data = tmp_path / "pwhome", tmp_path / "sfhome"
    home.mkdir()
    data.mkdir()
    (data / "config.json").write_text('{"default_model": "model-x"}')
    # A filter in the operator's own settings (as `git lfs install` leaves) is not the repository's.
    (home / ".gitconfig").write_text('[filter "lfs"]\n\tclean = cat\n\tsmudge = cat\n')

    log = tmp_path / "runner.jsonl"
    log.touch()
    runner = FakeRunner(log)
    monkeypatch.setattr(cli, "_runners", lambda data_dir, settings: {"claude@local": runner})
    monkeypatch.setenv("SF_HOME", str(data))
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setattr("pwd.getpwuid", lambda uid: SimpleNamespace(pw_dir=str(home), pw_name="sfuser"))
    monkeypatch.chdir(repo)
    return SimpleNamespace(repo=repo, data=data)


def _sf(capsys, *argv):
    status = cli.main(list(argv))
    out, err = capsys.readouterr()
    fields = dict(line.split("=", 1) for line in out.splitlines() if "=" in line)
    return status, fields, out + err


def _new(capsys):
    return _sf(
        capsys, "order", "new", "--intent", "Add health", "--brief", "Do it",
        "--verify", "true", "--report", "report.md",
    )


def _draft(capsys):
    status, fields, text = _new(capsys)
    assert status == 0, f"FR-010: a repository with no filter of its own must be accepted, got {text!r}"
    return fields["order_id"]


def _assert_refused(status, fields, text, command):
    assert (status, fields.get("code")) == (cli.EXIT_REFUSED, CODE), (
        f"FR-010: {command} must refuse the repository with {CODE}, got exit {status}: {text!r}"
    )


def _stored(data):
    with raw(data) as conn:
        return conn.execute("SELECT status FROM orders ORDER BY status").fetchall()


@pytest.mark.parametrize("key", ["clean", "smudge", "process"])
def test_config_filter_refused(installation, capsys, key):
    order_id = _draft(capsys)
    config = installation.repo / ".git" / "config"
    config.write_text(config.read_text() + f'[filter "crypt"]\n\t{key} = cat\n')

    _assert_refused(*_new(capsys), command="order new")
    assert _stored(installation.data) == [("draft",)], (
        "FR-010: a refused order new must create no order"
    )
    _assert_refused(*_sf(capsys, "order", "seal", order_id), command="order seal")
    assert _stored(installation.data) == [("draft",)], (
        "FR-010: a refused seal must leave the order a draft"
    )


@pytest.mark.parametrize("attributes", [".gitattributes", "assets/.gitattributes"])
def test_attribute_filter_refused(installation, capsys, attributes):
    repo = installation.repo
    plain = repo / ".gitattributes"
    plain.write_text("*.txt text eol=lf\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "attributes without a filter")
    order_id = _draft(capsys)

    path = repo / attributes
    path.parent.mkdir(exist_ok=True)
    path.write_text("*.bin filter=lfs -text\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "attributes naming a filter")
    base = (repo / ".git" / "HEAD").read_text().removeprefix("ref: ").strip()
    base_sha = (repo / ".git" / base).read_text().strip()
    # Only the commit still holds the rule: the refusal is about the base commit, not the tree.
    path.unlink()

    _assert_refused(*_new(capsys), command="order new")
    assert _stored(installation.data) == [("draft",)], (
        "FR-010: a refused order new must create no order"
    )

    core = cli._core()
    core.update_draft(OPERATOR, order_id, {"base_sha": base_sha})
    core._store.close()
    _assert_refused(*_sf(capsys, "order", "seal", order_id), command="order seal")
    assert _stored(installation.data) == [("draft",)], (
        "FR-010: a refused seal must leave the order a draft"
    )


def test_unreadable_repository_refused(installation, tmp_path, capsys):
    """Git failing to read a repository is not the same answer as "no repository" (FR-010)."""
    order_id = _draft(capsys)
    plain = tmp_path / "not-a-repository"
    plain.mkdir()
    core = cli._core()
    try:
        accepted = core.create_order(OPERATOR, {"intent": "plain", "repo": str(plain)})
        assert accepted, "FR-010: a directory that is not a git repository has no filter"

        config = installation.repo / ".git" / "config"
        config.write_text(config.read_text() + "[filter\n")
        before = _stored(installation.data)

        # `order new` in the core: the CLI's own HEAD lookup must not be the only thing refusing.
        try:
            core.create_order(OPERATOR, {"intent": "corrupt", "repo": str(installation.repo)})
            refusal = None
        except FactoryError as exc:
            refusal = exc.code
        assert refusal == ReasonCode.INVALID_FIELD, (
            "FR-010: order new must refuse a repository whose .git/config git cannot read, "
            f"got refusal {refusal!r}"
        )
        assert _stored(installation.data) == before, "FR-010: a refused order new creates no order"
    finally:
        core._store.close()

    status, fields, text = _sf(capsys, "order", "seal", order_id)
    assert (status, fields.get("code")) == (cli.EXIT_REFUSED, "INVALID_FIELD"), (
        f"FR-010: order seal must refuse a repository git cannot read, got exit {status}: {text!r}"
    )
    assert _stored(installation.data) == before, "FR-010: a refused seal leaves the order a draft"
