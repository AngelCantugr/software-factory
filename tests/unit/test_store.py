"""Store path safety and creation (FR-001, FR-013, FR-014).

API pinned by these tests (the GREEN tasks implement against it):
  Store(store_root, *, ids=<callable returning 16 hex chars>)  opens/creates the root
  Store.create_order(record: dict) -> order_id   builds the order directory and returns its id
  Store.read_order(order_id) -> dict             reads order.json
  Store.list_order_ids() -> list[str]            safe enumeration of valid order ids
  Store.append_event(order_id, event: dict) -> dict   appends one line to events.jsonl; returns the
                                                 stored event (caller's fields + order_id + seq)
  Store.read_events(order_id) -> list[dict]      complete events in seq order (torn tail ignored)
"""

import os
import re
import stat
from contextlib import contextmanager

import pytest

from software_factory.errors import FactoryError, ReasonCode

ID_RE = re.compile(r"^ord_[0-9a-f]{16}$")


def _try(fn, *args, **kwargs):
    """Run fn and return (value, exception) so tests assert on behavior, not on a crash."""
    try:
        return fn(*args, **kwargs), None
    except Exception as exc:  # noqa: BLE001 - reported through the caller's assertion message
        return None, exc


def _ok(what, fn, *args, **kwargs):
    value, exc = _try(fn, *args, **kwargs)
    assert exc is None, f"{what} must succeed, but raised {exc!r}"
    return value


def _refused(what, code, fn, *args, **kwargs):
    _, exc = _try(fn, *args, **kwargs)
    assert isinstance(exc, FactoryError), f"{what} must raise FactoryError({code}), got {exc!r}"
    assert exc.code == code, f"{what} must raise {code}, got {exc.code}"


def Store(*args, **kwargs):
    from software_factory.store import Store as _Store

    return _Store(*args, **kwargs)


def _new(root, **kw):
    return _ok("opening the store", Store, root, **kw)


@contextmanager
def _umask(mask):
    old = os.umask(mask)
    try:
        yield
    finally:
        os.umask(old)


def _record(repo="repo-a"):
    return {"repo": repo, "status": "draft", "version": 1}


def _mode(path):
    return stat.S_IMODE(os.lstat(path).st_mode)


@pytest.mark.parametrize(
    "bad_id",
    [
        "../x",
        "ord_0123456789abcdef/../x",
        "ord_0123456789abcde",
        "ord_0123456789abcdef0",
        "ord_0123456789ABCDEF",
        "ord_0123456789abcdeg",
        "ord_0123456789abcdef\n",
        "0123456789abcdef",
        "",
        "ABS",
    ],
)
def test_invalid_order_id_is_not_found(store_root, fixed_ids, tmp_path, monkeypatch, bad_id):
    store = _new(store_root, ids=fixed_ids)
    before = sorted(os.listdir(store_root))

    # An "order" outside the root that a traversal or absolute id would reach.
    outside = tmp_path / "x"
    outside.mkdir(exist_ok=True)
    (outside / "order.json").write_text('{"repo": "leak"}')
    if bad_id == "ABS":
        bad_id = str(outside)

    opened = []
    real_open = os.open

    def spy_open(path, *args, **kwargs):
        opened.append(path)
        return real_open(path, *args, **kwargs)

    monkeypatch.setattr(os, "open", spy_open)
    _, exc = _try(store.read_order, bad_id)
    monkeypatch.undo()

    assert isinstance(exc, FactoryError) and exc.code == ReasonCode.ORDER_NOT_FOUND, (
        f"id {bad_id!r} does not match ^ord_[0-9a-f]{{16}}$ and must raise ORDER_NOT_FOUND "
        f"(FR-014), got {exc!r}"
    )
    assert opened == [], f"no file may be opened for an invalid id, saw {opened!r} (FR-014)"
    assert sorted(os.listdir(store_root)) == before, "store root must be untouched (FR-014)"


def test_generated_id_format(store_root, fixed_ids):
    store = _new(store_root, ids=fixed_ids)

    first = _ok("create_order", store.create_order, _record())
    second = _ok("create_order", store.create_order, _record())

    # fixed_ids yields 0000000000000001, 0000000000000002, ... (FR-001: id from injected source)
    assert first == "ord_0000000000000001", "id must be ord_ + the injected source's value (FR-001)"
    assert second == "ord_0000000000000002", "each order gets a distinct id (FR-001)"
    assert os.path.isdir(store_root / first), "the order directory is named by its id (FR-001)"

    # With no injected source, ids still follow the pattern and are unique.
    default_store = _new(store_root.parent / "store-default")
    ids = {_ok("create_order", default_store.create_order, _record()) for _ in range(5)}
    assert len(ids) == 5, "five creations must yield five unique ids (FR-001)"
    for order_id in ids:
        assert ID_RE.fullmatch(order_id), f"{order_id!r} must be ord_ + 16 lowercase hex (FR-014)"


def test_symlinked_root_refused_and_root_mode(store_root, tmp_path):
    real = tmp_path / "real"
    real.mkdir()
    link = tmp_path / "link"
    link.symlink_to(real, target_is_directory=True)

    _refused("opening a symlinked store root (FR-014)", ReasonCode.UNSAFE_STORE_PATH, Store, link)

    with _umask(0o000):  # a permissive umask must not widen the root
        _new(store_root)
    assert os.path.isdir(store_root) and not os.path.islink(store_root), (
        "opening a missing root must create it as a real directory (FR-014)"
    )
    assert _mode(store_root) == 0o700, (
        f"a newly created root must be 0700, got {_mode(store_root):o} (FR-014)"
    )


def test_create_renames_into_place_and_collision_retries(store_root, fixed_ids, monkeypatch):
    store = _new(store_root, ids=fixed_ids)

    # Occupy the first id the source will produce with a non-empty foreign order.
    taken = store_root / "ord_0000000000000001"
    taken.mkdir(mode=0o700)
    (taken / "order.json").write_text('{"repo": "pre-existing"}')

    renames = []
    real_rename, real_replace = os.rename, os.replace

    def _wrap(real):
        def wrapped(src, dst, *args, **kwargs):
            renames.append((os.fspath(src), os.fspath(dst)))
            return real(src, dst, *args, **kwargs)

        return wrapped

    monkeypatch.setattr(os, "rename", _wrap(real_rename))
    monkeypatch.setattr(os, "replace", _wrap(real_replace))
    order_id, exc = _try(store.create_order, _record("repo-b"))
    monkeypatch.undo()
    assert exc is None, f"create_order must succeed after a collision, raised {exc!r} (FR-014)"

    # The first id collided, so the order must take the next id from the source.
    assert order_id == "ord_0000000000000002", (
        f"a collision must retry with a new id, got {order_id!r} (FR-014)"
    )
    # The foreign order was not merged into or altered (FR-014: no merge on collision).
    assert sorted(os.listdir(taken)) == ["order.json"], "collided directory must not be merged into"
    assert (taken / "order.json").read_text() == '{"repo": "pre-existing"}'

    # Built under a .tmp-<random> name and renamed into place under the final id.
    final_renames = [r for r in renames if os.path.basename(r[1]) == order_id]
    assert final_renames, f"order must be renamed into place as {order_id}, saw {renames!r} (FR-014)"
    src_name = os.path.basename(final_renames[0][0])
    assert re.fullmatch(r"\.tmp-.+", src_name), (
        f"order must be built in a .tmp-<random> directory, built in {src_name!r} (FR-014)"
    )
    # Nothing left behind and the order is complete and readable.
    assert [n for n in os.listdir(store_root) if n.startswith(".tmp-")] == [], (
        "no .tmp-* directory may remain after creation (FR-014)"
    )
    assert _ok("read_order", store.read_order, order_id)["repo"] == "repo-b", (
        "the created order must be readable with its fields (FR-014)"
    )


def test_enumeration_skips_unsafe_entries(store_root, fixed_ids, tmp_path):
    store = _new(store_root, ids=fixed_ids)
    assert _ok("list_order_ids", store.list_order_ids) == [], "an empty store enumerates to an empty list (FR-013)"

    a = _ok("create_order", store.create_order, _record("repo-a"))
    b = _ok("create_order", store.create_order, _record("repo-b"))

    # .tmp-* directory, even with an order.json inside
    (store_root / ".tmp-abc123").mkdir()
    (store_root / ".tmp-abc123" / "order.json").write_text("{}")
    # valid id, but no order.json (partial creation)
    (store_root / "ord_00000000000000aa").mkdir()
    # invalid ids, even with an order.json inside
    for name in ("not_an_order", "ord_00000000000000AB", "ord_123"):
        (store_root / name).mkdir()
        (store_root / name / "order.json").write_text("{}")
    # valid-id symlink to a real order directory elsewhere
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (elsewhere / "order.json").write_text("{}")
    (store_root / "ord_00000000000000bb").symlink_to(elsewhere, target_is_directory=True)
    # valid id that is a plain file, not a directory
    (store_root / "ord_00000000000000cc").write_text("{}")

    assert sorted(_ok("list_order_ids", store.list_order_ids)) == sorted([a, b]), (
        "enumeration must return only real order directories with a valid id and order.json, "
        "skipping .tmp-*, missing order.json, symlinks, files and invalid ids (FR-013, FR-014)"
    )


def test_files_owner_only_and_symlinks_refused(store_root, fixed_ids, tmp_path):
    with _umask(0o000):  # a permissive umask must not widen anything the store creates
        store = _new(store_root, ids=fixed_ids)
        order_id = _ok("create_order", store.create_order, _record())
        mode_dir = _mode(store_root / order_id)
        mode_file = _mode(store_root / order_id / "order.json")
    assert mode_dir == 0o700, f"order directory must be 0700, got {mode_dir:o} (FR-014)"
    assert mode_file == 0o600, f"order.json must be 0600, got {mode_file:o} (FR-014)"

    # A symlinked order.json is refused, not followed.
    secret = tmp_path / "secret.json"
    secret.write_text('{"repo": "leak"}')
    order_json = store_root / order_id / "order.json"
    order_json.unlink()
    order_json.symlink_to(secret)
    _refused("reading a symlinked order file (FR-014)", ReasonCode.UNSAFE_STORE_PATH,
             store.read_order, order_id)

    # A symlinked order directory is refused, not followed.
    other = _ok("create_order", store.create_order, _record("repo-b"))
    moved = tmp_path / "moved"
    os.rename(store_root / other, moved)
    (store_root / other).symlink_to(moved, target_is_directory=True)
    _refused("reading a symlinked order directory (FR-014)", ReasonCode.UNSAFE_STORE_PATH,
             store.read_order, other)


def _event(type_="created", version=1, **extra):
    event = {
        "type": type_,
        "version": version,
        "from_status": None,
        "to_status": "draft",
        "at": "2026-01-01T12:00:00+00:00",
        "actor": "operator",
        "reason": None,
    }
    event.update(extra)
    return event


def _events_path(store_root, order_id):
    return store_root / order_id / "events.jsonl"


def test_append_event_assigns_sequential_seq(store_root, fixed_ids, monkeypatch):
    store = _new(store_root, ids=fixed_ids)
    order_id = _ok("create_order", store.create_order, _record())

    fsyncs = []
    real_fsync = os.fsync

    def spy_fsync(fd):
        fsyncs.append(fd)
        return real_fsync(fd)

    stored = []
    for version, type_ in ((1, "created"), (2, "sealed"), (3, "dispatched")):
        before = len(fsyncs)
        monkeypatch.setattr(os, "fsync", spy_fsync)
        value, exc = _try(store.append_event, order_id, _event(type_, version))
        monkeypatch.undo()
        assert exc is None, f"append_event must succeed, but raised {exc!r} (FR-012)"
        assert len(fsyncs) > before, f"event {type_!r} must be fsynced when appended (FR-012)"
        stored.append(value)

    assert [e["seq"] for e in stored] == [1, 2, 3], (
        f"append_event must return events with seq 1, 2, 3, got {[e.get('seq') for e in stored]!r} "
        "(FR-012)"
    )

    raw = _events_path(store_root, order_id).read_bytes()
    assert raw.endswith(b"\n"), "every event line must be newline-terminated (FR-012)"
    lines = raw.split(b"\n")[:-1]
    assert len(lines) == 3, f"one JSON line per event: expected 3 lines, got {len(lines)} (FR-012)"
    import json

    parsed = [json.loads(line) for line in lines]
    assert [e["seq"] for e in parsed] == [1, 2, 3], "seq must increase from 1 in the file (FR-012)"
    assert [e["version"] for e in parsed] == [1, 2, 3], (
        "the order.json version each event belongs to must be recorded (FR-012)"
    )
    assert [e["type"] for e in parsed] == ["created", "sealed", "dispatched"], (
        "events must keep their type in append order (FR-012)"
    )
    assert all(e["order_id"] == order_id for e in parsed), (
        "every event must record its order id (FR-012)"
    )
    for field in ("from_status", "to_status", "at", "actor", "reason"):
        assert field in parsed[0], f"event must record {field!r} (FR-012)"
    assert parsed[0]["actor"] == "operator", "event must record the actor given (FR-012)"
    assert parsed[0]["to_status"] == "draft", "event must record to_status given (FR-012)"

    assert _ok("read_events", store.read_events, order_id) == parsed, (
        "read_events must return the appended events in seq order (FR-012)"
    )


def test_torn_last_line_ignored_by_readers(store_root, fixed_ids):
    store = _new(store_root, ids=fixed_ids)
    order_id = _ok("create_order", store.create_order, _record())
    _ok("append_event", store.append_event, order_id, _event("created", 1))
    _ok("append_event", store.append_event, order_id, _event("sealed", 2))

    # Simulate a crash mid-append: a final line with no terminating newline.
    with open(_events_path(store_root, order_id), "ab") as fh:
        fh.write(b'{"order_id": "' + order_id.encode() + b'", "seq": 3, "type": "dispatc')

    events = _ok("read_events", store.read_events, order_id)
    assert [e["seq"] for e in events] == [1, 2], (
        f"a final line without a newline must be ignored by readers, got {events!r} (FR-012)"
    )

    # Clean log of lines 1-2 plus an unterminated final line that happens to parse as JSON.
    path = _events_path(store_root, order_id)
    clean = path.read_bytes().split(b'{"order_id": "' + order_id.encode() + b'", "seq": 3')[0]
    path.write_bytes(clean + b'{"seq": 3, "type": "dispatched"}')
    assert clean.endswith(b"\n") and clean.count(b"\n") == 2, "test setup: two clean lines"
    events = _ok("read_events", store.read_events, order_id)
    assert [e["seq"] for e in events] == [1, 2], (
        f"an unterminated final line must be ignored even if it parses as JSON, got {events!r} "
        "(research R4)"
    )


def test_append_truncates_torn_line(store_root, fixed_ids):
    import json

    store = _new(store_root, ids=fixed_ids)
    order_id = _ok("create_order", store.create_order, _record())
    _ok("append_event", store.append_event, order_id, _event("created", 1))
    path = _events_path(store_root, order_id)
    good = path.read_bytes()

    torn = b'{"order_id": "' + order_id.encode() + b'", "seq": 2, "type": "seal'
    with open(path, "ab") as fh:
        fh.write(torn)

    stored = _ok("append_event", store.append_event, order_id, _event("sealed", 2))
    assert stored["seq"] == 2, (
        f"the torn line never completed, so the next event takes seq 2, got {stored.get('seq')!r} "
        "(FR-012)"
    )

    raw = path.read_bytes()
    assert torn not in raw, "the torn fragment must be truncated before the next append (FR-012)"
    assert raw.startswith(good), "complete earlier events must be left byte-for-byte intact (FR-012)"
    assert raw.endswith(b"\n") and raw.count(b"\n") == 2, (
        f"file must hold exactly two newline-terminated events, got {raw!r} (FR-012)"
    )
    parsed = [json.loads(line) for line in raw.split(b"\n")[:-1]]
    assert [(e["seq"], e["type"]) for e in parsed] == [(1, "created"), (2, "sealed")], (
        f"log must be the complete event, then the new one, got {parsed!r} (FR-012)"
    )


# -- reconcile (FR-012, SC-005; research R4) ----------------------------------------------------
#
#   Store.commit(order_id, record, last_commit) -> dict   replaces order.json, version+1
#   Store.reconcile(order_id)                             appends the one event a crash between
#                                                         commit and append left missing


def _reconcile(store, order_id):
    # getattr inside the lambda so a missing method surfaces as a message-bearing assertion.
    return _ok("reconcile", lambda: getattr(store, "reconcile")(order_id))


def _last_commit(type_, from_status, to_status, actor="operator", reason=None):
    return {
        "type": type_,
        "actor": actor,
        "reason": reason,
        "from_status": from_status,
        "to_status": to_status,
    }


def _seeded_through_sealed(store):
    """created (v1) and sealed (v2) both committed and logged; returns the order id."""
    order_id = _ok("create_order", store.create_order, _record())
    _ok("append_event", store.append_event, order_id, _event("created", 1))
    sealed = _last_commit("sealed", "draft", "sealed")
    _ok("commit sealed", store.commit, order_id, {**_record(), "status": "sealed"}, sealed)
    _ok("append_event", store.append_event, order_id,
        _event("sealed", 2, from_status="draft", to_status="sealed"))
    return order_id


def _crash_after_dispatch_commit(store, order_id):
    """Commit the dispatch (v3) and 'crash' before its event is appended."""
    approval = {
        "source": "operator_signal",
        "request_hash": "sha256:" + "ab" * 32,
        "at": "2026-01-01T12:05:00+00:00",
    }
    record = {**_record(), "status": "launching", "approval": approval}
    last = _last_commit("dispatched", "sealed", "launching")
    _ok("commit dispatched", store.commit, order_id, record, last)
    return approval, last


def test_reconcile_rebuilds_missing_event_from_last_commit(store_root, fixed_ids):
    store = _new(store_root, ids=fixed_ids)
    order_id = _seeded_through_sealed(store)
    approval, last = _crash_after_dispatch_commit(store, order_id)

    stored_order = _ok("read_order", store.read_order, order_id)
    assert stored_order["version"] == 3, "test setup: three commits make order.json version 3"
    before = _events_path(store_root, order_id).read_bytes()
    assert len(_ok("read_events", store.read_events, order_id)) == 2, "test setup: event 3 missing"

    _reconcile(store, order_id)

    events = _ok("read_events", store.read_events, order_id)
    assert len(events) == 3, (
        f"reconcile must append exactly one missing event (2 -> 3 events), got {len(events)} "
        "(FR-012, SC-005)"
    )
    raw = _events_path(store_root, order_id).read_bytes()
    assert raw.startswith(before), "earlier events must stay byte-for-byte intact (FR-012)"

    rebuilt = events[2]
    assert rebuilt["seq"] == 3, f"the rebuilt event takes the next seq 3, got {rebuilt.get('seq')!r}"
    assert rebuilt["order_id"] == order_id, "rebuilt event must record the order id (FR-012)"
    # Rebuilt exactly from order.json.last_commit (research R4, plan-mandated: "rebuilt exactly
    # from `order.json.last_commit` (original type, actor and reason)"; FR-012 covers type, status
    # change, actor and reason code).
    assert rebuilt["type"] == "dispatched", (
        f"rebuilt event must keep last_commit's original type, got {rebuilt.get('type')!r} (FR-012)"
    )
    assert rebuilt["actor"] == "operator", "rebuilt event must keep last_commit's actor (FR-012)"
    assert rebuilt["reason"] is None, "rebuilt event must keep last_commit's reason (FR-012)"
    assert rebuilt["from_status"] == "sealed" and rebuilt["to_status"] == "launching", (
        f"rebuilt event must carry the old and new status, got "
        f"{rebuilt.get('from_status')!r} -> {rebuilt.get('to_status')!r} (FR-012)"
    )
    # Plan-mandated (research R4): the event carries the version it belongs to, and is marked.
    assert rebuilt["version"] == 3, (
        f"rebuilt event must carry order.json's version 3, got {rebuilt.get('version')!r} (R4)"
    )
    assert rebuilt.get("recovered") is True, "a rebuilt event must have recovered == true (R4)"
    assert isinstance(rebuilt.get("at"), str) and rebuilt["at"], (
        "rebuilt event must carry a timestamp (FR-012)"
    )
    # Plan-mandated (research R4): a recovered dispatched event takes the SC-002 join fields.
    assert rebuilt.get("request_hash") == approval["request_hash"], (
        "recovered dispatched event must take request_hash from order.json.approval (R4)"
    )
    assert rebuilt.get("approval_source") == approval["source"], (
        "recovered dispatched event must take approval_source from order.json.approval (R4)"
    )
    assert not any(e.get("recovered") for e in events[:2]), (
        "events appended normally must not be marked recovered (R4)"
    )
    assert _ok("read_order", store.read_order, order_id) == stored_order, (
        "reconcile must not alter order.json: the order stays in its committed state (SC-005)"
    )

    # Same recovery for a commit with no status change (original type kept, not hard-coded).
    other = _seeded_through_sealed(store)
    _ok("commit", store.commit, other, {**_record(), "status": "sealed"},
        _last_commit("late_handle", "sealed", "sealed", actor="core", reason="LAUNCH_NOT_FOUND"))
    _reconcile(store, other)
    got = _ok("read_events", store.read_events, other)
    assert [(e["type"], e["actor"], e["reason"]) for e in got[2:]] == [
        ("late_handle", "core", "LAUNCH_NOT_FOUND")
    ], f"reconcile must rebuild type, actor and reason from last_commit, got {got[2:]!r} (FR-012)"
    assert got[2]["recovered"] is True and got[2]["version"] == 3


def _snapshot(root):
    """Every path under root with its type, size, mtime and bytes."""
    snap = {}
    for dirpath, dirnames, filenames in os.walk(root):
        for name in dirnames + filenames:
            path = os.path.join(dirpath, name)
            st = os.lstat(path)
            data = open(path, "rb").read() if stat.S_ISREG(st.st_mode) else None
            snap[path] = (stat.S_IFMT(st.st_mode), st.st_size, st.st_mtime_ns, data)
    return snap


def _age_everything(root):
    for dirpath, dirnames, filenames in os.walk(root, topdown=False):
        for name in dirnames + filenames:
            os.utime(os.path.join(dirpath, name), ns=(10**9, 10**9))
        os.utime(dirpath, ns=(10**9, 10**9))


def test_reconcile_noop_and_reads_never_write(store_root, fixed_ids):
    store = _new(store_root, ids=fixed_ids)
    synced = _seeded_through_sealed(store)  # version 2, last event version 2
    missing = _seeded_through_sealed(store)
    _crash_after_dispatch_commit(store, missing)  # version 3, last event version 2
    # An event-only refusal carries the current version, so it is not a missing event either.
    refused = _seeded_through_sealed(store)
    _ok("append_event", store.append_event, refused,
        _event("dispatch_refused", 2, from_status="sealed", to_status="sealed",
               reason="HASH_MISMATCH"))

    # Reads never write, even when an event is missing.
    _age_everything(store_root)
    before = _snapshot(store_root)
    for order_id in (synced, missing, refused):
        _ok("read_order", store.read_order, order_id)
        _ok("read_events", store.read_events, order_id)
    _ok("list_order_ids", store.list_order_ids)
    after = _snapshot(store_root)
    assert after == before, (
        "read_order, read_events and list_order_ids must not create, modify or touch any file or "
        f"directory, even with a missing event; differences: "
        f"{sorted(set(after) ^ set(before)) or [p for p in before if before[p] != after.get(p)]} "
        "(FR-012, research R4)"
    )
    assert len(_ok("read_events", store.read_events, missing)) == 2, (
        "reading must not have repaired the missing event (FR-012, research R4)"
    )

    # Reconcile is a no-op when the last event's version equals order.json.version.
    for order_id in (synced, refused):
        path = _events_path(store_root, order_id)
        raw = path.read_bytes()
        order_before = _ok("read_order", store.read_order, order_id)
        _reconcile(store, order_id)
        assert path.read_bytes() == raw, (
            f"reconcile must append nothing when the last event's version equals "
            f"order.json.version, but the log of {order_id} changed (FR-012)"
        )
        assert _ok("read_order", store.read_order, order_id) == order_before, (
            "a no-op reconcile must not change order.json (FR-012)"
        )

    # Reconcile heals once, then is a no-op: the missing event is never appended twice.
    _reconcile(store, missing)
    healed = _events_path(store_root, missing).read_bytes()
    assert healed.count(b"\n") == 3, (
        f"reconcile of a missing event must append exactly one line, got {healed!r} (FR-012)"
    )
    _reconcile(store, missing)
    assert _events_path(store_root, missing).read_bytes() == healed, (
        "a second reconcile must append nothing: one event per commit (FR-012)"
    )


def test_reconcile_timestamp_and_missing_fields(store_root, fixed_ids, fixed_clock):
    store = _new(store_root, ids=fixed_ids, clock=fixed_clock)

    # `at` is the record's updated_at when present.
    stamped = _seeded_through_sealed(store)
    _ok("commit", store.commit, stamped,
        {**_record(), "status": "sealed", "updated_at": "2025-06-30T08:15:00+00:00"},
        _last_commit("late_handle", "sealed", "sealed", actor="core"))
    _reconcile(store, stamped)
    got = _ok("read_events", store.read_events, stamped)
    assert got[2]["at"] == "2025-06-30T08:15:00+00:00", (
        f"rebuilt event must take the record's updated_at, got {got[2].get('at')!r} (FR-012)"
    )

    # Otherwise `at` is the injected clock's value, as ISO 8601.
    unstamped = _seeded_through_sealed(store)
    _ok("commit", store.commit, unstamped, {**_record(), "status": "sealed"},
        _last_commit("late_handle", "sealed", "sealed", actor="core"))
    _reconcile(store, unstamped)
    got = _ok("read_events", store.read_events, unstamped)
    assert got[2]["at"] == fixed_clock().isoformat() == "2026-01-01T12:00:00+00:00", (
        f"rebuilt event must take the injected clock's time, got {got[2].get('at')!r} (FR-012)"
    )

    # A missing event with no last_commit is MISSING_FIELD and appends nothing.
    no_last = _ok("create_order", store.create_order, _record())
    path = _events_path(store_root, no_last)
    before = path.read_bytes() if path.exists() else None
    _refused("reconcile without last_commit", ReasonCode.MISSING_FIELD, store.reconcile, no_last)
    assert (path.read_bytes() if path.exists() else None) == before, (
        "a refused reconcile must append nothing (FR-012)"
    )

    # A dispatched last_commit with no approval is MISSING_FIELD and appends nothing.
    no_approval = _seeded_through_sealed(store)
    _ok("commit", store.commit, no_approval, {**_record(), "status": "launching"},
        _last_commit("dispatched", "sealed", "launching"))
    raw = _events_path(store_root, no_approval).read_bytes()
    _refused("reconcile of dispatched without approval", ReasonCode.MISSING_FIELD,
             store.reconcile, no_approval)
    assert _events_path(store_root, no_approval).read_bytes() == raw, (
        "a refused reconcile must append nothing (FR-012)"
    )


def test_symlinked_root_ancestor_refused(tmp_path):
    """A symlink in any component of the store path is UNSAFE_STORE_PATH (FR-014, research R3)."""
    # nested component missing beneath the symlink
    target_a = tmp_path / "target_a"
    target_a.mkdir()
    link_a = tmp_path / "link_a"
    link_a.symlink_to(target_a, target_is_directory=True)
    _refused(
        "opening <symlink>/nested (nested missing) (FR-014)",
        ReasonCode.UNSAFE_STORE_PATH,
        Store,
        link_a / "nested",
    )
    assert os.listdir(target_a) == [], (
        f"nothing may be created in the symlink target, found {os.listdir(target_a)!r} (FR-014)"
    )

    # nested component already existing beneath the symlink
    target_b = tmp_path / "target_b"
    (target_b / "nested").mkdir(parents=True)
    link_b = tmp_path / "link_b"
    link_b.symlink_to(target_b, target_is_directory=True)
    _refused(
        "opening <symlink>/nested (nested existing) (FR-014)",
        ReasonCode.UNSAFE_STORE_PATH,
        Store,
        link_b / "nested",
    )
    assert os.listdir(target_b / "nested") == [], (
        "nothing may be created in the existing directory behind the symlink, found "
        f"{os.listdir(target_b / 'nested')!r} (FR-014)"
    )

    # trailing slash on the symlink itself
    target_c = tmp_path / "target_c"
    target_c.mkdir()
    link_c = tmp_path / "link_c"
    link_c.symlink_to(target_c, target_is_directory=True)
    _refused(
        "opening <symlink>/ with a trailing slash (FR-014)",
        ReasonCode.UNSAFE_STORE_PATH,
        Store,
        str(link_c) + "/",
    )
    assert os.listdir(target_c) == [], (
        f"nothing may be created in the symlink target, found {os.listdir(target_c)!r} (FR-014)"
    )


def test_first_append_fsyncs_order_directory(store_root, fixed_ids, monkeypatch):
    """Creating events.jsonl must be made durable by fsyncing the order directory (FR-012, FR-014)."""
    store = _new(store_root, ids=fixed_ids)
    order_id = _ok("create_order", store.create_order, _record())
    order_dir = os.path.join(store_root, order_id)
    dir_ino = os.stat(order_dir).st_ino
    events_path = os.path.join(order_dir, "events.jsonl")
    assert not os.path.exists(events_path), "precondition: no events file before the first append"

    dir_syncs_after_create = []
    real_fsync = os.fsync

    def spy_fsync(fd):
        st = os.fstat(fd)
        if stat.S_ISDIR(st.st_mode) and st.st_ino == dir_ino:
            dir_syncs_after_create.append(os.path.exists(events_path))
        return real_fsync(fd)

    monkeypatch.setattr(os, "fsync", spy_fsync)
    _ok("first append_event", store.append_event, order_id, _event("created", 1))
    monkeypatch.undo()

    assert True in dir_syncs_after_create, (
        "the first append must fsync the order directory after creating events.jsonl so the new "
        f"file's directory entry is durable; directory fsyncs seen (file existed?): "
        f"{dir_syncs_after_create!r} (FR-012, FR-014)"
    )


def test_created_root_components_fsync_parent(tmp_path, fixed_ids, monkeypatch):
    """Each newly created store-root component must be made durable by fsyncing its parent (FR-014)."""
    root = tmp_path / "a" / "b" / "store"
    assert not (tmp_path / "a").exists(), "precondition: no root components exist yet"
    tmp_ino = os.stat(tmp_path).st_ino

    synced_dir_inos = set()
    real_fsync = os.fsync

    def spy_fsync(fd):
        st = os.fstat(fd)
        if stat.S_ISDIR(st.st_mode):
            synced_dir_inos.add(st.st_ino)
        return real_fsync(fd)

    monkeypatch.setattr(os, "fsync", spy_fsync)
    _new(str(root), ids=fixed_ids)
    monkeypatch.undo()

    a_ino = os.stat(tmp_path / "a").st_ino
    b_ino = os.stat(tmp_path / "a" / "b").st_ino
    missing = [
        name
        for name, ino in (("tmp_path (parent of a)", tmp_ino), ("a (parent of b)", a_ino),
                          ("b (parent of store)", b_ino))
        if ino not in synced_dir_inos
    ]
    assert not missing, (
        "creating a store-root component must fsync its parent directory so the new directory "
        f"entry survives a crash; parents never fsynced: {missing!r} (FR-014)"
    )


# -- the seam operations the new store shares (PR 1; FR-002, FR-005, FR-007, FR-009, FR-014) -------

ORDER_ID = "ord_00000000000000aa"


def _seam_event(type_="created", from_status=None, to_status="draft", **extra):
    return {
        "type": type_,
        "actor": "operator",
        "reason": None,
        "from_status": from_status,
        "to_status": to_status,
        "at": "2026-01-01T12:00:00+00:00",
        **extra,
    }


def _seam_order(store, **fields):
    record = {"order_id": ORDER_ID, "status": "draft", "repo": "repo-a", **fields}
    _ok("create_order", store.create_order, record, _seam_event())
    return ORDER_ID


def test_commit_writes_record_and_its_event(store_root):
    store = _new(store_root)
    order_id = _seam_order(store)
    record = {**store.read_order(order_id), "status": "sealed"}
    event = _seam_event("sealed", "draft", "sealed")

    written = _ok("commit", store.commit, order_id, record, event, 1)

    assert written["version"] == 2 and written["status"] == "sealed"
    assert store.read_order(order_id) == written
    assert written["last_commit"] == {
        "type": "sealed", "actor": "operator", "reason": None,
        "from_status": "draft", "to_status": "sealed",
    }
    events = store.read_events(order_id)
    assert [(e["seq"], e["version"], e["type"]) for e in events] == [(1, 1, "created"), (2, 2, "sealed")]
    assert "recovered" not in events[1]
    _ok("reconcile", store.reconcile, order_id)
    assert len(store.read_events(order_id)) == 2, "nothing was left for reconcile to recover"


def test_stale_expected_version_raises_store_conflict(store_root):
    from software_factory.errors import StoreConflict

    store = _new(store_root)
    order_id = _seam_order(store)
    before_order = store.read_order(order_id)
    before_events = store.read_events(order_id)

    with pytest.raises(StoreConflict) as raised:
        store.commit(order_id, {**before_order, "status": "sealed"}, _seam_event("sealed"), 0)

    assert not isinstance(raised.value, FactoryError), "a conflict is internal, not a reason code"
    assert store.read_order(order_id) == before_order
    assert store.read_events(order_id) == before_events


def test_append_event_checks_expected_version(store_root):
    from software_factory.errors import StoreConflict

    store = _new(store_root)
    order_id = _seam_order(store)
    audit = _seam_event("dispatch_refused", "draft", "draft", reason="NOT_SEALED")

    with pytest.raises(StoreConflict):
        store.append_event(order_id, {**audit, "version": 1}, 2)
    assert len(store.read_events(order_id)) == 1, "a stale append writes nothing"

    stored = _ok("append", store.append_event, order_id, {**audit, "version": 1}, 1)
    assert stored["seq"] == 2 and stored["order_id"] == order_id
    assert store.read_order(order_id)["version"] == 1, "an event-only append bumps no version"


def test_clear_marker_writes_no_event_and_keeps_version(store_root):
    from software_factory.errors import StoreConflict

    store = _new(store_root)
    order_id = _seam_order(store, launch_attempt={"pid": 1})
    before = store.read_order(order_id)
    assert before["launch_attempt"] == {"pid": 1}

    with pytest.raises(StoreConflict):
        store.clear_marker(order_id, 7)
    assert store.read_order(order_id) == before, "a stale clear changes nothing"

    _ok("clear_marker", store.clear_marker, order_id, 1)
    after = store.read_order(order_id)
    assert after == {**before, "launch_attempt": None}, "only the marker changed, version included"
    assert len(store.read_events(order_id)) == 1, "clearing the marker writes no event"


def test_create_order_writes_version_one_and_created_event(store_root):
    from software_factory.errors import IdCollision

    store = _new(store_root)
    order_id = _seam_order(store, version=0)

    assert order_id == ORDER_ID
    order = store.read_order(order_id)
    assert order["version"] == 1 and order["last_commit"]["type"] == "created"
    events = store.read_events(order_id)
    assert [(e["seq"], e["version"], e["type"], e["order_id"]) for e in events] == [
        (1, 1, "created", ORDER_ID)
    ]
    assert "recovered" not in events[0]

    with pytest.raises(IdCollision):
        store.create_order({"order_id": ORDER_ID, "status": "draft", "repo": "other"}, _seam_event())
    assert store.read_order(order_id) == order, "a duplicate id leaves the first order unchanged"
    assert store.read_events(order_id) == events
    assert sorted(p.name for p in store_root.iterdir()) == [ORDER_ID], "no temp directory left"


def test_read_request_refuses_invalid_or_non_object_body(store_root):
    store = _new(store_root)
    order_id = _seam_order(store)
    _ok("write_request", store.write_request, order_id, {"intent": "x"})
    assert store.read_request(order_id) == {"intent": "x"}
    path = store_root / order_id / "request.json"
    assert _mode(path) == 0o600

    for body in (b"{not json", b"[1, 2]", b'"text"', b"null", b""):
        path.write_bytes(body)
        _refused(f"read_request of {body!r}", ReasonCode.HASH_MISMATCH, store.read_request, order_id)
    path.unlink()
    _refused("read_request of a missing file", ReasonCode.HASH_MISMATCH, store.read_request, order_id)
    _refused("read_request of an unknown order", ReasonCode.ORDER_NOT_FOUND,
             store.read_request, "ord_00000000000000ff")


def test_commit_accepts_request(store_root, monkeypatch):
    store = _new(store_root)
    order_id = _seam_order(store)
    order_replaced_after_request = []
    real_replace = os.replace

    def spy(src, dst, **kwargs):
        order_replaced_after_request.append(os.fspath(dst))
        return real_replace(src, dst, **kwargs)

    monkeypatch.setattr(os, "replace", spy)
    written = _ok(
        "commit with request", store.commit, order_id,
        {**store.read_order(order_id), "status": "sealed"}, _seam_event("sealed", "draft", "sealed"),
        1, request={"intent": "sealed request"},
    )
    monkeypatch.undo()

    assert store.read_request(order_id) == {"intent": "sealed request"}
    assert written["version"] == 2
    assert order_replaced_after_request == ["request.json", "order.json"], (
        "the request is written before the order, as seal does"
    )
