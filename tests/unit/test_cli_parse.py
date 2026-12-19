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
    ("order", "new"): ["order", "new", "--intent", "Do it", "--brief", "Brief text", "--verify", "pytest"],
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
