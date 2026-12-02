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
