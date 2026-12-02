"""Store locking and atomic commit (FR-008, FR-012, FR-014, SC-005).

API pinned by these tests (the GREEN tasks implement against it):
  Store.lock(order_id)                         context manager: per-order exclusive flock on
                                               order.lock, a fresh descriptor per acquisition
  Store.commit(order_id, record, last_commit)  replaces order.json atomically with ``record`` whose
                                               ``version`` is the stored version + 1 and whose
                                               ``last_commit`` is the given dict, in one replace
Crash tests patch ``software_factory.store.os.replace``: commit MUST publish order.json by calling
``os.replace`` through that module attribute.
"""

import json
import multiprocessing
import os
import stat
import threading

from tests.integration._crash_helpers import CRASH_EXIT_CODE, commit_then_crash


def _store(root, **kw):
    from software_factory.store import Store

    return Store(root, **kw)


def _crash_child(store_root, order_id, record, last_commit, point):
    ctx = multiprocessing.get_context("spawn")
    proc = ctx.Process(
        target=commit_then_crash, args=(str(store_root), order_id, record, last_commit, point)
    )
    proc.start()
    proc.join(60)
    if proc.is_alive():
        proc.kill()
        proc.join()
        raise AssertionError("crash child did not finish within 60s")
    return proc.exitcode


def _order_bytes(store_root, order_id):
    with open(os.path.join(store_root, order_id, "order.json"), "rb") as fh:
        return fh.read()


LAST_COMMIT = {
    "type": "sealed",
    "actor": "operator",
    "reason": "OK",
    "from_status": "draft",
    "to_status": "sealed",
}


def test_concurrent_appends_distinct_seq(store_root, fixed_ids):
    """FR-008/FR-012/FR-014: 100 concurrent appends get seq 1..100, each exactly once."""
    store = _store(store_root, ids=fixed_ids)
    order_id = store.create_order({"repo": "repo-a", "status": "draft", "version": 1})
    n = 100
    barrier = threading.Barrier(n)
    errors = []

    def worker(i):
        try:
            barrier.wait()
            store.append_event(order_id, {"type": "refused", "n": i})
        except Exception as exc:  # noqa: BLE001 - surfaced by the assertion below
            errors.append(repr(exc))

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(n)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert not errors, f"concurrent appends must all succeed, got errors: {errors[:3]}"
    events = store.read_events(order_id)
    seqs = [e["seq"] for e in events]
    assert len(events) == n, f"every append must be stored once: expected {n} events, got {len(events)}"
    assert sorted(seqs) == list(range(1, n + 1)), (
        f"seq numbers must be distinct and gap-free 1..{n}; "
        f"duplicates/gaps found, e.g. {sorted(seqs)[:12]}"
    )
    assert seqs == sorted(seqs), "events must be stored in increasing seq order"
    assert sorted(e["n"] for e in events) == list(range(n)), "no caller's event may be lost"


def test_crash_before_replace_keeps_old_state(store_root, fixed_ids):
    """FR-014/SC-005: dying inside commit before os.replace leaves order.json untouched."""
    store = _store(store_root, ids=fixed_ids)
    old = {"repo": "repo-a", "status": "draft", "version": 1}
    order_id = store.create_order(old)
    before = _order_bytes(store_root, order_id)

    exitcode = _crash_child(
        store_root, order_id, {**old, "status": "sealed"}, LAST_COMMIT, "before_replace"
    )

    assert exitcode == CRASH_EXIT_CODE, (
        f"child must reach os.replace inside Store.commit and exit {CRASH_EXIT_CODE}; "
        f"got exit code {exitcode}"
    )
    assert _order_bytes(store_root, order_id) == before, (
        "order.json must be byte-identical to its old content after a crash before os.replace"
    )
    assert _store(store_root).read_order(order_id) == old, "old state must still be readable"
    assert _store(store_root).list_order_ids() == [order_id], "order must remain enumerable"


def test_commit_writes_version_and_last_commit(store_root, fixed_ids):
    """FR-012/FR-014/SC-005: commit bumps version and stores last_commit in one replace."""
    store = _store(store_root, ids=fixed_ids)
    old = {"repo": "repo-a", "status": "draft", "version": 1}
    order_id = store.create_order(old)

    old_umask = os.umask(0)
    try:
        try:
            store.commit(order_id, {**old, "status": "sealed"}, LAST_COMMIT)
        except Exception as exc:  # noqa: BLE001 - reported through the assertion message
            raise AssertionError(f"Store.commit must succeed, but raised {exc!r}") from None
    finally:
        os.umask(old_umask)

    committed = store.read_order(order_id)
    assert committed.get("version") == 2, f"commit must write version 2, got {committed!r}"
    assert committed.get("last_commit") == LAST_COMMIT, (
        f"commit must store last_commit {LAST_COMMIT!r} in the same replace, got {committed!r}"
    )
    assert committed.get("status") == "sealed", "commit must store the given record's fields"
    assert committed.get("repo") == "repo-a", "commit must keep the record's other fields"
    mode = stat.S_IMODE(os.stat(os.path.join(store_root, order_id, "order.json")).st_mode)
    assert mode == 0o600, f"order.json must be owner-only (0600), got {oct(mode)}"
    leftovers = sorted(os.listdir(os.path.join(store_root, order_id)))
    assert not any(n.startswith(".tmp") or n.endswith(".tmp") for n in leftovers), (
        f"commit must not leave temp files behind, found {leftovers}"
    )

    # Crash right after os.replace: the new content is already durable and complete.
    next_last = {**LAST_COMMIT, "type": "approved", "from_status": "sealed", "to_status": "approved"}
    exitcode = _crash_child(
        store_root, order_id, {**committed, "status": "approved"}, next_last, "after_replace"
    )
    assert exitcode == CRASH_EXIT_CODE, (
        f"child must reach os.replace inside Store.commit and exit {CRASH_EXIT_CODE}; "
        f"got exit code {exitcode}"
    )
    after = json.loads(_order_bytes(store_root, order_id))
    assert after.get("version") == 3, f"crash after replace must keep version 3, got {after!r}"
    assert after.get("last_commit") == next_last, (
        f"crash after replace must keep the new last_commit {next_last!r}, got {after!r}"
    )
    assert after.get("status") == "approved", "crash after replace must keep the new status"


def test_nested_lock_and_commit_contract(store_root, fixed_ids):
    """FR-014: lock() is re-entrant per thread, exclusive across threads; commit's contract."""
    from software_factory.errors import FactoryError, ReasonCode

    store = _store(store_root, ids=fixed_ids)
    old = {"repo": "repo-a", "status": "draft", "version": 1}
    order_id = store.create_order(old)

    # (a) holding lock() while calling append_event and commit on the same order must not hang.
    outcome = {}

    def nested():
        try:
            with store.lock(order_id):
                store.append_event(order_id, {"type": "refused"})
                outcome["written"] = store.commit(order_id, {**old, "status": "sealed"}, LAST_COMMIT)
        except Exception as exc:  # noqa: BLE001 - surfaced by the assertion below
            outcome["error"] = repr(exc)

    worker = threading.Thread(target=nested, daemon=True)
    worker.start()
    worker.join(10)
    assert not worker.is_alive(), "append_event/commit under a held lock() must re-enter, not hang"
    assert "error" not in outcome, f"nested lock/append/commit raised {outcome.get('error')}"

    # (c) commit returns the written record with the bumped version and last_commit.
    written = outcome["written"]
    assert written["version"] == 2, f"commit must return version 2, got {written!r}"
    assert written["last_commit"] == LAST_COMMIT, f"commit must return last_commit, got {written!r}"
    assert written["status"] == "sealed", f"commit must return the given fields, got {written!r}"
    assert store.read_order(order_id) == written, "returned record must equal what was stored"

    # (b) a second thread's lock() on the same order waits until the holder releases.
    a_holding = threading.Event()
    a_release = threading.Event()
    b_acquired = threading.Event()

    def holder():
        with store.lock(order_id):
            a_holding.set()
            a_release.wait(10)

    def waiter():
        with store.lock(order_id):
            b_acquired.set()

    thread_a = threading.Thread(target=holder, daemon=True)
    thread_b = threading.Thread(target=waiter, daemon=True)
    thread_a.start()
    assert a_holding.wait(10), "thread A must acquire the lock"
    thread_b.start()
    assert not b_acquired.wait(0.3), "thread B must not acquire the lock while A holds it"
    a_release.set()
    assert b_acquired.wait(10), "thread B must acquire the lock once A releases it"
    thread_a.join(10)
    thread_b.join(10)
    assert not thread_a.is_alive() and not thread_b.is_alive(), "both lock threads must finish"

    # (d) commit on a well-formed but missing order id is ORDER_NOT_FOUND.
    missing = "ord_" + "0" * 16
    try:
        store.commit(missing, old, LAST_COMMIT)
    except FactoryError as exc:
        assert exc.code == ReasonCode.ORDER_NOT_FOUND, f"expected ORDER_NOT_FOUND, got {exc.code}"
    else:
        raise AssertionError("commit on a missing order must raise FactoryError")


def test_read_events_never_sees_spliced_torn_tail(store_root, fixed_ids, monkeypatch):
    """FR-012/FR-014: a reader racing append_event's torn-tail repair never sees spliced bytes.

    events.jsonl holds one complete event plus a torn partial second line. The reader's first
    read of the file returns those bytes; before its second read, append_event truncates the torn
    fragment and appends a new event. The reader must return either the pre-repair log (one
    event) or the full post-append log (two complete events), never a splice of the two.
    """
    import software_factory.store as store_module

    store = _store(store_root, ids=fixed_ids)
    order_id = store.create_order({"repo": "repo-a", "status": "draft", "version": 1})
    events_path = os.path.join(store_root, order_id, "events.jsonl")
    first = {"type": "sealed", "actor": "operator", "reason": "OK", "order_id": order_id, "seq": 1}
    with open(events_path, "wb") as fh:
        fh.write(json.dumps(first, sort_keys=True).encode() + b"\n")
        fh.write(b'{"actor": "operator", "ty')  # torn final line, no newline
    new_event = {"type": "refused", "actor": "operator", "reason": "STALE_VERSION"}
    expected_second = {**new_event, "order_id": order_id, "seq": 2}

    real_read = os.read
    state = {"reader_reads": 0, "append_error": None}
    appender = {}
    writer = _store(store_root)

    def append():
        try:
            writer.append_event(order_id, new_event)
        except Exception as exc:  # noqa: BLE001 - surfaced by the assertion below
            state["append_error"] = repr(exc)

    def racing_read(fd, n):
        try:
            target = os.readlink(f"/proc/self/fd/{fd}")
        except OSError:
            target = ""
        if (
            not target.endswith("/events.jsonl")
            or threading.current_thread() is appender.get("thread")
        ):
            return real_read(fd, n)
        state["reader_reads"] += 1
        if state["reader_reads"] == 2:
            thread = threading.Thread(target=append, daemon=True)
            appender["thread"] = thread
            thread.start()
            thread.join(0.5)  # finishes if unobstructed; a reader-held lock may block it instead
        return real_read(fd, n)

    monkeypatch.setattr(store_module.os, "read", racing_read)
    try:
        result = None
        error = None
        try:
            result = store.read_events(order_id)
        except Exception as exc:  # noqa: BLE001 - reported through the assertion below
            error = repr(exc)
    finally:
        monkeypatch.undo()
        thread = appender.get("thread")
        if thread is not None:
            thread.join(10)

    assert state["reader_reads"] >= 2, "reader must read events.jsonl at least twice to race"
    assert state["append_error"] is None, f"append_event must succeed, got {state['append_error']}"
    assert error is None, f"read_events must not raise during a torn-tail repair, raised {error}"
    assert result in ([first], [first, expected_second]), (
        "read_events must return exactly the pre-repair events [seq 1] or the full post-append "
        f"log [seq 1, seq 2] with every field; got a spliced/partial result: {result!r}"
    )

    with open(events_path, "rb") as fh:
        raw = fh.read()
    assert raw.endswith(b"\n"), "final events.jsonl must end with a complete line"
    on_disk = [json.loads(line) for line in raw.split(b"\n") if line]
    assert on_disk == [first, expected_second], (
        f"final log must hold exactly the two complete events, got {on_disk!r}"
    )
