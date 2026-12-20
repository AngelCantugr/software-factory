"""`sf report week` (007 FR-017, FR-018, SC-005; US4 scenarios 1-4).

Seams assumed for the implementer (plan-sourced: plan.md `cli_report.py` row "ISO weeks, kill rule,
bounded denied-call parser", contracts/cli.md `report week` row "list_orders, get_events per order,
list_artefacts per order", research.md R2 for the denial record):

* ``cli_report.week(core, now, tz, artefact_root) -> Mapping`` returns the fields the command prints.
  ``now`` is a timezone-aware instant, ``tz`` the local zone the ISO weeks are cut in (Monday 00:00 in
  ``tz``), ``artefact_root`` the directory holding ``<order id>/<rel_path>`` saved transcripts.
* Field names (the one decision this file fixes): ``this_week_<n>`` and ``last_week_<n>`` for ``<n>`` in
  created, dispatched, delivered, partial, failed, cancelled; ``weekly_target`` (3); ``kill_rule``;
  ``denied_calls`` (a mapping order id -> ``"2"``/``"0"``/``"unknown"``/``"n/a"``); ``not_torn_down``.
* ``cli_report.ZONE`` is the module-level local-zone seam (``None`` = machine zone) that the
  ``report week`` handler reads at call time; ``cli.CLOCK`` is the clock. The handler returns the same
  mapping, so ``--json`` prints it as one JSON object and plain output prints ``key=value`` lines.
* Counting is by event: ``created``, ``dispatched``, ``delivered``, ``partial``, ``failed``,
  ``cancelled`` event types, placed in a week by the event's ``at`` instant. An order is torn down
  once it has a ``released`` event (the core's own marker, run_control ``_owes_teardown``).
* Saved transcripts sit at ``<artefact_root>/<order id>/transcripts/<name>`` with one artefact row each.
* The expected numbers below are written out by hand from the seeded event times, never computed.
"""

import hashlib
import json
from collections import namedtuple
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

import pytest

from software_factory import cli, cli_report
from software_factory.core import OrderCore
from software_factory.sqlite_store import SqliteStore
from tests.support.records import HASH, MARKER, event, record
from tests.support.seed import seed_commit

NY = ZoneInfo("America/New_York")  # UTC-5 until Sun 2026-03-08 02:00, UTC-4 after: a DST week in the data
File = namedtuple("File", "rel_path sha256 bytes")
MIB = 1024 * 1024
CANARY = "CANARY-7f3a91-never-print-me"


def at(day, clock="12:00", month="03"):
    """An ISO UTC instant such as ``2026-03-17T12:00:00+00:00``."""
    return f"2026-{month}-{day}T{clock}:00+00:00"


# -- seeding -------------------------------------------------------------------------------------


class World:
    """A data directory (store plus artefact root) seeded through the store's public operations."""

    def __init__(self, base):
        self.store_root = base / "sfhome"
        self.artefacts = base / "artefacts"
        self.store = None

    def __enter__(self):
        self.store = SqliteStore(self.store_root)
        return self

    def __exit__(self, *exc):
        self.store.close()

    def commit(self, oid, status, type_, from_status, when, **extra):
        order = self.store.read_order(oid)
        rec = {**order, "status": status, "updated_at": when}
        if type_ == "dispatched":
            rec["approval"] = {"source": "operator_signal", "request_hash": HASH, "at": when}
            rec["launch_attempt"] = MARKER
        if type_ == "launched":  # the handle the core stores once the runner has started the order
            rec["response"] = {"handle": f"run-{oid}", "launched_at": when}
        body = {"request": {"order_id": oid, "request_hash": HASH}} if type_ == "sealed" else {}
        self.store.commit(oid, rec, event(type_, from_status, status, at=when, **extra), order["version"], **body)

    def order(self, oid, created, dispatched=None, outcome=None, released=None, handle=True):
        """Create an order and walk it: ``outcome`` is ``(type, at)``, ``released`` an instant."""
        self.store.create_order(record(oid, created_at=created, updated_at=created), event(at=created))
        outcome_type, outcome_at = outcome if outcome else (None, None)
        if dispatched is None and outcome_type is None:
            return
        self.commit(oid, "sealed", "sealed", "draft", created)
        if dispatched is None:  # sealed, then cancelled before any dispatch
            self.commit(oid, "cancelled", "cancelled", "sealed", outcome_at)
        else:
            self.commit(
                oid, "launching", "dispatched", "sealed", dispatched,
                request_hash=HASH, approval_source="operator_signal",
            )
            if handle and (outcome_type is not None or released is not None):
                self.commit(oid, "running", "launched", "launching", dispatched)
        if dispatched is not None and outcome_type in ("delivered", "partial"):
            order = self.store.read_order(oid)
            seed_commit(
                self.store, oid, {**order, "status": outcome_type, "updated_at": outcome_at},
                event(outcome_type, "running", outcome_type, at=outcome_at),
            )
        elif dispatched is not None and outcome_type is not None:
            self.commit(oid, outcome_type, outcome_type, "running" if handle else "launching", outcome_at)
        if released is not None:
            status = self.store.read_order(oid)["status"]
            self.store.append_event(oid, event("released", status, status, actor="core", at=released))

    def save(self, oid, name, data):
        """Save one transcript: the file (bytes, or an iterable of byte chunks) and its artefact row."""
        path = self.artefacts / oid / "transcripts" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        digest, size = hashlib.sha256(), 0
        with open(path, "wb") as out:
            for chunk in [data] if isinstance(data, bytes) else data:
                out.write(chunk)
                digest.update(chunk)
                size += len(chunk)
        version = self.store.read_order(oid)["version"]
        self.store.commit_artefacts(oid, (File(f"transcripts/{name}", digest.hexdigest(), size),), (), version)

    def report(self, now, tz=NY):
        core = OrderCore(self.store_root, {})
        return cli_report.week(core, now, tz, self.artefacts)


@pytest.fixture
def world(tmp_path):
    with World(tmp_path) as seeded:
        yield seeded


def _field(result, key):
    assert key in result, f"FR-017/FR-018: the report must carry `{key}`; it has {sorted(result)}"
    return result[key]


def _as_text(mapping):
    return {key: str(value) for key, value in mapping.items()}


def _run_cli(world, monkeypatch, capsys, now, argv):
    """Run `sf report week` through ``cli.main`` against the seeded data directory."""
    world.store.close()  # the CLI opens the same store
    config = world.store_root / "config.json"
    config.write_text(json.dumps({"artefact_root": str(world.artefacts)}))
    config.chmod(0o600)
    monkeypatch.setenv("SF_HOME", str(world.store_root))
    monkeypatch.setattr(cli, "CLOCK", lambda: now)
    monkeypatch.setattr(cli_report, "ZONE", NY)
    capsys.readouterr()
    code = cli.main(argv)
    out = capsys.readouterr()
    return code, out.out, out.err


# -- T150 ----------------------------------------------------------------------------------------

NOW = datetime(2026, 3, 25, 19, 0, tzinfo=UTC)  # Wed 2026-03-25 15:00 EDT; this week began Mon 03-23 00:00 EDT


def test_week_counts_match_hand_count(world):
    # Weeks in New York: Feb 23, Mar 2, Mar 9, Mar 16 (last full week: 03-16 04:00Z to 03-23 04:00Z), Mar 23.
    w = world.order
    w("ord_00000000000000a1", at("24", month="02"), at("24", "13:00", "02"), ("delivered", at("25", month="02")))
    w("ord_00000000000000a2", at("03"), at("04"), ("partial", at("05")))
    w("ord_00000000000000a3", at("10"), at("11"), ("failed", at("12")))
    w("ord_00000000000000a4", at("12"), outcome=("cancelled", at("13")))
    # Last full week.
    w("ord_00000000000000b1", at("17"), at("17", "13:00"), ("delivered", at("18")))
    w("ord_00000000000000b2", at("18"), at("18", "13:00"), ("failed", at("19")))
    w("ord_00000000000000b3", at("19"), at("20"), ("partial", at("21")))
    # Dispatched Sun 03-15 23:59 EDT (03-16 03:59 UTC): the week before; delivered in the last full week.
    w("ord_00000000000000b4", at("15"), at("16", "03:59"), ("delivered", at("16")))
    # Created Sun 03-22 23:00 EDT (03-23 03:00 UTC): still the last full week.
    w("ord_00000000000000b5", at("23", "03:00"))
    # Current week.
    w("ord_00000000000000c1", at("23"), at("23", "13:00"))
    w("ord_00000000000000c2", at("24"), at("24", "14:00"), ("delivered", at("25")))
    w("ord_00000000000000c3", at("25"), outcome=("cancelled", at("25", "13:00")))

    result = world.report(NOW)

    # FR-017 / US4 scenario 1: hand count of the log above for the current ISO week.
    assert _as_text({k: _field(result, k) for k in (
        "this_week_created", "this_week_dispatched", "this_week_delivered",
        "this_week_partial", "this_week_failed", "this_week_cancelled",
    )}) == {
        "this_week_created": "3", "this_week_dispatched": "2", "this_week_delivered": "1",
        "this_week_partial": "0", "this_week_failed": "0", "this_week_cancelled": "1",
    }, "FR-017: current week (Mon 03-23 00:00 local to now) counts must equal the hand count"
    # FR-017 / US4 scenario 1: hand count for the last full ISO week.
    assert _as_text({k: _field(result, k) for k in (
        "last_week_created", "last_week_dispatched", "last_week_delivered",
        "last_week_partial", "last_week_failed", "last_week_cancelled",
    )}) == {
        "last_week_created": "4", "last_week_dispatched": "3", "last_week_delivered": "2",
        "last_week_partial": "1", "last_week_failed": "1", "last_week_cancelled": "0",
    }, "FR-017: last full week (03-16 to 03-23 local) counts must equal the hand count"
    # FR-017: the last full week's dispatches are reported against the target of 3 (3 dispatched here).
    assert str(_field(result, "weekly_target")) == "3", "FR-017: the weekly dispatch target is 3"
    assert str(result["last_week_dispatched"]) == "3", "FR-017: last week's dispatches shown beside the target"


# -- T152 ----------------------------------------------------------------------------------------


def test_monday_midnight_boundary(world):
    # now = Wed 2026-03-11 15:00 EDT; this week starts Mon 03-09 00:00 EDT (= 04:00Z, after the DST jump),
    # the last full week starts Mon 03-02 00:00 EST (= 05:00Z). Offsets in the stored text differ on purpose.
    now = datetime(2026, 3, 11, 19, 0, tzinfo=UTC)
    w = world.order
    w("ord_00000000000000d1", at("01"), "2026-03-09T00:00:00-04:00")            # exactly Monday 00:00 local
    w("ord_00000000000000d2", at("01"), "2026-03-08T23:59:59.999999-04:00")     # one microsecond earlier
    w("ord_00000000000000d3", at("01"), "2026-03-02T00:00:00-05:00")            # last week's own Monday 00:00
    w("ord_00000000000000d4", at("01"), "2026-03-01T23:59:59.999999-05:00")     # one microsecond before that

    result = world.report(now)

    # FR-017 / US4 scenario 2: the Monday-00:00 dispatch is in the week that starts then.
    assert str(_field(result, "this_week_dispatched")) == "1", (
        "FR-017: a dispatch at exactly Monday 00:00 local counts in the week starting then, "
        "and the one a microsecond earlier does not"
    )
    # FR-017 / US4 scenario 2: the earlier one, and the last week's own Monday 00:00, fall in the last week; the
    # one before that is in neither week.
    assert str(_field(result, "last_week_dispatched")) == "2", (
        "FR-017: a dispatch a microsecond before Monday 00:00 local counts in the week before; "
        "the week start is inclusive"
    )


# -- T154 ----------------------------------------------------------------------------------------

KILL_CASES = [
    pytest.param([at("12"), at("18")], "not yet evaluable", id="first-dispatch-two-weeks-ago"),
    pytest.param([], "not yet evaluable", id="no-dispatch-at-all"),
    pytest.param([at("18")], "not yet evaluable", id="single-recent-dispatch"),
    pytest.param([at("27", month="02")], "not yet evaluable", id="first-dispatch-26-days-ago"),
    pytest.param([at("01", month="02")], "tripped", id="seven-weeks-silent"),
    pytest.param([at("01", month="02"), at("24")], "tripped", id="only-the-current-week-has-one"),
    pytest.param([at("20", month="02")], "tripped", id="first-dispatch-33-days-ago-then-silent"),
    pytest.param([at("01", month="02"), at("24", month="02")], "ok", id="one-in-oldest-of-last-4-weeks"),
    pytest.param([at("01", month="02"), at("20")], "ok", id="one-in-last-full-week"),
]


@pytest.mark.parametrize(("dispatches", "expected"), KILL_CASES)
def test_kill_rule(world, dispatches, expected):
    # now = Wed 2026-03-25 15:00 EDT; the last 4 full ISO weeks run 02-23 to 03-23 local.
    for number, when in enumerate(dispatches, start=1):
        world.order(f"ord_000000000000{number:04x}", when, when)

    result = world.report(NOW)

    # FR-017 / US4 scenario 3.
    assert _field(result, "kill_rule") == expected, (
        f"FR-017: dispatches at {dispatches} must print the kill rule as `{expected}`"
    )


# -- T156 ----------------------------------------------------------------------------------------

PROMPT = {"type": "user", "message": {"role": "user", "content": "Add the endpoint"}}
CALL = {  # an assistant tool call carrying the canary: call content must never be printed
    "type": "assistant",
    "message": {"role": "assistant", "content": [
        {"type": "tool_use", "id": "toolu_1", "name": "Bash", "input": {"command": f"echo {CANARY}"}},
    ]},
}
OK_RESULT = {
    "type": "user",
    "message": {"role": "user", "content": [
        {"type": "tool_result", "tool_use_id": "toolu_1", "is_error": False, "content": f"{CANARY}\n"},
    ]},
}
FAILED_RESULT = {  # an error that is not a permission denial
    "type": "user",
    "message": {"role": "user", "content": [
        {"type": "tool_result", "tool_use_id": "toolu_2", "is_error": True, "content": "Error: exit code 1"},
    ]},
}
QUOTED = {  # assistant prose quoting the denial wording: not a denial
    "type": "assistant",
    "message": {"role": "assistant", "content": [
        {"type": "text", "text": "Permission to use Bash has been denied, so I will not retry."},
    ]},
}
FILLER = {"type": "assistant", "message": {"role": "assistant", "content": [{"type": "text", "text": "ok"}]}}


def denial(text):
    return {
        "type": "user",
        "message": {"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": "toolu_9", "is_error": True, "content": text},
        ]},
        "toolUseResult": f"Error: {text}",
    }


# The two wordings research R2 records (don't-ask mode, and a deny rule).
DENIED_MODE = denial("Permission to use Bash has been denied because Claude Code is running in don't ask mode.")
DENIED_RULE = denial(f"Permission to use Bash with command echo {CANARY} has been denied.")


def jsonl(*lines):
    return "".join(json.dumps(line) + "\n" for line in lines).encode()


def filler_chunks(minimum_bytes):
    """Valid transcript lines, in chunks, totalling just over ``minimum_bytes``."""
    chunk = jsonl(*[FILLER] * 5000)
    written = 0
    while written <= minimum_bytes:
        yield chunk
        written += len(chunk)


def test_denied_call_counts(world, monkeypatch, capsys):
    w = world.order
    dispatches = {
        "ord_00000000000000e1": at("24"),   # 2 denials over two saved files, this week
        "ord_00000000000000e2": at("18"),   # readable, none
        "ord_00000000000000e3": at("19"),   # not a transcript
        "ord_00000000000000e4": at("20"),   # no saved transcript
        "ord_00000000000000e5": at("17"),   # a line over 1 MiB (with a denial before it)
        "ord_00000000000000e6": at("21"),   # a file over 64 MiB (with a denial first)
        "ord_00000000000000e7": at("22"),   # one readable file with a denial, one unreadable
        "ord_00000000000000e8": at("24", month="02"),  # dispatched 4 weeks before the two weeks: not listed
    }
    for oid, when in dispatches.items():
        w(oid, when, when)
    world.save("ord_00000000000000e1", "main.jsonl", jsonl(PROMPT, CALL, OK_RESULT, DENIED_MODE, FAILED_RESULT))
    world.save("ord_00000000000000e1", "agent-1.jsonl", jsonl(PROMPT, DENIED_RULE))
    world.save("ord_00000000000000e2", "main.jsonl", jsonl(PROMPT, CALL, OK_RESULT, FAILED_RESULT, QUOTED))
    world.save("ord_00000000000000e3", "main.jsonl", b"this is not a transcript\n\x00\x01\xff\xfe not json\n")
    huge_line = {"type": "assistant", "message": {"content": [{"type": "text", "text": "x" * (MIB + 10)}]}}
    world.save("ord_00000000000000e5", "main.jsonl", jsonl(DENIED_MODE, huge_line, DENIED_RULE))
    # Over 64 MiB of valid short lines (written for real, about 0.5 s): only the size bound can make it unknown.
    world.save(
        "ord_00000000000000e6", "main.jsonl",
        [jsonl(DENIED_MODE), *filler_chunks(64 * MIB)],
    )
    world.save("ord_00000000000000e7", "main.jsonl", jsonl(PROMPT, DENIED_MODE))
    world.save("ord_00000000000000e7", "agent-1.jsonl", b"not a transcript at all\n")
    world.save("ord_00000000000000e8", "main.jsonl", jsonl(DENIED_MODE, DENIED_RULE))

    result = world.report(NOW)

    # FR-018 / US4 scenario 4: 2, 0, unknown, n/a; the bounds make unknown; only orders dispatched in the weeks.
    assert _as_text(_field(result, "denied_calls")) == {
        "ord_00000000000000e1": "2",
        "ord_00000000000000e2": "0",
        "ord_00000000000000e3": "unknown",
        "ord_00000000000000e4": "n/a",
        "ord_00000000000000e5": "unknown",
        "ord_00000000000000e6": "unknown",
        "ord_00000000000000e7": "unknown",
    }, (
        "FR-018: per order dispatched in the two weeks: 2 known denials (both wordings, summed over files), "
        "0, unknown for a file that is no transcript, a line over 1 MiB, a file over 64 MiB or any "
        "unreadable file, and n/a with no saved transcript; an order dispatched earlier is not listed"
    )
    assert CANARY not in repr(result), "FR-018: no call content may be in the report fields"

    # FR-018: through the command, only the counts are printed, never call contents.
    code, out, err = _run_cli(world, monkeypatch, capsys, NOW, ["report", "week", "--json"])
    assert code == 0, f"FR-018: `sf report week --json` must exit 0, got {code} with output {out!r}"
    printed = json.loads(out)
    assert _as_text(printed["denied_calls"]) == _as_text(result["denied_calls"]), (
        "FR-018: the command prints the same per-order counts"
    )
    assert CANARY not in out + err, "FR-018: only the count is printed, never call contents"
    plain_code, plain, plain_err = _run_cli(world, monkeypatch, capsys, NOW, ["report", "week"])
    assert plain_code == 0 and CANARY not in plain + plain_err, (
        "FR-018: plain output must not carry call contents either"
    )


# -- T158 ----------------------------------------------------------------------------------------


def test_not_torn_down_count(world, monkeypatch, capsys):
    w = world.order
    # Ended with a handle and not yet torn down (no `released` event): 5, whatever week they ended in.
    w("ord_00000000000000f1", at("17"), at("17"), ("delivered", at("18")))
    w("ord_00000000000000f2", at("18"), at("18"), ("partial", at("19")))
    w("ord_00000000000000f3", at("19"), at("19"), ("failed", at("20")))
    w("ord_00000000000000f4", at("20"), at("20"), ("cancelled", at("21")))
    w("ord_00000000000000f5", at("24", month="02"), at("24", "13:00", "02"), ("delivered", at("25", month="02")))
    # Ended and torn down: not counted.
    w("ord_00000000000000f6", at("17"), at("17"), ("delivered", at("18")), released=at("19"))
    w("ord_00000000000000f7", at("18"), at("18"), ("cancelled", at("19")), released=at("20"))
    # Never got a handle, so nothing to tear down (`order status` prints teardown=n/a): not counted.
    w("ord_00000000000000fa", at("20"), outcome=("cancelled", at("21")))                   # sealed, then cancelled
    w("ord_00000000000000fb", at("20"), at("20"), ("failed", at("20", "12:05")), handle=False)  # failed before launch
    # Not ended: not counted.
    w("ord_00000000000000f8", at("24"), at("24"))
    w("ord_00000000000000f9", at("24"))

    result = world.report(NOW)

    # FR-018: delivered, partial, failed or cancelled and not yet torn down.
    assert str(_field(result, "not_torn_down")) == "5", (
        "FR-018: 5 orders are delivered, partial, failed or cancelled with a handle and no release; "
        "released, unfinished and never-launched (no handle) orders are not counted"
    )
    code, out, _ = _run_cli(world, monkeypatch, capsys, NOW, ["report", "week"])
    assert code == 0, f"FR-018: `sf report week` must exit 0, got {code} with output {out!r}"
    assert "not_torn_down=5" in out.splitlines(), (
        f"FR-018: the report prints the not-torn-down count as `not_torn_down=5`; got {out!r}"
    )


# -- T202 ----------------------------------------------------------------------------------------

SUNDAY_NIGHT = datetime(2026, 3, 30, 2, 30, tzinfo=UTC)  # Sun 2026-03-29 22:30 EDT; this week began Mon 03-23
FIRST_LOCAL_MONDAY = "2026-02-23T00:00:00-05:00"  # the oldest of the last 4 full weeks (NOW), exactly 00:00 local
TEXT_PREFIX = "Permission to use Bash "


def _text_result(*texts):
    """A denial-shaped user line whose tool_result content is a list of text blocks."""
    return {
        "type": "user",
        "message": {"role": "user", "content": [{
            "type": "tool_result", "tool_use_id": "toolu_9", "is_error": True,
            "content": [{"type": "text", "text": text} for text in texts],
        }]},
    }


def _pin_sunday_night_stays_in_this_week(world):
    world.order("ord_00000000000000a1", at("20"), at("29", "14:00"))  # Sun 10:00 EDT, 12 h before now
    result = world.report(SUNDAY_NIGHT)
    assert (result["this_week_dispatched"], result["last_week_dispatched"]) == (1, 0), (
        "FR-017: a Sunday-night local now is still in the week that began the Monday before"
    )


def _pin_first_dispatch_on_oldest_monday(world):
    world.order("ord_00000000000000a1", at("01", month="02"), FIRST_LOCAL_MONDAY)
    assert world.report(NOW)["kill_rule"] == "ok", (
        "FR-017: a first dispatch exactly at the oldest of the last 4 Mondays 00:00 makes the rule "
        "evaluable (it is also that week's one dispatch)"
    )


def _denied(world, saves):
    world.order("ord_00000000000000a1", at("20"), at("20"))
    for name, data in saves:
        world.save("ord_00000000000000a1", name, data)
    return world.report(NOW)["denied_calls"]


def _pin_deeply_nested_line_is_unknown(world):
    nested = b"[" * 300_000 + b"\n"
    assert _denied(world, [("main.jsonl", jsonl(DENIED_MODE) + nested)]) == {"ord_00000000000000a1": "unknown"}


def _pin_symlinked_transcript_is_unknown(world):
    world.order("ord_00000000000000a1", at("20"), at("20"))
    world.save("ord_00000000000000a1", "main.jsonl", jsonl(DENIED_MODE))
    target = world.artefacts / "elsewhere.jsonl"
    target.write_bytes(jsonl(DENIED_MODE))
    link = world.artefacts / "ord_00000000000000a1" / "transcripts" / "main.jsonl"
    link.unlink()
    link.symlink_to(target)
    assert world.report(NOW)["denied_calls"] == {"ord_00000000000000a1": "unknown"}, (
        "FR-018: a symlinked transcript is not read; the count is unknown"
    )


def _pin_list_content_denials_counted(world):
    mode = "Permission to use Bash has been denied because Claude Code is running in don't ask mode."
    rule = "Permission to use Bash with command echo x has been denied."
    lines = [
        _text_result(mode),
        _text_result(rule),
        _text_result(TEXT_PREFIX + "has been", " denied because Claude Code is running in don't ask mode."),
        _text_result(TEXT_PREFIX + "with command echo x has", " been denied."),
    ]
    assert _denied(world, [("main.jsonl", jsonl(PROMPT, *lines))]) == {"ord_00000000000000a1": "4"}, (
        "FR-018: list-form tool_result content counts, for both wordings and when split across blocks"
    )


def _plain_and_json(world, monkeypatch, capsys):
    code, plain, _ = _run_cli(world, monkeypatch, capsys, NOW, ["report", "week"])
    code_json, as_json, _ = _run_cli(world, monkeypatch, capsys, NOW, ["report", "week", "--json"])
    assert code == code_json == 0
    keys = [line.split("=", 1)[0] for line in plain.splitlines()]
    return dict(line.split("=", 1) for line in plain.splitlines()), keys, json.loads(as_json)


def _pin_plain_keys_match_json_empty(world, monkeypatch, capsys):
    fields, keys, printed = _plain_and_json(world, monkeypatch, capsys)
    assert set(keys) == set(printed) and len(keys) == len(set(keys))
    assert fields["denied_calls"] == "{}", "FR-018: an empty denied_calls prints as compact JSON `{}`"


def _pin_plain_keys_match_json_listed(world, monkeypatch, capsys):
    world.order("ord_00000000000000a1", at("24"), at("24"))
    world.order("ord_00000000000000a2", at("24"), at("24"))
    world.save("ord_00000000000000a1", "main.jsonl", jsonl(PROMPT, DENIED_MODE))
    fields, keys, printed = _plain_and_json(world, monkeypatch, capsys)
    assert set(keys) == set(printed)
    assert fields["denied_calls"] == '{"ord_00000000000000a1":"1","ord_00000000000000a2":"n/a"}'


@pytest.mark.parametrize("pin", [
    _pin_sunday_night_stays_in_this_week,
    _pin_first_dispatch_on_oldest_monday,
    _pin_deeply_nested_line_is_unknown,
    _pin_symlinked_transcript_is_unknown,
    _pin_list_content_denials_counted,
])
def test_report_week_pins(world, pin):
    pin(world)


@pytest.mark.parametrize("pin", [_pin_plain_keys_match_json_empty, _pin_plain_keys_match_json_listed])
def test_report_week_pins_plain_output(world, monkeypatch, capsys, pin):
    pin(world, monkeypatch, capsys)
