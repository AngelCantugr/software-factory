"""Transcript capture in the core's teardown choke point (007 FR-013 to FR-016, SC-004).

Every path that tears a run down (`teardown_order`, the auto-teardown of `observe_order` and
`cancel_order`) saves the session's transcripts before the session is released. Expected values are
written out from spec.md (User Story 3, FR-013 to FR-016, SC-004) and contracts/transcripts.md; the
digests are computed here from literal bytes, never by the code under test.
"""

import hashlib
import io
import json
import traceback

import pytest

from software_factory.core import OrderCore
from software_factory.errors import FactoryError
from software_factory.runner import Poll, Saved, SavedFile
from software_factory.runners._proc import RunnerError
from software_factory.sqlite_store import SqliteStore
from tests.fakes.runner import FakeRunner
from tests.fakes.verifier import FakeVerifier
from tests.support import raw_db

FIELDS = {
    "intent": "Add a health endpoint",
    "brief": "Implement GET /health returning 200.",
    "repo": "example/service",
    "base_sha": "b" * 40,
    "runner_id": "stub",
    "launch_description": {"model": "model-x", "args": ["--fast"], "time_limit_seconds": 60},
    "deliverable_predicate": {
        "branch": "factory/x",
        "min_commits_past_base": 1,
        "verify": [{"cmd": "pytest", "expect": "0"}],
        "tasks": ["T1"],
        "pr": "optional",
        "report_path": "report.md",
    },
    "memories": [],
    "conventions": "",
}
HANDLE = "run-handle-1"
CANARY = "CANARY-8c41f6d2-never-leak"

_MAIN_BODY = b"main transcript body"
_SUB_BODY = b"subagent transcript body, a little longer"
MAIN = SavedFile(
    "transcripts/session.jsonl", hashlib.sha256(_MAIN_BODY).hexdigest(), len(_MAIN_BODY)
)
SUB = SavedFile(
    "transcripts/subagents/agent-1.jsonl", hashlib.sha256(_SUB_BODY).hexdigest(), len(_SUB_BODY)
)


class WatchingRunner(FakeRunner):
    """FakeRunner that records what the store held when save_transcripts and release were called.

    The snapshots are taken inside the calls and asserted afterwards: an assertion raised in
    here would be swallowed as a runner failure.
    """

    def __init__(self, log_path):
        super().__init__(log_path)
        self.snapshot = None
        self.seen = {}
        self.save_arguments = []

    def save_transcripts(self, order_id, handle, launch_description):
        self.save_arguments.append((order_id, handle, launch_description))
        self._see("save_transcripts", order_id)
        return super().save_transcripts(order_id, handle, launch_description)

    def release(self, order_id, handle, launch_description):
        self._see("release", order_id)
        return super().release(order_id, handle, launch_description)

    def _see(self, method, order_id):
        if self.snapshot is not None:
            self.seen[method] = self.snapshot(order_id)


@pytest.fixture
def runner(tmp_path):
    return WatchingRunner(tmp_path / "runner-calls.jsonl")


@pytest.fixture
def verifier(tmp_path):
    return FakeVerifier(tmp_path / "verifier-calls.jsonl")


@pytest.fixture
def core(store_root, runner, verifier, fixed_clock, fixed_ids):
    return OrderCore(
        store_root, {"stub": runner}, clock=fixed_clock, ids=fixed_ids, verifier=verifier
    )


@pytest.fixture
def store(store_root, core):
    return SqliteStore(store_root)


def _running(core, runner):
    runner.launch_returns(HANDLE)
    order_id = core.create_order("operator", dict(FIELDS))
    sealed_hash = core.seal_order("operator", order_id)
    core.dispatch("operator", order_id, {"request_hash": sealed_hash, "source": "operator_signal"})
    return order_id


def _calls(runner):
    if not runner.log_path.exists():
        return []
    return [json.loads(line)["method"] for line in runner.log_path.read_text().splitlines()]


def _calls_since(runner, before):
    """Runner calls after the first ``before``, leaving out polls, which observation always makes."""
    return [call for call in _calls(runner)[before:] if call != "poll"]


def _events(store, order_id):
    return [(e["type"], e["reason"]) for e in store.read_events(order_id)]


def _watch_store(runner, store):
    runner.snapshot = lambda i: (
        [(a[1], a[2], a[3]) for a in store.read_artefacts(i)],
        [e["type"] for e in store.read_events(i)],
    )


# -- the three teardown paths, each starting from an order that owes a teardown -------------------
# Every setup returns an order the path's operation tears down; every act performs that operation.


def _setup_teardown_order(core, runner, store, clock):
    order_id = _running(core, runner)
    runner.poll_returns(Poll("failed", None))
    core.observe_order("core", order_id)
    assert store.read_order(order_id)["status"] == "failed", "setup: the run failed"
    assert "released" not in [e["type"] for e in store.read_events(order_id)], "setup: not released"
    return order_id


def _setup_observe_order(core, runner, store, clock):
    order_id = _running(core, runner)
    runner.poll_returns(Poll("running", None))
    clock.advance(seconds=61)  # past the sealed 60 second limit, so the observation times it out
    return order_id


def _setup_cancel_order(core, runner, store, clock):
    return _running(core, runner)


def _act_teardown_order(core, order_id):
    return core.teardown_order("operator", order_id)


def _act_observe_order(core, order_id):
    return core.observe_order("core", order_id)["status"]


def _act_cancel_order(core, order_id):
    return core.cancel_order("operator", order_id)


# path id -> (setup, act, status, events the act itself adds before the teardown's own events,
#             the act used to retry or repeat a teardown on the same order)
PATHS = {
    "teardown_order": (_setup_teardown_order, _act_teardown_order, "failed", [], _act_teardown_order),
    "observe_order": (
        _setup_observe_order,
        _act_observe_order,
        "failed",
        [("failed", "RUN_TIMED_OUT")],
        _act_observe_order,
    ),
    "cancel_order": (
        _setup_cancel_order,
        _act_cancel_order,
        "cancelled",
        [("cancelled", None)],
        _act_teardown_order,
    ),
}


def _refused(act, core, order_id, code, why):
    try:
        result = act(core, order_id)
    except FactoryError as error:
        assert str(error.code) == code, f"{why}: must raise {code}, raised {error.code}"
        return error
    pytest.fail(f"{why}: must raise {code}, returned {result!r}")


# -- T078 ----------------------------------------------------------------------------------------


@pytest.mark.parametrize("path", sorted(PATHS))
def test_save_before_release_on_every_teardown_path(core, store, runner, fixed_clock, path):
    """FR-013, SC-004 (US3 scenario 1): cancel, save_transcripts, release; rows land in between."""
    setup, act, status, own_events, again = PATHS[path]
    order_id = setup(core, runner, store, fixed_clock)
    runner.save_transcripts_returns(Saved((MAIN, SUB), ()))
    _watch_store(runner, store)
    before_calls = len(_calls(runner))
    before_events = len(store.read_events(order_id))

    act(core, order_id)

    calls = _calls_since(runner, before_calls)
    assert calls == ["cancel", "save_transcripts", "release"], (
        f"{path}: teardown must stop, save the transcripts, then release, in that order, "
        f"got {calls} (FR-013)"
    )
    saved_rows = [("transcript", f.sha256, f.bytes) for f in (MAIN, SUB)]
    artefacts_at_save, _ = runner.seen["save_transcripts"]
    artefacts_at_release, events_at_release = runner.seen["release"]
    assert artefacts_at_save == [], (
        f"{path}: nothing is committed before save_transcripts returns, saw {artefacts_at_save} (FR-013)"
    )
    assert artefacts_at_release == saved_rows, (
        f"{path}: both transcripts (main and subagent) are committed as artefact rows with their "
        f"SHA-256 and byte size before release is called, saw {artefacts_at_release} (FR-013)"
    )
    assert events_at_release.count("transcript_saved") == 2 and "released" not in events_at_release, (
        f"{path}: one transcript_saved per file is committed, and released not yet, "
        f"saw {events_at_release} (FR-013)"
    )
    added = _events(store, order_id)[before_events:]
    assert added == [
        *own_events,
        ("transcript_saved", None),
        ("transcript_saved", None),
        ("released", None),
    ], f"{path}: events added by the teardown, got {added} (FR-013, SC-004)"
    assert [(a[1], a[2], a[3]) for a in store.read_artefacts(order_id)] == saved_rows, (
        f"{path}: each file is saved once, as a transcript artefact row (FR-013)"
    )
    assert store.read_order(order_id)["status"] == status, f"{path}: the status is unchanged"

    # An order already released calls nothing and writes nothing, on every path that can reach it.
    for repeat in (_act_teardown_order, _act_observe_order):
        before_calls = len(_calls(runner))
        before = store.read_events(order_id)
        repeat(core, order_id)
        assert _calls(runner)[before_calls:] == [], (
            f"{path}: a released order makes no runner call, via {repeat.__name__} (FR-013)"
        )
        assert store.read_events(order_id) == before, (
            f"{path}: a released order records nothing, via {repeat.__name__} (FR-013)"
        )
    assert runner.save_transcripts_count(order_id) == 1, f"{path}: saved exactly once (FR-013)"


# -- T080 ----------------------------------------------------------------------------------------


@pytest.mark.parametrize("path", sorted(PATHS))
def test_save_failure_refuses_and_retry_succeeds(core, store, runner, fixed_clock, path):
    """FR-014, SC-004 (US3 scenario 2): a failed save refuses, removes nothing, and retries."""
    setup, act, status, own_events, retry = PATHS[path]
    order_id = setup(core, runner, store, fixed_clock)
    runner.save_transcripts_returns(Saved((MAIN,), ()))
    runner.raise_on_save_transcripts(RunnerError())
    before_calls = len(_calls(runner))
    before_events = len(store.read_events(order_id))
    why = f"{path} with a transcript save that fails (FR-014)"

    if path == "observe_order":
        # observe_order drops the refusal code, so the trace is the recorded event.
        assert act(core, order_id) == status, f"{why}: observation still reports the status"
    else:
        _refused(act, core, order_id, "TRANSCRIPT_NOT_SAVED", why)

    calls = _calls_since(runner, before_calls)
    assert calls == ["cancel", "save_transcripts"], (
        f"{why}: the session is not released when its transcripts are not saved, got {calls}"
    )
    assert runner.release_count(order_id) == 0, f"{why}: release is never called (SC-004)"
    added = _events(store, order_id)[before_events:]
    assert added == [*own_events, ("teardown_incomplete", "TRANSCRIPT_NOT_SAVED")], (
        f"{why}: exactly one teardown_incomplete with reason TRANSCRIPT_NOT_SAVED and no released, "
        f"got {added}"
    )
    assert store.read_artefacts(order_id) == (), f"{why}: nothing is written for the order"
    assert store.read_order(order_id)["status"] == status, f"{why}: the status is unchanged"

    before_calls = len(_calls(runner))
    before_events = len(store.read_events(order_id))

    result = retry(core, order_id)

    assert result == status, f"retry after the cause is fixed returns {status}, got {result!r} (FR-014)"
    calls = _calls_since(runner, before_calls)
    assert calls == ["cancel", "save_transcripts", "release"], (
        f"a retry repeats the teardown from the start and releases, got {calls} (FR-014)"
    )
    added = _events(store, order_id)[before_events:]
    assert added == [("transcript_saved", None), ("released", None)], (
        f"the retry saves the transcript once and releases once, got {added} (FR-014)"
    )
    assert [(a[1], a[2], a[3]) for a in store.read_artefacts(order_id)] == [
        ("transcript", MAIN.sha256, MAIN.bytes)
    ], "the retry commits the one transcript row (FR-013, FR-014)"


# -- T082 ----------------------------------------------------------------------------------------

_SHA = "a" * 64
_LONG = "transcripts/" + CANARY + "x" * (189 - len(CANARY))  # 189 characters after the prefix


def _file(rel_path=MAIN.rel_path, sha256=MAIN.sha256, size=MAIN.bytes):
    return SavedFile(rel_path, sha256, size)


INVALID_SAVED = {
    "dotdot": Saved((MAIN, _file(f"transcripts/../{CANARY}")), ()),
    "absolute": Saved((MAIN, _file(f"/{CANARY}/transcripts/a.jsonl")), ()),
    "outside-transcripts": Saved((MAIN, _file(f"other/{CANARY}.jsonl")), ()),
    "too-long": Saved((MAIN, _file(_LONG)), ()),
    "bad-characters": Saved((MAIN, _file(f"transcripts/{CANARY} bad")), ()),
    "empty-name": Saved((MAIN, _file("transcripts/")), ()),
    "sha-uppercase": Saved((MAIN, _file(sha256=_SHA.upper())), ()),
    "sha-short": Saved((MAIN, _file(sha256=_SHA[:63])), ()),
    "sha-long": Saved((MAIN, _file(sha256=_SHA + "a")), ()),
    "sha-not-hex": Saved((MAIN, _file(sha256=CANARY)), ()),
    "sha-not-text": Saved((MAIN, _file(sha256=None)), ()),
    "bytes-negative": Saved((MAIN, _file(size=-1)), ()),
    "bytes-text": Saved((MAIN, _file(size="12")), ()),
    "bytes-float": Saved((MAIN, _file(size=1.5)), ()),
    "problem-unknown": Saved((MAIN,), (f"TRANSCRIPT_{CANARY}",)),
    "problem-a-path": Saved((MAIN,), (f"/home/{CANARY}/transcript.jsonl",)),
    "problem-other-code": Saved((MAIN,), ("TRANSCRIPT_NOT_SAVED",)),
}


@pytest.mark.parametrize("invalid", sorted(INVALID_SAVED))
def test_invalid_saved_is_a_capture_failure(core, store, store_root, runner, fixed_clock, invalid):
    """FR-016: a Saved from the runner is untrusted; an invalid one is not saved or released."""
    order_id = _setup_teardown_order(core, runner, store, fixed_clock)
    runner.save_transcripts_returns(INVALID_SAVED[invalid])
    before_calls = len(_calls(runner))
    before_events = len(store.read_events(order_id))
    why = f"an invalid Saved ({invalid}) from the runner (FR-016)"

    error = _refused(_act_teardown_order, core, order_id, "TRANSCRIPT_NOT_SAVED", why)

    assert (error.__cause__, error.__context__) == (None, None), (
        f"{why}: the refusal carries no chain, got cause={error.__cause__!r} "
        f"context={error.__context__!r}"
    )
    calls = _calls_since(runner, before_calls)
    assert calls == ["cancel", "save_transcripts"], f"{why}: no release, got {calls}"
    assert store.read_artefacts(order_id) == (), (
        f"{why}: nothing is written, not even its valid files"
    )
    added = _events(store, order_id)[before_events:]
    assert added == [("teardown_incomplete", "TRANSCRIPT_NOT_SAVED")], (
        f"{why}: only one teardown_incomplete is recorded, got {added}"
    )
    export = io.StringIO()
    store.export_events(export)
    stored = b"".join(path.read_bytes() for path in sorted(store_root.rglob("*")) if path.is_file())
    assert CANARY not in "".join(traceback.format_exception(error)), (
        f"{why}: no runner-supplied text in the raised error"
    )
    assert CANARY.encode() not in stored and CANARY not in export.getvalue(), (
        f"{why}: no runner-supplied text in the store or export"
    )


# -- T084 ----------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("saved", "reason", "ref", "files"),
    [
        pytest.param(Saved((MAIN,), ("TRANSCRIPT_UNSAFE",)), "TRANSCRIPT_UNSAFE", "path-1", 1, id="unsafe"),
        pytest.param(Saved((), ("TRANSCRIPT_ABSENT",)), "TRANSCRIPT_ABSENT", None, 0, id="absent"),
    ],
)
def test_problems_recorded_and_teardown_proceeds(
    core, store, store_root, runner, fixed_clock, saved, reason, ref, files
):
    """FR-015, SC-004 (US3 scenarios 3 and 4): a problem is recorded once and teardown goes on."""
    order_id = _setup_teardown_order(core, runner, store, fixed_clock)
    runner.save_transcripts_returns(saved)
    before_calls = len(_calls(runner))
    before_events = len(store.read_events(order_id))

    result = core.teardown_order("operator", order_id)

    assert result == "failed", f"{reason}: teardown proceeds and returns the status, got {result!r} (FR-015)"
    calls = _calls_since(runner, before_calls)
    assert calls == ["cancel", "save_transcripts", "release"], (
        f"{reason}: the session is still released, got {calls} (FR-015)"
    )
    added = _events(store, order_id)[before_events:]
    expected = [("usage_missing", reason), *[("transcript_saved", None)] * files]
    assert added[-1] == ("released", None) and sorted(added[:-1], key=str) == sorted(expected, key=str), (
        f"{reason}: one usage_missing with that reason (plus {files} transcript_saved), then released, "
        f"got {added} (FR-015)"
    )
    assert store.read_order(order_id)["status"] == "failed", f"{reason}: the status is unchanged (FR-015)"
    with raw_db.raw(store_root) as conn:
        rows = conn.execute(
            "SELECT reason, extra FROM events WHERE order_id = ? AND type = 'usage_missing'",
            (order_id,),
        ).fetchall()
    assert [row[0] for row in rows] == [reason], f"{reason}: exactly one usage_missing, got {rows}"
    if ref is not None:
        assert json.loads(rows[0][1])["ref"] == ref, (
            f"{reason}: the event refers to the file as {ref!r}, never by its path, got {rows[0][1]!r}"
        )

    # A transcript file that appears after the save is not saved, and the order is not reopened.
    runner.save_transcripts_returns(Saved((SUB,), ()))
    artefacts = store.read_artefacts(order_id)
    events = store.read_events(order_id)
    calls_before = len(_calls(runner))

    later = core.teardown_order("core", order_id)

    assert later == "failed", f"a later teardown returns the status, got {later!r} (FR-015)"
    assert _calls(runner)[calls_before:] == [], (
        "a later teardown of a released order makes no runner call, so a late file is not saved (FR-015)"
    )
    assert store.read_artefacts(order_id) == artefacts, "the late file is not saved (FR-013)"
    assert store.read_events(order_id) == events, "a later teardown records nothing (FR-015)"


# -- T186 regression cases -----------------------------------------------------------------------


@pytest.mark.parametrize("path", sorted(PATHS))
def test_save_gets_the_orders_recorded_handle_and_launch(core, store, runner, fixed_clock, path):
    """FR-013: save_transcripts is called with the order's own handle and its sealed launch."""
    setup, act, _, _, _ = PATHS[path]
    order_id = setup(core, runner, store, fixed_clock)

    act(core, order_id)

    assert runner.save_arguments == [(order_id, HANDLE, FIELDS["launch_description"])], (
        f"{path}: save_transcripts gets this order's id, its recorded handle and its sealed launch "
        f"description, got {runner.save_arguments} (FR-013)"
    )


def test_a_saved_path_with_another_hash_refuses_and_releases_nothing(
    core, store, runner, fixed_clock
):
    """FR-014: a path already saved with one hash cannot be saved again with another."""
    order_id = _setup_teardown_order(core, runner, store, fixed_clock)
    runner.save_transcripts_returns(Saved((MAIN,), ()))
    runner.raise_on_release(RunnerError())
    _refused(_act_teardown_order, core, order_id, "TEARDOWN_INCOMPLETE", "setup: the release fails")
    stored = [(a[1], a[2], a[3]) for a in store.read_artefacts(order_id)]
    assert stored == [("transcript", MAIN.sha256, MAIN.bytes)], "setup: the main transcript is saved"
    runner.save_transcripts_returns(Saved((_file(sha256="c" * 64),), ()))
    before_calls = len(_calls(runner))
    before_events = len(store.read_events(order_id))
    artefacts = store.read_artefacts(order_id)
    why = "a saved path whose hash differs from its artefact row (FR-014)"

    _refused(_act_teardown_order, core, order_id, "TRANSCRIPT_NOT_SAVED", why)

    calls = _calls_since(runner, before_calls)
    assert calls == ["cancel", "save_transcripts"], f"{why}: no release is called, got {calls}"
    assert runner.release_count(order_id) == 1, f"{why}: only the setup's release was ever tried"
    assert store.read_artefacts(order_id) == artefacts, f"{why}: the artefact row is unchanged"
    added = _events(store, order_id)[before_events:]
    assert added == [("teardown_incomplete", "TRANSCRIPT_NOT_SAVED")], (
        f"{why}: only one teardown_incomplete is recorded, no transcript_saved or released, got {added}"
    )
