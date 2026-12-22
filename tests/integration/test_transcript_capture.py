"""Transcript capture in the core's teardown choke point (007 FR-013 to FR-016, SC-004).

Every path that tears a run down (`teardown_order`, the auto-teardown of `observe_order` and
`cancel_order`) saves the session's transcripts before the session is released. Expected values are
written out from spec.md (User Story 3, FR-013 to FR-016, SC-004) and contracts/transcripts.md; the
digests are computed here from literal bytes, never by the code under test.
"""

import builtins
import errno
import hashlib
import io
import json
import os
import re
import signal
import stat
import sys
import traceback
from contextlib import contextmanager
from pathlib import Path

import pytest

from software_factory.core import OrderCore
from software_factory.errors import FactoryError
from software_factory.runner import Poll, Saved, SavedFile
from software_factory.runners._proc import RunnerError
from software_factory.sqlite_store import SqliteStore
from tests.fakes.runner import FakeRunner
from tests.fakes.claude_stub import set_state
from tests.fakes.verifier import FakeVerifier
from tests.integration._claude_local_helpers import (
    BRIEF,
    ORDER_ID,
    launch_description,
    make_repo,
    make_wrapper,
    runner_home_kwargs,
)
from tests.support import raw_db, signal_guard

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


# -- PR 4, the claude-local adapter: T088, T090, T092, T094 ---------------------------------------
# `ClaudeLocalRunner.save_transcripts` against the stand-in `claude`. Transcript files are written under
# the runner home in the layout of research.md R6: `<runner home>/.claude/projects/<mangled checkout
# path>/<session id>.jsonl`, and subagent files under `<session id>/subagents/` (R6 says the code saves
# every regular file under the session's file and directory). The relative names the adapter gives
# the saved files are not pinned, only that they sit under `transcripts/` (contracts/transcripts.md).

_MAIN_BYTES = b'{"role":"main"}\r\n\x00\xff\xfe not utf-8 \n'
_SUB_A_BYTES = b'{"role":"sub-a"}\n' + bytes(range(256))
_SUB_B_BYTES = b'{"role":"sub-b"}\n'
_OTHER_BYTES = b'{"role":"another session"}\n'
_OTHER_SUB_BYTES = b'{"role":"another session subagent"}\n'
_BODIES = (_MAIN_BYTES, _SUB_A_BYTES, _SUB_B_BYTES)


def _digest(data):
    return hashlib.sha256(data).hexdigest()


def _expected(*bodies):
    """The (sha256, size) pairs of literal bodies, sorted: derived here, never by the adapter."""
    return sorted((_digest(b), len(b)) for b in bodies)


@pytest.fixture
def open_umask():
    """A umask that hides nothing, so a mode that is not set explicitly shows up as wrong."""
    previous = os.umask(0)
    yield
    os.umask(previous)


@contextmanager
def _within(seconds, what):
    """Fail instead of hanging when the code under test blocks, as opening a FIFO would."""

    def expired(*_):
        pytest.fail(f"{what} blocked for {seconds}s: a path that is not a regular file was opened")

    previous = signal.signal(signal.SIGALRM, expired)
    signal.alarm(seconds)
    try:
        yield
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, previous)


class _Adapter:
    """A real ClaudeLocalRunner with one launched order and its session's transcript directory."""

    def __init__(self, base, order_id=ORDER_ID, artefact_root=None):
        from software_factory.runners.claude_local import ClaudeLocalRunner

        base.mkdir(exist_ok=True)
        self.base = base
        self.order_id = order_id
        repo, sha = make_repo(base)
        wrapper, self.log, _ = make_wrapper(base)
        kwargs = runner_home_kwargs(base)
        if artefact_root is not None:
            kwargs["artefact_root"] = artefact_root
        self.home = kwargs["runner_home"]
        self.artefact_root = kwargs["artefact_root"]
        env = {"PATH": os.environ["PATH"], "HOME": str(base), "USER": "tester"}
        self.runner = ClaudeLocalRunner(
            root=base / "runner-root", claude=str(wrapper), env=env, **kwargs
        )
        self.description = launch_description(repo, sha, order_id)
        self.handle = self.runner.launch(order_id, self.description)
        set_state(self.log, self.handle, "done", keep_process=False)
        _sessions = json.loads((base / "stub.log.sessions").read_text())
        self.session_id = _sessions[0]["sessionId"]
        checkout = base / "runner-root" / order_id / "work"
        self.project = (
            self.home / ".claude" / "projects" / re.sub(r"[/._]", "-", os.path.realpath(checkout))
        )
        self.subagents = self.project / self.session_id / "subagents"
        self.order_artefacts = self.artefact_root / order_id

    def write(self, path, data):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path

    def write_session(self, sub_a="agent-a.jsonl", sub_b="agent-b.jsonl"):
        self.write(self.project / f"{self.session_id}.jsonl", _MAIN_BYTES)
        self.write(self.subagents / sub_a, _SUB_A_BYTES)
        self.write(self.subagents / sub_b, _SUB_B_BYTES)

    def write_another_session(self):
        other = "00000000-0000-4000-8000-000000000000"
        self.write(self.project / f"{other}.jsonl", _OTHER_BYTES)
        self.write(self.project / other / "subagents" / "agent-x.jsonl", _OTHER_SUB_BYTES)

    def save(self):
        save = getattr(self.runner, "save_transcripts", None)
        assert save is not None, (
            "ClaudeLocalRunner must define save_transcripts(order_id, handle, launch_description) "
            "(FR-013; contracts/transcripts.md)"
        )
        return save(self.order_id, self.handle, self.description)

    def tree(self, root=None):
        """{relative path: (kind, bytes of a regular file)} of everything under the order's artefacts."""
        root = root or self.order_artefacts
        found = {}
        for path in sorted(root.rglob("*")) if root.exists() else []:
            mode = os.lstat(path).st_mode
            kind = "file" if stat.S_ISREG(mode) else "dir" if stat.S_ISDIR(mode) else "other"
            found[str(path.relative_to(root))] = (kind, path.read_bytes() if kind == "file" else None)
        return found

    def files(self, root=None):
        return {p: v[1] for p, v in self.tree(root).items() if v[0] == "file"}


def _saved_pairs(saved):
    return sorted((f.sha256, f.bytes) for f in saved.files)


# -- T088 ----------------------------------------------------------------------------------------


def test_adapter_saves_session_files_byte_for_byte(tmp_path, open_umask):
    """FR-013 (US3 scenario 1): the session's main and subagent transcripts are copied once, privately."""
    adapter = _Adapter(tmp_path)
    adapter.write_session()
    adapter.write_another_session()

    saved = adapter.save()

    assert saved.problems == (), f"a session with safe files has no problem, got {saved.problems} (FR-013)"
    assert _saved_pairs(saved) == _expected(*_BODIES), (
        "exactly the main transcript and both subagent transcripts are returned, with the SHA-256 and "
        f"byte size of their bytes and nothing of another session, got {saved.files} (FR-013)"
    )
    copies = adapter.files()
    assert sorted(copies) == sorted(f.rel_path for f in saved.files), (
        "the order's artefact directory holds exactly the returned files, once each: nothing of "
        f"another session and no temporary name, got {sorted(copies)} (FR-013)"
    )
    for saved_file in saved.files:
        assert saved_file.rel_path.startswith("transcripts/") and ".." not in saved_file.rel_path, (
            f"{saved_file.rel_path!r} must be a relative path under transcripts/ (contracts/transcripts.md)"
        )
        body = copies[saved_file.rel_path]
        assert (_digest(body), len(body)) == (saved_file.sha256, saved_file.bytes), (
            f"{saved_file.rel_path}: the returned digest and size describe the saved bytes (FR-013)"
        )
        assert body in _BODIES, f"{saved_file.rel_path}: saved byte for byte (FR-013)"
    assert {copies[f.rel_path] for f in saved.files} == set(_BODIES)
    transcripts = adapter.order_artefacts / "transcripts"
    for name, (kind, _) in adapter.tree().items():
        mode = stat.S_IMODE(os.lstat(adapter.order_artefacts / name).st_mode)
        if kind == "file":
            assert mode == 0o600, f"{name}: saved files are owner-only 0600, got {oct(mode)} (FR-013)"
        elif (adapter.order_artefacts / name).is_relative_to(transcripts) or name == "transcripts":
            assert mode == 0o700, f"{name}: directories are 0700, got {oct(mode)} (FR-013)"

    inodes = {n: os.lstat(adapter.order_artefacts / n).st_ino for n in copies}
    again = adapter.save()

    assert sorted(again.files, key=lambda f: f.rel_path) == sorted(
        saved.files, key=lambda f: f.rel_path
    ) and again.problems == (), (
        f"a second call returns the same files again and no problem, got {again} (FR-013)"
    )
    assert adapter.files() == copies, "a second call saves nothing a second time (FR-013, once each)"
    assert {n: os.lstat(adapter.order_artefacts / n).st_ino for n in copies} == inodes, (
        "a second call keeps the existing same-hash files rather than replacing them (FR-013)"
    )


# -- T090 ----------------------------------------------------------------------------------------

_SECRET = b"content behind a symlink that must never be read\n"


def _symlink(adapter):
    target = adapter.base / "outside" / "secret.txt"
    adapter.write(target, _SECRET)
    os.symlink(target, adapter.subagents / "link.jsonl")
    return target


def _fifo(adapter):
    os.mkfifo(adapter.subagents / "pipe.jsonl")


def _directory(adapter):
    (adapter.subagents / "folder.jsonl").mkdir()


def _two_unsafe(adapter):
    _fifo(adapter)
    _directory(adapter)


UNSAFE = {
    "symlink": (_symlink, 1),
    "fifo": (_fifo, 1),
    "directory": (_directory, 1),
    "two-unsafe-paths": (_two_unsafe, 2),
}


@pytest.mark.parametrize("case", sorted(UNSAFE))
def test_adapter_unsafe_and_absent(tmp_path, monkeypatch, open_umask, case):
    """FR-015 (US3 scenario 3): an unsafe path is reported, never followed or copied; the rest is saved."""
    mutate, problems = UNSAFE[case]
    adapter = _Adapter(tmp_path)
    adapter.write_session()
    opened = []
    real_os_open, real_open = os.open, builtins.open

    def recording_os_open(path, flags, *rest, **kw):
        opened.append((os.fspath(path), flags))
        return real_os_open(path, flags, *rest, **kw)

    def recording_open(path, *rest, **kw):
        if isinstance(path, (str, bytes, os.PathLike)):
            opened.append((os.fsdecode(path), 0))
        return real_open(path, *rest, **kw)

    target = mutate(adapter)
    monkeypatch.setattr(os, "open", recording_os_open)
    monkeypatch.setattr(builtins, "open", recording_open)
    with _within(20, f"save_transcripts with a {case}"):
        saved = adapter.save()
    monkeypatch.undo()

    assert saved.problems == ("TRANSCRIPT_UNSAFE",) * problems, (
        f"{case}: one TRANSCRIPT_UNSAFE per unsafe path, as bare codes and no path, got {saved.problems} "
        "(FR-015)"
    )
    assert _saved_pairs(saved) == _expected(*_BODIES), (
        f"{case}: the three regular files are still saved, got {saved.files} (FR-015)"
    )
    assert sorted(adapter.files()) == sorted(f.rel_path for f in saved.files), (
        f"{case}: only the regular files are copied (FR-015)"
    )
    if target is not None:
        link = os.fspath(adapter.subagents / "link.jsonl")
        followed = [
            p
            for p, flags in opened
            if p == os.fspath(target) or (p == link and not flags & os.O_NOFOLLOW)
        ]
        assert followed == [], f"{case}: a symlink's target is never opened, opened {followed} (FR-015)"
        assert _SECRET not in adapter.files().values(), f"{case}: the target's bytes are not copied"


def test_adapter_unsafe_existing_target_with_other_hash(tmp_path, open_umask):
    """FR-015 (US3 scenario 3): a saved name that now holds other bytes is unsafe and is not replaced."""
    adapter = _Adapter(tmp_path)
    adapter.write_session()
    first = adapter.save()
    tampered = next(f for f in first.files if f.sha256 == _digest(_SUB_A_BYTES))
    (adapter.order_artefacts / tampered.rel_path).write_bytes(b"not what the session wrote")

    saved = adapter.save()

    assert saved.problems == ("TRANSCRIPT_UNSAFE",), (
        f"an existing target with a different hash is one TRANSCRIPT_UNSAFE, got {saved.problems} (FR-015)"
    )
    assert _saved_pairs(saved) == _expected(_MAIN_BYTES, _SUB_B_BYTES), (
        f"the other regular files are still returned, the tampered one is not, got {saved.files} (FR-015)"
    )
    assert (adapter.order_artefacts / tampered.rel_path).read_bytes() == b"not what the session wrote", (
        "the existing file is never replaced (FR-015)"
    )


@pytest.mark.parametrize("layout", ["no-project-directory", "only-another-session"])
def test_adapter_absent(tmp_path, layout):
    """FR-015 (US3 scenario 4): a session with no transcript is `Saved((), ("TRANSCRIPT_ABSENT",))`."""
    adapter = _Adapter(tmp_path)
    if layout == "only-another-session":
        adapter.write_another_session()

    saved = adapter.save()

    assert saved == Saved((), ("TRANSCRIPT_ABSENT",)), (
        f"{layout}: a session with no transcript returns no file and one TRANSCRIPT_ABSENT, got {saved} "
        "(FR-015)"
    )
    assert adapter.files() == {}, f"{layout}: nothing is saved (FR-015)"


# -- T092 ----------------------------------------------------------------------------------------


def _assert_bare(error, why):
    assert type(error) is RunnerError and error.args == (), (
        f"{why}: a bare RunnerError with no text, got {type(error).__name__}{error.args!r} (FR-014)"
    )
    assert (error.__cause__, error.__context__) == (None, None), f"{why}: no chain (FR-014, FR-016)"


def _failing_nth(real, fail_on, counter):
    def wrapper(*args, **kwargs):
        counter.append(1)
        if len(counter) in fail_on:
            raise OSError(errno.EIO, "injected failure")
        return real(*args, **kwargs)

    return wrapper


@pytest.mark.parametrize("blocker", ["root-parent-is-a-file", "order-directory-is-a-file"])
def test_adapter_io_failure_and_crash_points_unwritable_root(tmp_path, open_umask, blocker):
    """FR-014: an artefact root that cannot be written is a bare RunnerError and writes nothing."""
    plain = tmp_path / "plain-file"
    plain.write_bytes(b"in the way")
    if blocker == "root-parent-is-a-file":
        adapter = _Adapter(tmp_path / "case", artefact_root=plain / "artefacts")
    else:
        adapter = _Adapter(tmp_path / "case", artefact_root=tmp_path / "case" / "art")
        adapter.artefact_root.mkdir()
        adapter.order_artefacts.write_bytes(b"in the way")
    adapter.write_session()
    before = sorted(str(p) for p in tmp_path.rglob("*") if "launch-runner-home" not in str(p))

    with pytest.raises(RunnerError) as raised:
        adapter.save()

    _assert_bare(raised.value, blocker)
    assert plain.read_bytes() == b"in the way"
    after = sorted(str(p) for p in tmp_path.rglob("*") if "launch-runner-home" not in str(p))
    assert after == before, (
        f"{blocker}: no file or directory is left under any name, got new {sorted(set(after) - set(before))} "
        "(FR-014)"
    )


# (patched call, which calls fail, regular files that must exist at final names after the failure)
CRASH_POINTS = {
    "copy-before-link-first-file": ("fsync", {1}, 0),
    "link-of-first-file": ("link", {1}, 0),
    "link-of-second-file": ("link", {2}, 1),
    "link-of-third-file": ("link", {3}, 2),
    "after-link-before-commit": (None, set(), 3),
}


@pytest.mark.parametrize("point", sorted(CRASH_POINTS))
def test_adapter_io_failure_and_crash_points(tmp_path, monkeypatch, open_umask, point):
    """FR-014: a failure or crash at any point leaves a state from which the next call saves once."""
    patched, fail_on, linked = CRASH_POINTS[point]
    adapter = _Adapter(tmp_path)
    adapter.write_session()
    with monkeypatch.context() as patch:
        if patched is not None:
            patch.setattr(os, patched, _failing_nth(getattr(os, patched), fail_on, []))
            with pytest.raises(RunnerError) as raised:
                adapter.save()
            _assert_bare(raised.value, point)
        else:
            adapter.save()  # the process dies before `commit_artefacts`: its result is lost
    left = adapter.files()
    assert len(left) == linked and all(b in _BODIES for b in left.values()), (
        f"{point}: after the failure exactly {linked} complete file(s) are at a final name and no "
        f"partial or temporary file is left, got {sorted(left)} (FR-014)"
    )
    inodes = {n: os.lstat(adapter.order_artefacts / n).st_ino for n in left}

    saved = adapter.save()

    assert saved.problems == () and _saved_pairs(saved) == _expected(*_BODIES), (
        f"{point}: the next teardown saves all three files and reports no problem, got {saved} (FR-014)"
    )
    final = adapter.files()
    assert sorted(final) == sorted(f.rel_path for f in saved.files) and sorted(final.values()) == sorted(
        _BODIES
    ), f"{point}: each file exists exactly once, got {sorted(final)} (FR-013, FR-014)"
    assert all(os.lstat(adapter.order_artefacts / n).st_ino == i for n, i in inodes.items()), (
        f"{point}: a file already saved before the failure is kept, not replaced (FR-014)"
    )


# -- T094 ----------------------------------------------------------------------------------------

_CANARY_MAIN = b'{"text":"' + CANARY.encode() + b'"}\n'
_CANARY_SUB = b'{"role":"sub"}\n'
_CANARY_NAME = f"agent-{CANARY}.jsonl"


def _canary_scenario_order(tmp_path):
    """One order dispatched through the core to the real adapter, with transcripts holding the canary."""
    from software_factory.runners.claude_local import RUNNER_ID, ClaudeLocalRunner

    base = tmp_path / "case"
    base.mkdir()
    repo, sha = make_repo(base)
    wrapper, log, _ = make_wrapper(base)
    kwargs = runner_home_kwargs(base)
    env = {"PATH": os.environ["PATH"], "HOME": str(base), "USER": "tester"}
    runner = ClaudeLocalRunner(root=base / "runner-root", claude=str(wrapper), env=env, **kwargs)
    order_id = "ord_0000000000000001"
    description = launch_description(repo, sha, order_id)
    core = OrderCore(base / "store", {RUNNER_ID: runner}, ids=lambda: f"{1:016x}")
    fields = {
        "intent": "Add a health endpoint",
        "brief": BRIEF,
        "repo": repo,
        "base_sha": sha,
        "runner_id": RUNNER_ID,
        "launch_description": description,
        "deliverable_predicate": {**FIELDS["deliverable_predicate"], "branch": f"factory/{order_id}"},
        "memories": [],
        "conventions": "",
    }
    assert core.create_order("model", fields) == order_id
    request_hash = core.seal_order("operator", order_id)
    status = core.dispatch("operator", order_id, {"request_hash": request_hash, "source": "operator_signal"})
    assert status == "running", "setup: the order is dispatched"
    session_id = json.loads((base / "stub.log.sessions").read_text())[0]["sessionId"]
    checkout = base / "runner-root" / order_id / "work"
    project = kwargs["runner_home"] / ".claude" / "projects" / re.sub(r"[/._]", "-", os.path.realpath(checkout))
    (project / session_id / "subagents").mkdir(parents=True)
    (project / f"{session_id}.jsonl").write_bytes(_CANARY_MAIN)
    (project / session_id / "subagents" / _CANARY_NAME).write_bytes(_CANARY_SUB)
    return core, runner, order_id, description, project / session_id / "subagents", base, kwargs["artefact_root"]


@pytest.mark.parametrize("scenario", ["success", "unsafe", "io-failure"])
def test_canary_never_leaks(tmp_path, monkeypatch, capsys, scenario):
    """FR-016: transcript content and file names reach no event, result, return value or exception."""
    signal_guard.install(monkeypatch)
    core, runner, order_id, description, subagents, base, artefact_root = _canary_scenario_order(tmp_path)
    if scenario == "unsafe":
        os.symlink(base / "store", subagents / f"link-{CANARY}.jsonl")
        os.mkfifo(subagents / f"pipe-{CANARY}.jsonl")
    texts = {}

    def record(label, thunk):
        try:
            texts[label] = repr(thunk())
        except Exception as error:  # noqa: BLE001 - the text of whatever is raised is what is checked
            texts[label] = "".join(traceback.format_exception(error))
            texts[label + " (chain)"] = repr((error.__cause__, error.__context__))
            return error
        return None

    if scenario == "io-failure":
        def injected(*args, **kwargs):
            raise OSError(errno.EIO, f"{CANARY} {args}")

        with monkeypatch.context() as patch:
            patch.setattr(os, "link", injected)
            refused = record("cancel_order", lambda: core.cancel_order("operator", order_id))
            direct = record(
                "save_transcripts",
                lambda: runner.save_transcripts(
                    order_id, _handle_of(base), description
                ),
            )
        assert isinstance(refused, FactoryError) and str(refused.code) == "TRANSCRIPT_NOT_SAVED", (
            f"a save that fails with an OSError refuses the teardown with TRANSCRIPT_NOT_SAVED, got {refused!r} (FR-014)"
        )
        assert type(direct) is RunnerError and direct.args == (), (
            f"the adapter raises a bare RunnerError whatever the OSError said, got {direct!r} (FR-016)"
        )
        record("teardown_order", lambda: core.teardown_order("operator", order_id))
    else:
        record("cancel_order", lambda: core.cancel_order("operator", order_id))
        record("teardown_order", lambda: core.teardown_order("operator", order_id))

    store = SqliteStore(base / "store")
    events = store.read_events(order_id)
    texts["events"] = json.dumps(events, default=str)
    export = io.StringIO()
    store.export_events(export)
    texts["export"] = export.getvalue()
    out = capsys.readouterr()
    texts["stdout"], texts["stderr"] = out.out, out.err

    for label, text in texts.items():
        assert CANARY not in text, (
            f"{scenario}: no transcript content or file name may appear in the {label} (FR-016)"
        )
    # The paths above must have done their work: a run that saved nothing proves nothing.
    kinds = [(e["type"], e["reason"]) for e in events]
    assert kinds.count(("transcript_saved", None)) == 2 and ("released", None) in kinds, (
        f"{scenario}: both transcripts are saved and the session released, got {kinds} (FR-013, FR-016)"
    )
    if scenario == "unsafe":
        assert kinds.count(("usage_missing", "TRANSCRIPT_UNSAFE")) == 2, (
            f"unsafe: one usage_missing per unsafe path, got {kinds} (FR-015)"
        )
    saved = [
        p.read_bytes() for p in (artefact_root / order_id).rglob("*") if p.is_file()
    ]
    assert sorted(saved) == sorted([_CANARY_MAIN, _CANARY_SUB]), (
        f"{scenario}: the saved copies hold the transcripts' bytes, got {len(saved)} file(s) (FR-013)"
    )


def _handle_of(base):
    return json.loads((base / "stub.log.sessions").read_text())[0]["id"]


# -- T189 ----------------------------------------------------------------------------------------
# Review follow-ups to the adapter (plan-sourced: tasks.md T189/T190, research.md R6, contracts/transcripts.md).

_OTHER_SESSION_ID = "00000000-0000-4000-8000-000000000000"


def _list_a_second_session(adapter):
    """List another session for the order's checkout, with the id of `write_another_session`'s files."""
    path = adapter.base / "stub.log.sessions"
    sessions = json.loads(path.read_text())
    sessions.append(
        {**sessions[0], "id": "feedface", "sessionId": _OTHER_SESSION_ID, "name": "another session"}
    )
    path.write_text(json.dumps(sessions))
    assert sorted(s["id"] for s in sessions) == sorted([adapter.handle, "feedface"]), "setup: two sessions"


def _case_two_listed_sessions(tmp_path):
    """FR-013: release removes every listed session, so every listed session's transcripts are saved."""
    adapter = _Adapter(tmp_path)
    adapter.write_session()
    adapter.write_another_session()
    _list_a_second_session(adapter)
    try:
        saved = adapter.save()
    except RunnerError as error:
        # Refusing is the other allowed outcome: teardown is then refused and nothing is removed (FR-014).
        _assert_bare(error, "two listed sessions")
        return
    assert saved.problems == (), f"two listed sessions: no problem expected, got {saved.problems} (FR-013)"
    assert _saved_pairs(saved) == _expected(*_BODIES, _OTHER_BYTES, _OTHER_SUB_BYTES), (
        "two listed sessions: release removes both, so the main and subagent transcripts of both must be "
        f"saved (or save_transcripts must raise RunnerError), got {saved.files} (FR-013)"
    )
    copies = adapter.files()
    assert sorted(copies) == sorted(f.rel_path for f in saved.files) and set(copies.values()) == {
        *_BODIES,
        _OTHER_BYTES,
        _OTHER_SUB_BYTES,
    }, f"two listed sessions: both sessions' bytes sit in the artefacts, once each (FR-013)"


def _relocate(adapter, link, name):
    """Move the real directory `link` away and put a symlink to it in its place."""
    real = adapter.base / "relocated" / name
    real.parent.mkdir(exist_ok=True)
    os.rename(link, real)
    os.symlink(real, link)
    assert os.path.islink(link) and (real / ".").is_dir(), "setup: the path is a symlink to a directory"


def _case_symlinked_directory(tmp_path):
    """FR-015: a symlinked project directory, `projects` or `.claude` is not followed and is unsafe."""
    for name in ("project-directory", "projects", ".claude"):
        adapter = _Adapter(tmp_path / name.strip("."))
        adapter.write_session()
        link = {
            "project-directory": adapter.project,
            "projects": adapter.home / ".claude" / "projects",
            ".claude": adapter.home / ".claude",
        }[name]
        _relocate(adapter, link, name.strip("."))

        with _within(20, f"save_transcripts with a symlinked {name}"):
            saved = adapter.save()

        assert saved.files == (), (
            f"symlinked {name}: nothing under a symlinked directory is copied, got {saved.files} (FR-015)"
        )
        assert adapter.files() == {}, f"symlinked {name}: no file is written to the artefacts (FR-015)"
        assert saved.problems == ("TRANSCRIPT_UNSAFE",), (
            f"symlinked {name}: the symlinked directory is one TRANSCRIPT_UNSAFE, got {saved.problems} "
            "(FR-015)"
        )


def _case_retry_fsyncs_reused_target_directory(tmp_path, monkeypatch):
    """FR-014: a retry that keeps a same-hash file makes its directory entry durable before returning it."""
    adapter = _Adapter(tmp_path)
    adapter.write_session()
    real_fsync = os.fsync

    def is_directory(fd):
        return stat.S_ISDIR(os.fstat(fd).st_mode)

    def failing_directory_fsync(fd):
        if is_directory(fd):
            raise OSError(errno.EIO, "injected failure")
        return real_fsync(fd)

    with monkeypatch.context() as patch:
        patch.setattr(os, "fsync", failing_directory_fsync)
        with pytest.raises(RunnerError) as raised:
            adapter.save()
    _assert_bare(raised.value, "directory fsync failure")
    kept = adapter.files()
    assert kept, "setup: the first attempt linked a file before its directory fsync failed"
    reused_dirs = {
        os.stat((adapter.order_artefacts / name).parent).st_ino for name in kept
    }

    synced = []

    def counting_fsync(fd):
        if is_directory(fd):
            synced.append(os.fstat(fd).st_ino)
        return real_fsync(fd)

    with monkeypatch.context() as patch:
        patch.setattr(os, "fsync", counting_fsync)
        saved = adapter.save()

    assert saved.problems == () and _saved_pairs(saved) == _expected(*_BODIES), (
        f"the retry saves all three files, got {saved} (FR-014)"
    )
    missing = reused_dirs - set(synced)
    assert not missing, (
        "the retry returned a same-hash file found at its final name without fsyncing the directory that "
        f"holds it ({len(missing)} such director(y/ies) not fsynced; the first attempt's fsync of it failed) "
        "(FR-014)"
    )


@pytest.mark.parametrize(
    "case", ["two-listed-sessions", "symlinked-directory", "retry-fsyncs-reused-target-directory"]
)
def test_adapter_review_followups(tmp_path, monkeypatch, open_umask, case):
    """FR-013, FR-014, FR-015: no listed session is removed unsaved; symlinked dirs are unsafe; durable reuse."""
    if case == "two-listed-sessions":
        _case_two_listed_sessions(tmp_path)
    elif case == "symlinked-directory":
        _case_symlinked_directory(tmp_path)
    else:
        _case_retry_fsyncs_reused_target_directory(tmp_path, monkeypatch)


# -- T191 ----------------------------------------------------------------------------------------
# Plan-sourced: tasks.md T089/T093 ("fsync file and directory"), research.md R6, contracts/transcripts.md.


def _created_directories(adapter, before):
    """Every directory the capture created: the new entries under the artefact root, and the root itself."""
    created = [p for p in adapter.artefact_root.rglob("*") if p.is_dir() and p not in before]
    if adapter.artefact_root not in before:
        created.append(adapter.artefact_root)
    return created


def test_adapter_fsyncs_new_directory_parents(tmp_path, monkeypatch, open_umask):
    """FR-013, FR-014: a directory's entry is durable only once its parent is fsynced; a failure is bare."""
    adapter = _Adapter(tmp_path / "first")
    adapter.write_session()
    assert not adapter.artefact_root.exists(), "setup: a first capture, the artefact root does not exist"
    before = set()
    real_fsync = os.fsync
    synced = set()

    def recording_fsync(fd):
        if stat.S_ISDIR(os.fstat(fd).st_mode):
            synced.add(os.fstat(fd).st_ino)
        return real_fsync(fd)

    with monkeypatch.context() as patch:
        patch.setattr(os, "fsync", recording_fsync)
        saved = adapter.save()

    assert saved.problems == () and _saved_pairs(saved) == _expected(*_BODIES), (
        f"setup: the first capture saves the main and both subagent transcripts, got {saved} (FR-013)"
    )
    created = _created_directories(adapter, before)
    names = {str(d.relative_to(adapter.base)) for d in created}
    assert {"launch-artefacts", f"launch-artefacts/{ORDER_ID}", f"launch-artefacts/{ORDER_ID}/transcripts"} <= names, (
        f"setup: the capture creates the artefact root, the order directory and transcripts, got {sorted(names)}"
    )
    assert len(names) >= 4, f"setup: a subagent transcript needs a nested directory too, got {sorted(names)}"
    unsynced = sorted(
        str(d.parent.relative_to(adapter.base)) or "."
        for d in created
        if os.stat(d.parent).st_ino not in synced
    )
    assert not unsynced, (
        "every directory created on the first capture must have its parent directory fsynced before the "
        f"call returns (a new entry is not durable until then); parents never fsynced: {unsynced} "
        "(FR-013, FR-014)"
    )

    holding_files = {(adapter.order_artefacts / f.rel_path).parent for f in saved.files}
    only_parents = {d.parent for d in created} - holding_files
    assert adapter.base in only_parents, "setup: the artefact root's parent is a parent of a new directory"
    for index, parent in enumerate(sorted(only_parents)):
        relative = parent.relative_to(adapter.base)
        case = _Adapter(tmp_path / f"fail-{index}")
        case.write_session()
        target = case.base / relative
        assert not case.artefact_root.exists(), "setup: a first capture"

        def failing_parent_fsync(fd, target=target):
            if stat.S_ISDIR(os.fstat(fd).st_mode) and os.fstat(fd).st_ino == os.stat(target).st_ino:
                raise OSError(errno.EIO, "injected failure")
            return real_fsync(fd)

        with monkeypatch.context() as patch:
            patch.setattr(os, "fsync", failing_parent_fsync)
            with pytest.raises(RunnerError) as raised:
                case.save()
        _assert_bare(raised.value, f"fsync of {relative} (the parent of a new directory) failing")
