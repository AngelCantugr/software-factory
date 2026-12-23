"""The `sf` parser, printer and exit codes (007 FR-002, FR-006, FR-007).

Seam assumed for the implementer (plan-sourced: contracts/cli.md command table and exit codes):

* ``software_factory.cli.COMMANDS`` is a module-level dict keyed by ``(group, verb)`` tuples such as
  ``("order", "seal")`` or ``("report", "week")``. ``main`` looks the handler up in it at call time.
* A handler is ``handler(args) -> Mapping[str, object]``: ``args`` is the parsed namespace (the order
  commands carry the positional id as ``args.order_id``); the returned mapping is the fixed fields the
  printer shows. A handler signals a refusal by raising ``FactoryError(code)``; any other exception is
  an unexpected failure.
* ``main(argv)`` returns the exit status and prints through ``sys.stdout`` / ``sys.stderr``.
* The data directory is ``$SF_HOME`` (contracts/cli.md).
"""

import json
import re

import pytest

from software_factory import cli
from software_factory.core import OrderCore
from software_factory.errors import FactoryError, ReasonCode
from tests.support.raw_db import raw

# FR-002: the nine commands, each with a valid argument list.
VALID = {
    ("order", "new"): ["order", "new", "--intent", "Do it", "--brief", "Brief text", "--verify", "pytest", "--report", "report.md"],
    ("order", "seal"): ["order", "seal", "ord_0000000000000001"],
    ("order", "dispatch"): ["order", "dispatch", "ord_0000000000000001"],
    ("order", "status"): ["order", "status", "ord_0000000000000001"],
    ("order", "teardown"): ["order", "teardown", "ord_0000000000000001"],
    ("order", "cancel"): ["order", "cancel", "ord_0000000000000001"],
    ("order", "list"): ["order", "list"],
    ("report", "week"): ["report", "week"],
    ("runner", "setup"): ["runner", "setup"],
}
ORDER_ID_COMMANDS = ["seal", "dispatch", "status", "teardown", "cancel"]
FIELDS = {"order_id": "ord_0000000000000001", "status": "sealed", "request_hash": "ab12cd34ef56"}


def _tree(root):
    """Every path under root with its bytes (None for a directory)."""
    return {
        str(p.relative_to(root)): (p.read_bytes() if p.is_file() else None)
        for p in sorted(root.rglob("*"))
    }


@pytest.fixture
def sf_home(tmp_path, monkeypatch):
    home = tmp_path / "sfhome"
    home.mkdir()
    (home / "sentinel.txt").write_text("untouched")
    monkeypatch.setenv("SF_HOME", str(home))
    return home


def _table():
    table = getattr(cli, "COMMANDS", None)
    assert isinstance(table, dict), (
        "FR-002: software_factory.cli must expose COMMANDS, a dict of (group, verb) -> handler(args) "
        "that main dispatches through"
    )
    return table


class Calls(list):
    """Records (key, args) for every handler call."""


@pytest.fixture
def calls(monkeypatch):
    """Recorder; `.install()` replaces every command's handler with one returning FIELDS."""
    seen = Calls()

    def make(key):
        def handler(args):
            seen.append((key, args))
            return dict(FIELDS)

        return handler

    def install():
        table = _table()
        for key in VALID:
            monkeypatch.setitem(table, key, make(key))

    seen.install = install
    return seen


def _out(capsys):
    captured = capsys.readouterr()
    return captured.out, captured.err


def test_commands_exact_and_usage_exits_64(sf_home, calls, capsys):
    calls.install()
    # FR-002: each of the nine commands parses and reaches its own handler, exit 0.
    for key, argv in VALID.items():
        calls.clear()
        status = cli.main(argv)
        capsys.readouterr()
        assert status == 0, f"FR-002: `sf {' '.join(argv)}` must succeed, got exit {status}"
        assert [k for k, _ in calls] == [key], (
            f"FR-002: `sf {' '.join(argv)}` must call exactly the {key} handler, got {[k for k, _ in calls]}"
        )

    # FR-002 "and no others" / FR-007: unknown subcommands and missing arguments are usage errors (64),
    # print usage, reach no handler, and write nothing to the data directory.
    before = _tree(sf_home)
    bad = [
        ["bogus"],
        ["order"],
        ["order", "frobnicate"],
        ["order", "update", "ord_0000000000000001"],
        ["order", "seal"],
        ["order", "dispatch"],
        ["order", "status"],
        ["order", "teardown"],
        ["order", "cancel"],
        ["order", "new"],
        ["report"],
        ["report", "month"],
        ["runner"],
        ["runner", "probe"],
    ]
    for argv in bad:
        calls.clear()
        status = cli.main(argv)
        out, err = _out(capsys)
        assert status == 64, f"FR-007: `sf {' '.join(argv)}` is a usage error and must exit 64, got {status}"
        assert "usage" in (out + err).lower(), f"FR-007: `sf {' '.join(argv)}` must print usage; got {out + err!r}"
        assert calls == [], f"FR-002: `sf {' '.join(argv)}` must not reach any command handler; got {calls}"
        assert "Traceback" not in out + err, "FR-007: a usage error prints no traceback"
    assert _tree(sf_home) == before, "FR-007: a usage error must write nothing under the data directory"


def test_exit_codes_json_and_no_traceback(sf_home, calls, capsys, monkeypatch):
    calls.install()
    argv = ["order", "seal", "ord_0000000000000001"]

    # FR-006: plain output is only fixed `key=value` lines of the handler's fields.
    assert cli.main(argv) == 0
    out, _ = _out(capsys)
    plain = {}
    for line in out.splitlines():
        if not line.strip():
            continue
        assert re.fullmatch(r"[a-z_]+=\S*", line), f"FR-006: output must be fixed key=value fields; got line {line!r}"
        key, _, value = line.partition("=")
        plain[key] = value
    assert plain == FIELDS, f"FR-006: plain output must show exactly the fixed fields {FIELDS}; got {plain}"

    # FR-006: --json prints one JSON object with the same keys (and values).
    assert cli.main([*argv, "--json"]) == 0
    out, _ = _out(capsys)
    obj = json.loads(out)
    assert isinstance(obj, dict), f"FR-006: --json must print one JSON object; got {out!r}"
    assert set(obj) == set(plain), f"FR-006: --json keys must equal the plain keys {set(plain)}; got {set(obj)}"
    assert {k: str(v) for k, v in obj.items()} == plain, "FR-006: --json values must equal the plain values"

    # FR-007: a refusal prints its code and exits 2, with no traceback.
    def refuse(args):
        raise FactoryError(ReasonCode.INVALID_TRANSITION)

    monkeypatch.setitem(_table(), ("order", "seal"), refuse)
    assert cli.main(argv) == 2, "FR-007: a refusal must exit 2"
    out, err = _out(capsys)
    assert "INVALID_TRANSITION" in out + err, f"FR-007: the refusal code must be printed; got {out + err!r}"
    assert "Traceback" not in out + err, "FR-007: a refusal prints no traceback"

    assert cli.main([*argv, "--json"]) == 2, "FR-007: a refusal under --json must also exit 2"
    out, err = _out(capsys)
    assert "INVALID_TRANSITION" in out + err, f"FR-007: --json refusal must print the code; got {out + err!r}"

    # FR-007: any other failure exits 1 and prints no traceback or exception text (and, FR-006, never
    # runner or transcript text carried by the exception).
    def explode(args):
        raise RuntimeError("SECRET-TRANSCRIPT-TEXT from the runner")

    monkeypatch.setitem(_table(), ("order", "seal"), explode)
    assert cli.main(argv) == 1, "FR-007: an unexpected exception must exit 1"
    out, err = _out(capsys)
    combined = out + err
    assert "Traceback" not in combined, f"FR-007: no traceback may be printed; got {combined!r}"
    assert "SECRET-TRANSCRIPT-TEXT" not in combined, f"FR-007/FR-006: no exception text may be printed; got {combined!r}"
    assert "RuntimeError" not in combined, f"FR-007: no exception type text may be printed; got {combined!r}"

    # The same holds with --json.
    assert cli.main([*argv, "--json"]) == 1
    out, err = _out(capsys)
    assert "Traceback" not in out + err and "SECRET-TRANSCRIPT-TEXT" not in out + err, (
        f"FR-007: --json failure must print no traceback or exception text; got {out + err!r}"
    )


SEED_FIELDS = {
    "intent": "Add a health endpoint",
    "brief": "Implement GET /health returning 200.",
    "repo": "example/service",
    "base_sha": "a" * 40,
    "runner_id": "stub",
    "launch_description": {"model": "model-x", "args": ["--fast"]},
    "deliverable_predicate": {
        "branch": "factory/x",
        "min_commits_past_base": 1,
        "verify": [{"cmd": "pytest", "expect": "0"}],
        "tasks": ["T1"],
        "pr": "optional",
        "report_path": "report.md",
    },
    "memories": [],
    "conventions": "use ruff",
}


def _files(root):
    """File names under root, ignoring SQLite's transient -wal/-shm/-journal companions."""
    return sorted(
        str(p.relative_to(root))
        for p in root.rglob("*")
        if not p.name.endswith(("-wal", "-shm", "-journal"))
    )


def _counts(root):
    with raw(root) as conn:
        return tuple(conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in ("orders", "events"))


@pytest.mark.parametrize("verb", ORDER_ID_COMMANDS)
def test_unknown_order_id_on_every_command(verb, tmp_path, monkeypatch, capsys, stub_runner):
    # FR-007 + edge case "unknown order id": through the real handlers (no patching), an id the store
    # does not hold prints ORDER_NOT_FOUND, exits 2 and writes nothing.
    # Seam assumed (plan-sourced, contracts/cli.md "Data directory"): the store lives directly in the
    # data directory $SF_HOME (factory.db there), opened lazily inside the handler, never by main itself.
    home = tmp_path / "sfhome"
    core = OrderCore(home, {"stub": stub_runner})
    existing = core.create_order("model", dict(SEED_FIELDS))
    del core
    monkeypatch.setenv("SF_HOME", str(home))
    files_before = _files(home)
    counts_before = _counts(home)
    assert counts_before[0] == 1 and counts_before[1] >= 1, "test setup: one seeded order with its created event"
    unknown = "ord_ffffffffffffffff"
    assert unknown != existing

    status = cli.main(["order", verb, unknown])

    out, err = capsys.readouterr()
    combined = out + err
    assert status == 2, f"FR-007: `sf order {verb}` on an unknown id must exit 2, got {status}: {combined!r}"
    assert "ORDER_NOT_FOUND" in combined, f"FR-007: `sf order {verb}` must print ORDER_NOT_FOUND; got {combined!r}"
    assert "Traceback" not in combined, "FR-007: no traceback"
    assert _counts(home) == counts_before, f"FR-007: `sf order {verb}` on an unknown id must add no order or event rows"
    assert _files(home) == files_before, f"FR-007: `sf order {verb}` on an unknown id must create no new files"


# ---------------------------------------------------------------------------------------------------
# `sf order new` / `sf order seal` through the real handlers (007 FR-002, FR-003).
#
# Plan-sourced seams: the data directory is $SF_HOME with the store at <data dir>/factory.db and
# `config.json` beside it (contracts/cli.md "Data directory"); a refusal prints `code=<CODE>` (and
# `field=<name>` where the code names one) and exits 2; usage exits 64. Time-limit default 21600 and
# maximum 86400 are spec 005 FR-008 (the core's limits the order CLI must not widen).
# ---------------------------------------------------------------------------------------------------
import hashlib  # noqa: E402
import os  # noqa: E402
import subprocess  # noqa: E402
from pathlib import Path  # noqa: E402
from types import SimpleNamespace  # noqa: E402

KIB256 = 256 * 1024
SECRET = "ghp_" + "x" * 30  # matches spec 001's github-token pattern


def _git(cwd, *argv):
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com",
        "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.com",
        "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_SYSTEM": "/dev/null",
    }
    done = subprocess.run(
        ["git", "-c", "commit.gpgsign=false", *argv], cwd=cwd, env=env, check=True, capture_output=True, text=True
    )
    return done.stdout.strip()


def _commit_all(repo, message="c"):
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", message)
    return _git(repo, "rev-parse", "HEAD")


@pytest.fixture
def world(tmp_path, monkeypatch, stub_runner):
    """A temp git repo at HEAD `sha` as cwd, a data dir holding one seeded order and a config.json."""
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q")
    (repo / "README.md").write_text("hello\n")
    sha = _commit_all(repo)
    home = tmp_path / "sfhome"
    core = OrderCore(home, {"stub": stub_runner})
    core.create_order("model", dict(SEED_FIELDS))
    del core
    (home / "config.json").write_text(
        json.dumps({"default_model": "model-x", "runner_home": str(tmp_path / "runner-home")})
    )
    monkeypatch.setenv("SF_HOME", str(home))
    monkeypatch.chdir(repo)
    return SimpleNamespace(repo=repo, home=home, sha=sha, tmp=tmp_path, counts=_counts(home))


def _kv(out):
    fields = {}
    for line in out.splitlines():
        if line.strip():
            assert re.fullmatch(r"[a-z_]+=\S*", line), f"FR-006: output must be key=value lines; got {line!r}"
            key, _, value = line.partition("=")
            fields[key] = value
    return fields


def _sf(capsys, *argv):
    status = cli.main(list(argv))
    out, err = capsys.readouterr()
    assert "Traceback" not in out + err, "FR-007: no traceback"
    return status, _kv(out), out + err


def _orders(world):
    """order_id -> (status, draft dict or None) for every order in the store, read raw."""
    with raw(world.home) as conn:
        rows = conn.execute("SELECT order_id, status, draft FROM orders").fetchall()
    return {oid: (status, json.loads(draft) if draft else None) for oid, status, draft in rows}


def _new_order(world, fields):
    """The single order `order new` added to the seeded store: (order_id, status, draft)."""
    orders = _orders(world)
    assert len(orders) == world.counts[0] + 1, f"FR-003: exactly one order must have been created; store holds {len(orders)}"
    assert fields["order_id"] in orders, f"FR-003: printed order_id {fields.get('order_id')!r} must be in the store"
    status, draft = orders[fields["order_id"]]
    return fields["order_id"], status, draft


def _refused(world, capsys, argv, code, field=None):
    status, fields, text = _sf(capsys, *argv)
    assert status == 2, f"FR-003: `sf {' '.join(argv)}` must be refused with exit 2, got {status}: {text!r}"
    assert fields.get("code") == code, f"FR-003: `sf {' '.join(argv)}` must print code={code}; got {text!r}"
    if field is not None:
        assert fields.get("field") == field, f"FR-003: the refusal must name field={field}; got {text!r}"
    assert _counts(world.home) == world.counts, f"FR-003: a refused `order new` must create no order or event (code {code})"


NEW = ["order", "new", "--intent", "T", "--brief", "B", "--verify", "V", "--report", "report.md"]


def test_order_new_creates_draft(world, capsys):
    # FR-003 / US1 scenario 1: a clean tree at HEAD C.
    status, fields, text = _sf(capsys, *NEW)
    assert status == 0, f"FR-003: `order new` must succeed, got {status}: {text!r}"
    assert re.fullmatch(r"ord_[0-9a-f]{16}", fields.get("order_id", "")), f"FR-003: must print order_id; got {fields}"
    assert fields.get("status") == "draft", f"FR-003: must print status=draft; got {fields}"
    assert fields.get("base_sha") == world.sha, f"FR-003: base_sha must be HEAD {world.sha}; got {fields.get('base_sha')}"
    assert fields.get("uncommitted_changes") == "false", f"FR-003: clean tree must print uncommitted_changes=false; got {fields}"
    order_id, stored_status, draft = _new_order(world, fields)
    assert stored_status == "draft", "FR-003: the stored order must be a draft"
    assert draft["base_sha"] == world.sha, "FR-003: the draft records base_sha = HEAD"
    assert draft["intent"] == "T" and draft["brief"] == "B", f"FR-003: intent and brief recorded; got {draft}"
    assert draft["runner_id"] == "claude@local", f"FR-003: default runner claude@local; got {draft.get('runner_id')}"
    assert draft["launch_description"]["model"] == "model-x", "FR-003: model defaults to the config's default_model"
    assert [v["cmd"] for v in draft["deliverable_predicate"]["verify"]] == ["V"], "FR-003: verify command recorded in the predicate"
    assert draft["deliverable_predicate"]["min_commits_past_base"] == 1, "FR-003: predicate wants at least one commit past base"
    assert Path(draft["repo"]).resolve() == world.repo.resolve(), "FR-003: the repository is the working tree's root"

    # --model overrides the configured default.
    status, fields, text = _sf(capsys, *NEW, "--model", "model-y")
    assert status == 0, f"FR-003: --model must be accepted: {text!r}"
    assert _orders(world)[fields["order_id"]][1]["launch_description"]["model"] == "model-y", "FR-003: --model overrides default_model"

    # --from freezes the file content into the brief at creation.
    content = "Line one\n  indented line two\n\nlast line\n"
    (world.repo / "brief.md").write_text(content)
    sha2 = _commit_all(world.repo)
    status, fields, text = _sf(capsys, "order", "new", "--intent", "T", "--from", "brief.md", "--verify", "V", "--report", "report.md")
    assert status == 0, f"FR-003: --from a file inside the tree must succeed: {text!r}"
    assert fields["uncommitted_changes"] == "false" and fields["base_sha"] == sha2
    (world.repo / "brief.md").write_text("changed afterwards\n")
    assert _orders(world)[fields["order_id"]][1]["brief"] == content, "FR-003: --from must freeze the exact file text into the brief"

    # A dirty tree is not refused, and says so (the tracked file was just edited).
    status, fields, text = _sf(capsys, *NEW)
    assert status == 0, f"FR-003: a dirty tree is not refused: {text!r}"
    assert fields["uncommitted_changes"] == "true", f"FR-003: dirty tree must print uncommitted_changes=true; got {fields}"
    assert fields["base_sha"] == sha2, "FR-003: base_sha stays the HEAD commit when the tree is dirty"


def test_order_new_brief_source_runner_and_time_limit(world, capsys):
    # FR-003: exactly one brief source; both, or neither, is usage: exit 64, usage printed, nothing created.
    (world.repo / "brief.md").write_text("text")
    for extra in (["--brief", "B", "--from", "brief.md"], []):
        status, fields, text = _sf(capsys, "order", "new", "--intent", "T", "--verify", "V", "--report", "report.md", *extra)
        assert status == 64, f"FR-003: {extra or 'no source'} must exit 64, got {status}: {text!r}"
        assert "usage" in text.lower(), f"FR-003: usage must be printed; got {text!r}"
        assert _counts(world.home) == world.counts, "FR-003: a usage error creates nothing"

    # FR-003: --runner is recorded.
    status, fields, text = _sf(capsys, *NEW, "--runner", "other@local")
    assert status == 0, f"FR-003: --runner accepted: {text!r}"
    assert _orders(world)[fields["order_id"]][1]["runner_id"] == "other@local", "FR-003: --runner R is recorded"

    # FR-003: --time-limit is recorded; spec 005 FR-008 (plan-sourced) allows 1..86400, checked by the core at seal.
    for limit in (1, 3600, 86400):
        status, fields, text = _sf(capsys, *NEW, "--time-limit", str(limit))
        assert status == 0, f"FR-003: --time-limit {limit} is within 1..86400: {text!r}"
        recorded = _orders(world)[fields["order_id"]][1]["launch_description"].get("time_limit_seconds")
        assert recorded == limit and type(recorded) is int, f"FR-003: --time-limit {limit} recorded as a whole number; got {recorded!r}"
        status, _, text = _sf(capsys, "order", "seal", fields["order_id"])
        assert status == 0, f"FR-003: a draft with --time-limit {limit} must seal; got {status}: {text!r}"
        assert _request_body(world, fields["order_id"])["launch_description"]["time_limit_seconds"] == limit, (
            f"FR-003: the sealed request carries the recorded limit {limit}"
        )

    # Default: spec 005 FR-008 (plan-sourced) seals a draft that names none with 21600.
    status, fields, text = _sf(capsys, *NEW)
    assert status == 0, f"FR-003: order new without --time-limit must succeed: {text!r}"
    default = _orders(world)[fields["order_id"]][1]["launch_description"].get("time_limit_seconds")
    assert default in (None, 21600), f"FR-003: the draft stores no limit or the default 21600; got {default!r}"
    status, _, text = _sf(capsys, "order", "seal", fields["order_id"])
    assert status == 0, f"FR-003: the default draft must seal: {text!r}"
    assert _request_body(world, fields["order_id"])["launch_description"]["time_limit_seconds"] == 21600, (
        "FR-003: the sealed default time limit is spec 005's 21600"
    )

    # Out of range (above 86400, below 1): `order new` records the draft; the core refuses at seal
    # (spec 005 FR-008 "refused at seal") with INVALID_FIELD naming the limit; nothing is sealed.
    for bad in ("86401", "0", "-5"):
        status, fields, text = _sf(capsys, *NEW, "--time-limit", bad)
        assert status == 0, f"FR-003: `order new --time-limit {bad}` records a draft (the core checks at seal); got {status}: {text!r}"
        order_id = fields["order_id"]
        status, refused, text = _sf(capsys, "order", "seal", order_id)
        assert status == 2, f"FR-003: sealing --time-limit {bad} must be refused (exit 2); got {status}: {text!r}"
        assert refused.get("code") == "INVALID_FIELD", f"FR-003: the core's INVALID_FIELD expected for {bad}; got {text!r}"
        assert refused.get("field") == "launch_description.time_limit_seconds", f"FR-003: the refusal names the limit; got {text!r}"
        assert _orders(world)[order_id][0] == "draft", f"FR-003: a refused seal leaves the order a draft ({bad})"
        assert _request_body(world, order_id) is None, f"FR-003: nothing is sealed for --time-limit {bad}"


def test_order_new_source_refusals(world, capsys):
    repo = world.repo
    # A URL.
    _refused(world, capsys, ["order", "new", "--intent", "T", "--from", "https://example.com/brief.md", "--verify", "V", "--report", "report.md"], "UNSUPPORTED_SOURCE")
    # A path outside the repository.
    outside = world.tmp / "outside.md"
    outside.write_text("outside text")
    _refused(world, capsys, ["order", "new", "--intent", "T", "--from", str(outside), "--verify", "V", "--report", "report.md"], "INVALID_SOURCE")
    _refused(world, capsys, ["order", "new", "--intent", "T", "--from", "../outside.md", "--verify", "V", "--report", "report.md"], "INVALID_SOURCE")
    # A symlink, even one that points at a regular file inside the repository.
    (repo / "real.md").write_text("real text")
    (repo / "link.md").symlink_to(repo / "real.md")
    _refused(world, capsys, ["order", "new", "--intent", "T", "--from", "link.md", "--verify", "V", "--report", "report.md"], "INVALID_SOURCE")
    # A missing file.
    _refused(world, capsys, ["order", "new", "--intent", "T", "--from", "nope.md", "--verify", "V", "--report", "report.md"], "SOURCE_NOT_FOUND")
    # 256 KiB + 1 byte.
    (repo / "big.md").write_bytes(b"a" * (KIB256 + 1))
    _refused(world, capsys, ["order", "new", "--intent", "T", "--from", "big.md", "--verify", "V", "--report", "report.md"], "SOURCE_TOO_LARGE")
    # Exactly 256 KiB is accepted and frozen whole.
    (repo / "edge.md").write_bytes(b"a" * KIB256)
    status, fields, text = _sf(capsys, "order", "new", "--intent", "T", "--from", "edge.md", "--verify", "V", "--report", "report.md")
    assert status == 0, f"FR-003: exactly 256 KiB must be accepted; got {status}: {text!r}"
    assert _orders(world)[fields["order_id"]][1]["brief"] == "a" * KIB256, "FR-003: the 256 KiB file is frozen whole"


def test_order_new_field_refusals(world, capsys, monkeypatch):
    repo = world.repo
    (repo / "empty.md").write_text("")
    # Empty --from file, and an empty typed brief: MISSING_FIELD brief.
    _refused(world, capsys, ["order", "new", "--intent", "T", "--from", "empty.md", "--verify", "V", "--report", "report.md"], "MISSING_FIELD", "brief")
    _refused(world, capsys, ["order", "new", "--intent", "T", "--brief", "", "--verify", "V", "--report", "report.md"], "MISSING_FIELD", "brief")
    # No --intent although a source and a verify command are given: a refusal, not a usage error.
    _refused(world, capsys, ["order", "new", "--brief", "B", "--verify", "V", "--report", "report.md"], "MISSING_FIELD", "intent")
    # No --verify although intent and source are given.
    _refused(world, capsys, ["order", "new", "--intent", "T", "--brief", "B", "--report", "report.md"], "MISSING_FIELD", "verify")
    # No --model and none configured.
    (world.home / "config.json").write_text(json.dumps({"runner_home": str(world.tmp / "runner-home")}))
    _refused(world, capsys, NEW, "MISSING_FIELD", "model")
    (world.home / "config.json").write_text(json.dumps({"default_model": "model-x"}))
    # A directory that is not a git repository.
    plain = world.tmp / "plain"
    plain.mkdir()
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(world.tmp))
    monkeypatch.chdir(plain)
    _refused(world, capsys, NEW, "INVALID_FIELD", "repo")
    # A repository with no commits.
    fresh = world.tmp / "fresh"
    fresh.mkdir()
    _git(fresh, "init", "-q")
    monkeypatch.chdir(fresh)
    _refused(world, capsys, NEW, "INVALID_FIELD", "repo")


def _request_body(world, order_id):
    with raw(world.home) as conn:
        rows = conn.execute("SELECT body FROM requests WHERE order_id=?", (order_id,)).fetchall()
    return json.loads(rows[0][0]) if rows else None


def test_order_seal_prints_hash_and_refuses_secrets(world, capsys):
    # FR-002 / US1 scenario 2: seal a draft made by `order new`.
    status, fields, text = _sf(capsys, *NEW)
    assert status == 0, f"setup: order new must succeed: {text!r}"
    order_id = fields["order_id"]
    status, sealed, text = _sf(capsys, "order", "seal", order_id)
    assert status == 0, f"FR-002: `order seal` must succeed, got {status}: {text!r}"
    assert sealed.get("order_id") == order_id and sealed.get("status") == "sealed", f"FR-002: prints order_id and status=sealed; got {sealed}"
    printed = sealed.get("request_hash", "")
    assert re.fullmatch(r"sha256:[0-9a-f]{64}", printed), f"FR-002: must print request_hash; got {printed!r}"
    body = _request_body(world, order_id)
    assert body is not None, "FR-002: sealing stores the request"
    covered = {k: v for k, v in body.items() if k != "request_hash"}
    canonical = json.dumps(covered, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
    assert printed == "sha256:" + hashlib.sha256(canonical).hexdigest(), "FR-002: the printed hash is the hash of the sealed request"
    assert _orders(world)[order_id][0] == "sealed", "FR-002: the stored order is sealed"

    # A secret pattern is refused at seal, whether typed or read from a --from file; the order stays a draft.
    (world.repo / "secret.md").write_text(f"Use this token: {SECRET}\n")
    _commit_all(world.repo)
    for source in (["--brief", f"token {SECRET}"], ["--from", "secret.md"]):
        status, fields, text = _sf(capsys, "order", "new", "--intent", "T", *source, "--verify", "V", "--report", "report.md")
        assert status == 0, f"edge case 'secret pattern': the secret is only refused at seal, not at new; got {status}: {text!r}"
        secret_id = fields["order_id"]
        status, refused, text = _sf(capsys, "order", "seal", secret_id)
        assert status == 2, f"FR-002: sealing a brief with a secret must be refused (exit 2); got {status}: {text!r}"
        assert refused.get("code") == "SECRET_IN_BRIEF", f"FR-002: spec 001's SECRET_IN_BRIEF expected for {source[0]}; got {text!r}"
        assert SECRET not in text, "FR-006: the secret itself must never be printed"
        assert _orders(world)[secret_id][0] == "draft", "FR-002: a refused seal leaves the order a draft"
        assert _request_body(world, secret_id) is None, "FR-002: a refused seal stores no sealed request"


def test_order_new_contract_pins(world, capsys):
    # FR-003 contract pins (T195): behaviour of `order new` that its approved tests left unpinned.
    # The stored predicate carries `pr: optional`, and sealing fills the branch from the target branch.
    status, fields, text = _sf(capsys, *NEW)
    assert status == 0, f"FR-003: `order new` must succeed, got {status}: {text!r}"
    order_id, _, draft = _new_order(world, fields)
    assert draft["deliverable_predicate"].get("pr") == "optional", (
        f"FR-003: the stored predicate must carry pr=optional; got {draft['deliverable_predicate']}"
    )
    status, _, text = _sf(capsys, "order", "seal", order_id)
    assert status == 0, f"FR-003: the draft must seal: {text!r}"
    sealed_predicate = _request_body(world, order_id)["deliverable_predicate"]
    assert sealed_predicate.get("branch") == f"factory/{order_id}", (
        f"FR-003: the sealed predicate branch must be factory/<order id>; got {sealed_predicate}"
    )
    assert sealed_predicate.get("pr") == "optional", f"FR-003: sealing keeps pr=optional; got {sealed_predicate}"
    world.counts = _counts(world.home)

    # An untracked file alone (no tracked change) makes the tree uncommitted.
    (world.repo / "untracked.txt").write_text("new")
    status, fields, text = _sf(capsys, *NEW)
    assert status == 0, f"FR-003: an untracked file is not refused: {text!r}"
    assert fields.get("uncommitted_changes") == "true", (
        f"FR-003: an untracked file alone must print uncommitted_changes=true; got {fields}"
    )
    world.counts = _counts(world.home)

    # A --from path through a symlinked directory that points outside the repository.
    outside_dir = world.tmp / "outside-dir"
    outside_dir.mkdir()
    (outside_dir / "brief.md").write_text("outside text")
    (world.repo / "linkdir").symlink_to(outside_dir, target_is_directory=True)
    _refused(world, capsys, ["order", "new", "--intent", "T", "--from", "linkdir/brief.md", "--verify", "V", "--report", "report.md"], "INVALID_SOURCE")

    # An explicitly empty --runner is not the default runner: MISSING_FIELD runner.
    _refused(world, capsys, [*NEW, "--runner", ""], "MISSING_FIELD", "runner")


# --- runner setup (T123) ---------------------------------------------------------------------------

SETUP_ASK = "Bash(sf order dispatch:*)"
# contracts/runner-hardening.md "Setup": the one sign-in step, whitespace-normalised because the comment
# column depends on the length of the printed home.
SIGN_IN_LINES = (
    "claude # sign in when asked, then /exit",
    '# if macOS shows "Keychain Not Found", click Cancel, never "Reset To Defaults"',
)


def _squash(text):
    return " ".join(text.split())


def _setup_world(tmp_path, monkeypatch, *, credentials=True, probe=None):
    """A data dir and a fake password-database home; the real `claude` is never run (probe is replaced)."""
    from software_factory import runner_home

    sf = tmp_path / "sfhome"
    sf.mkdir()
    pw_home = tmp_path / "pwhome"
    pw_home.mkdir()
    wrong_home = tmp_path / "wronghome"
    wrong_home.mkdir()
    runner = sf / "runner-home"
    if credentials:
        (runner / ".claude").mkdir(parents=True)
        cred = runner / ".claude" / ".credentials.json"
        cred.write_text("{}")
        cred.chmod(0o600)
    gitconfig = tmp_path / "gitconfig"
    gitconfig.write_text("[user]\n\tname = T\n\temail = t@example.com\n")
    monkeypatch.setenv("SF_HOME", str(sf))
    monkeypatch.setenv("HOME", str(wrong_home))
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(gitconfig))
    monkeypatch.setattr(
        "pwd.getpwuid", lambda uid: SimpleNamespace(pw_dir=str(pw_home), pw_name="sfuser")
    )
    probed = []

    def fake_probe(home, model, *rest, **kw):
        probed.append((str(home), model))
        return probe

    monkeypatch.setattr(runner_home, "probe", fake_probe)
    return SimpleNamespace(sf=sf, pw_home=pw_home, runner=runner, probed=probed, wrong_home=wrong_home)


def _run_setup(capsys, *argv):
    status = cli.main(["runner", "setup", *argv])
    out, err = capsys.readouterr()
    assert "Traceback" not in out + err, "FR-007: no traceback"
    return status, out + err


def _printed(text):
    return dict(line.split("=", 1) for line in text.splitlines() if re.fullmatch(r"[a-z_]+=\S*", line))


def test_runner_setup_fields_and_refusals(tmp_path, monkeypatch, capsys):
    from software_factory.cli_codes import CliCode
    from software_factory.runner_home import Refusal

    # Created and authenticated: exit 0, the four fields (FR-009), the ask rule written under the
    # password-database home and never under HOME (FR-004).
    (tmp_path / "ok").mkdir()
    w = _setup_world(tmp_path / "ok", monkeypatch)
    status, text = _run_setup(capsys, "--model", "model-x")
    fields = _printed(text)
    assert status == 0, f"FR-009: `runner setup` on a good home must exit 0, got {status}: {text!r}"
    assert fields.get("runner_home") == str(w.runner), f"FR-009: runner_home must be printed; got {text!r}"
    assert fields.get("default_model") == "model-x", f"FR-009: default_model must be printed; got {text!r}"
    assert fields.get("user_settings_changed") == "true", f"FR-004: the first run writes the ask rule; got {text!r}"
    assert fields.get("auth") == "ok", f"FR-009: auth=ok after a good probe; got {text!r}"
    assert w.probed and w.probed[0][1] == "model-x", f"FR-009: the probe must run with --model; got {w.probed}"
    written = json.loads((w.pw_home / ".claude" / "settings.json").read_text())
    assert SETUP_ASK in written["permissions"]["ask"], f"FR-004: the ask rule must be installed; got {written}"
    assert not (w.wrong_home / ".claude").exists(), "FR-004: HOME is never used for the user-scope file"

    # Re-run with nothing changed: still exit 0, user_settings_changed=false.
    status, text = _run_setup(capsys, "--model", "model-x")
    fields = _printed(text)
    assert status == 0, f"FR-009: a re-run with nothing changed must exit 0, got {status}: {text!r}"
    assert fields.get("user_settings_changed") == "false", f"FR-004: a re-run changes nothing; got {text!r}"
    assert fields.get("auth") == "ok", f"FR-009: auth=ok on re-run; got {text!r}"

    # RUNNER_AUTH_MISSING prints the sign-in step verbatim (contracts/runner-hardening.md "Setup").
    (tmp_path / "auth").mkdir()
    w = _setup_world(tmp_path / "auth", monkeypatch, credentials=False)
    status, text = _run_setup(capsys)
    assert status == 2, f"FR-009: RUNNER_AUTH_MISSING is a refusal (exit 2), got {status}: {text!r}"
    assert _printed(text).get("code") == "RUNNER_AUTH_MISSING", f"FR-009: must print the code; got {text!r}"
    squashed = _squash(text)
    assert f"HOME={w.runner} {SIGN_IN_LINES[0]}" in squashed, (
        f"FR-009: the sign-in command for the runner home must be printed verbatim; got {text!r}"
    )
    assert SIGN_IN_LINES[1] in squashed, f"FR-009: the Keychain note must be printed verbatim; got {text!r}"

    # The remaining refusals all exit 2 and print their fixed code.
    def refused(name, code, setup, req="FR-009"):
        (tmp_path / name).mkdir()
        w = _setup_world(tmp_path / name, monkeypatch, **setup.get("world", {}))
        if "prepare" in setup:
            setup["prepare"](w)
        status, text = _run_setup(capsys)
        assert status == 2, f"{req}: {code} must exit 2, got {status}: {text!r}"
        assert _printed(text).get("code") == code, f"{req}: must print code={code}; got {text!r}"
        assert "auth=ok" not in text, f"{req}: a refusal must not report auth=ok; got {text!r}"
        return w

    refused(
        "probe",
        "RUNNER_PROBE_FAILED",
        {"world": {"probe": Refusal(CliCode.RUNNER_PROBE_FAILED)}},
    )
    refused("unsafe", "RUNNER_HOME_UNSAFE", {"prepare": lambda w: (w.runner / ".ssh").mkdir(parents=True)})

    def conflict(w):
        path = w.pw_home / ".claude" / "settings.json"
        path.parent.mkdir()
        path.write_text(json.dumps({"permissions": {"allow": ["Bash(uv run:*)"]}}))

    refused("conflict", "PROMPT_RULE_CONFLICT", {"prepare": conflict}, req="FR-004")

    def linked(w):
        (w.pw_home / ".claude").mkdir()
        target = w.pw_home / "target.json"
        target.write_text("{}")
        (w.pw_home / ".claude" / "settings.json").symlink_to(target)

    w = refused("linked", "USER_SETTINGS_LINKED", {"prepare": linked}, req="R5/contracts/cli.md (plan-sourced)")
    assert (w.pw_home / ".claude" / "settings.json").is_symlink(), "FR-004: the link must not be replaced"

    def changed(w):
        path = w.pw_home / ".claude" / "settings.json"
        path.parent.mkdir()
        path.write_text("{}")
        from software_factory import user_settings

        monkeypatch.setattr(user_settings, "_after_read", lambda p: path.write_text('{"theme":"dark"}'))

    refused("changed", "USER_SETTINGS_CHANGED", {"prepare": changed}, req="R5/contracts/cli.md (plan-sourced)")


def test_refusal_prints_location(sf_home, calls, capsys, monkeypatch):
    # FR-009: a refusal that names a location (RUNNER_HOME_UNSAFE -> ".ssh") prints it, next to code=/field=.
    # FR-007: plain output is key=value lines; --json is one object with the same keys; both exit 2.
    calls.install()
    argv = ["order", "seal", "ord_0000000000000001"]

    def unsafe(args):
        raise FactoryError(ReasonCode.RUNNER_HOME_UNSAFE, field="runner_home", location=".ssh")

    monkeypatch.setitem(_table(), ("order", "seal"), unsafe)

    assert cli.main(argv) == 2, "FR-007: a refusal must exit 2"
    out, err = _out(capsys)
    plain = _kv(out)
    assert plain.get("code") == "RUNNER_HOME_UNSAFE", f"FR-007: refusal must print code=RUNNER_HOME_UNSAFE; got {out + err!r}"
    assert plain.get("field") == "runner_home", f"FR-007: refusal must print field=runner_home; got {out + err!r}"
    assert plain.get("location") == ".ssh", f"FR-009: refusal must print location=.ssh; got {out + err!r}"

    assert cli.main([*argv, "--json"]) == 2, "FR-007: a refusal under --json must also exit 2"
    out, err = _out(capsys)
    obj = json.loads(out)
    assert obj.get("location") == ".ssh", f"FR-009: --json refusal must carry location=.ssh; got {out + err!r}"
    assert set(obj) == set(plain), f"FR-006 (contracts/cli.md:4, plan-sourced): --json keys must equal the plain keys {set(plain)}; got {set(obj)}"

    # contracts/cli.md:4-5 + T203 (plan-sourced): a refusal prints fixed fields plus its code; with no location carried, no `location` key.
    def no_location(args):
        raise FactoryError(ReasonCode.INVALID_TRANSITION, field="status")

    monkeypatch.setitem(_table(), ("order", "seal"), no_location)
    assert cli.main(argv) == 2
    out, err = _out(capsys)
    assert "location" not in _kv(out), f"contracts/cli.md:4-5 + T203 (plan-sourced): a refusal without a location must print no location key; got {out!r}"
    assert cli.main([*argv, "--json"]) == 2
    out, err = _out(capsys)
    assert "location" not in json.loads(out), f"contracts/cli.md:4-5 + T203 (plan-sourced): --json refusal without a location must have no location key; got {out!r}"


def test_repeated_verify_keeps_every_command(world, capsys):
    # FR-003 / contracts/cli.md `order new` row (plan-sourced): --verify takes one or more commands; repeating it
    # must keep every command, in command-line order, not just the last occurrence.
    cases = [
        (["--verify", "A", "--verify", "B"], ["A", "B"]),  # repeated option
        (["--verify", "A", "B"], ["A", "B"]),  # one option, several values
        (["--verify", "A", "B", "--verify", "C"], ["A", "B", "C"]),  # both forms mixed
    ]
    for verify_args, expected in cases:
        status, fields, text = _sf(capsys, "order", "new", "--intent", "T", "--brief", "B", "--report", "report.md", *verify_args)
        assert status == 0, f"FR-003: `order new {' '.join(verify_args)}` must succeed, got {status}: {text!r}"
        stored = _orders(world)[fields["order_id"]][1]
        cmds = [v["cmd"] for v in stored["deliverable_predicate"]["verify"]]
        assert cmds == expected, (
            f"FR-003: `order new {' '.join(verify_args)}` must store verify commands {expected} in order; "
            f"stored {cmds}"
        )


@pytest.mark.parametrize(
    "verify_args",
    [
        ["--verify", ""],
        ["--verify", "", "--verify", "A"],
        ["--verify", "A", "--verify", ""],
        ["--verify", "A", ""],
    ],
    ids=["only-empty", "empty-then-A", "A-then-empty", "A-and-empty-in-one-option"],
)
def test_empty_verify_value_is_refused_missing_field(world, capsys, verify_args):
    # FR-003: any empty --verify value is MISSING_FIELD verify, exit 2, and creates no order
    # (`_refused` asserts the store's order and event counts are unchanged).
    _refused(world, capsys, ["order", "new", "--intent", "T", "--brief", "B", "--report", "report.md", *verify_args], "MISSING_FIELD", "verify")


@pytest.mark.parametrize("report", ["docs/out.md", "reports/run-1.md"])
def test_order_new_stores_the_given_report_path(world, capsys, report):
    # FR-003 (A-001): report_path is the --report value as given, not a default, and tasks is [].
    status, fields, text = _sf(capsys, "order", "new", "--intent", "T", "--brief", "B", "--verify", "V", "--report", report)
    assert status == 0, f"FR-003: `order new --report {report}` must succeed, got {status}: {text!r}"
    _, _, draft = _new_order(world, fields)
    predicate = draft["deliverable_predicate"]
    assert predicate["report_path"] == report, f"FR-003: report_path must be the --report value {report!r}; got {predicate}"
    assert predicate["tasks"] == [], f"FR-003: the predicate's tasks must be an empty list; got {predicate}"


@pytest.mark.parametrize("report", [" ", "\t"])
def test_whitespace_report_is_refused_missing_field(world, capsys, report):
    # FR-003 (A-001): a blank --report is an empty report path: MISSING_FIELD report, exit 2, nothing created.
    _refused(world, capsys, ["order", "new", "--intent", "T", "--brief", "B", "--verify", "V", "--report", report], "MISSING_FIELD", "report")


def test_order_new_parses_repeated_allow_path_in_order(sf_home, calls, capsys):
    # FR-011: --allow-path is repeatable, one value each, and the values keep command-line order.
    calls.install()
    argv = VALID[("order", "new")]

    status = cli.main(
        [*argv, "--allow-path", "src/b.py", "--allow-path", "docs/a dir/", "--allow-path", "a.txt", "--allow-path", "src/b.py"]
    )
    out, err = _out(capsys)

    assert status == 0, f"FR-011: `order new` must accept a repeated --allow-path; got exit {status}: {out + err!r}"
    assert [key for key, _ in calls] == [("order", "new")], f"FR-011: the `order new` handler must run once; got {calls}"
    parsed = getattr(calls[0][1], "allow_path", None)
    assert parsed == ["src/b.py", "docs/a dir/", "a.txt", "src/b.py"], (
        f"FR-011: every --allow-path value must be kept, raw and in command-line order; got {parsed!r}"
    )

    # One value each: a second bare value after --allow-path is a usage error, not a second entry.
    calls.clear()
    status = cli.main([*argv, "--allow-path", "a.txt", "b.txt"])
    _out(capsys)
    assert status == 64 and calls == [], (
        f"FR-011: --allow-path takes exactly one value; a second bare value must exit 64, got {status}, calls {calls}"
    )
