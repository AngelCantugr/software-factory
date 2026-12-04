"""Store-busy and kill-while-locked journeys (spec FR-008a): a holder process keeps the write lock,
a writer with a short wait is refused ``STORE_BUSY`` and writes nothing, and a writer killed while
the lock is held leaves its change absent or complete. Each journey ends with the book audit.
"""

import multiprocessing
import time

from software_factory.core import OrderCore
from software_factory.errors import FactoryError
from software_factory.sqlite_store import DEFAULT_WAIT_SECONDS
from tests.fakes.runner import FakeRunner
from tests.journeys.test_file_inspection import FIELDS
from tests.support import defects, raw_db
from tests.support.audit import assert_clean
from tests.support.journey import Journey
from tests.support.procs_swarm import hold_lock, swarm_dispatch

SPAWN = multiprocessing.get_context("spawn")
HOLD_SECONDS = 3
WRITER_WAIT = 1
KILL_HOLD_SECONDS = 4
_READY_SECONDS = 30


def _wait_for(path):
    deadline = time.monotonic() + _READY_SECONDS
    while not path.exists() and time.monotonic() < deadline:
        time.sleep(0.005)
    assert path.exists(), f"FR-008a: {path.name} never appeared"


def _stop(proc):
    proc.join(60)
    if proc.is_alive():
        proc.kill()
        proc.join()


def locked_writer(root, log, order_id, holder_ready, ready_path, built_path):
    """Spawn-child target: build the core, signal ``built_path``, wait for the holder's lock, signal
    ready, then cancel ``order_id`` (blocked while the lock is held)."""
    defects.apply_from_env()
    core = OrderCore(
        root, {"stub": FakeRunner(log)}, store_options={"wait_seconds": 30}
    )
    built_path.touch()
    _wait_for(holder_ready)
    ready_path.touch()
    core.cancel_order("operator", order_id)
    core._store.close()


def _events(root):
    return len(raw_db.snapshot(root)["events"])


def test_store_busy_refuses_and_writes_nothing(tmp_path):
    j = Journey(tmp_path)
    j.seal(dict(FIELDS))
    j.close()
    # The writer core is built (and its store opened) before the holder signals.
    writer = OrderCore(
        j.root, {"stub": FakeRunner(j.log)}, store_options={"wait_seconds": WRITER_WAIT}
    )
    before = _events(j.root)

    ready = tmp_path / "ready"
    holder = SPAWN.Process(target=hold_lock, args=(j.root, HOLD_SECONDS, ready))
    holder.start()
    try:
        _wait_for(ready)
        started = time.monotonic()
        refusal = None
        try:
            writer.create_order("operator", dict(FIELDS))
        except FactoryError as error:
            refusal = error
        waited = time.monotonic() - started
        assert (
            getattr(refusal, "code", None) is not None
            and refusal.code.value == "STORE_BUSY"
        ), (
            f"FR-008a: the write under a held lock must be refused STORE_BUSY, got {refusal!r}"
        )
        assert waited < HOLD_SECONDS, (
            f"FR-008a: the writer must give up after its {WRITER_WAIT} s wait, not outlast the hold ({waited:.2f} s)"
        )
        assert _events(j.root) == before, (
            "FR-008a: the refused write leaves the event count unchanged"
        )
    finally:
        _stop(holder)
    assert holder.exitcode == 0, (
        f"FR-008a: the holder must exit 0, got {holder.exitcode}"
    )
    assert _events(j.root) == before, (
        "FR-008a: the event count is still unchanged once the lock is released"
    )
    writer._store.close()
    assert_clean(j.root, j.log)


def test_kill_while_locked(tmp_path):
    j = Journey(tmp_path)
    doomed, _ = j.seal(dict(FIELDS))
    survivor_target = j.seal(dict(FIELDS))
    j.close()

    ready = tmp_path / "ready"
    writer_ready = tmp_path / "writer-ready"
    writer_built = tmp_path / "writer-built"
    # The writer opens its store and signals before the holder takes the lock, then waits for the holder's signal.
    writer = SPAWN.Process(
        target=locked_writer,
        args=(j.root, j.log, doomed, ready, writer_ready, writer_built),
    )
    writer.start()
    _wait_for(writer_built)
    holder = SPAWN.Process(target=hold_lock, args=(j.root, KILL_HOLD_SECONDS, ready))
    holder.start()
    procs = [writer, holder]
    try:
        _wait_for(ready)
        # The survivor's store waits (the default) longer than the hold, so it finishes after release.
        survivor_results = tmp_path / "survivor.jsonl"
        survivor = SPAWN.Process(
            target=swarm_dispatch,
            args=(j.root, j.log, [survivor_target], survivor_results),
        )
        survivor.start()
        procs.append(survivor)
        _wait_for(writer_ready)
        time.sleep(0.1)  # the writer is now inside its blocked write
        assert holder.is_alive(), (
            "FR-008a: the holder must still hold the lock when the writer is killed"
        )
        writer.kill()
        writer.join()
        _stop(holder)
        _stop(survivor)
    finally:
        for proc in procs:
            if proc.is_alive():
                proc.kill()
                proc.join()
    assert writer.exitcode != 0, (
        f"FR-008a: the writer was killed, so it must not exit 0, got {writer.exitcode}"
    )
    assert holder.exitcode == 0, (
        f"FR-008a: the holder must exit 0, got {holder.exitcode}"
    )
    assert survivor.exitcode == 0, (
        f"FR-008a: the survivor must finish after the lock is released, got {survivor.exitcode}"
    )
    assert DEFAULT_WAIT_SECONDS > KILL_HOLD_SECONDS, (
        "FR-008a: survivors wait longer than the hold"
    )

    lines = (
        survivor_results.read_text().splitlines() if survivor_results.exists() else []
    )
    assert len(lines) == 1 and '"running"' in lines[0], (
        f"FR-008a: the survivor's dispatch must finish with running, got {lines}"
    )
    assert j.launches(survivor_target[0]) == 1, (
        "FR-008a: the survivor's order launched once"
    )

    core = j.core()
    types = [e["type"] for e in core.get_events("operator", doomed)]
    status = core.get_order("operator", doomed)["status"]
    assert (status, types) in (
        ("sealed", ["created", "sealed"]),
        ("cancelled", ["created", "sealed", "cancelled"]),
    ), (
        f"FR-008a: the killed writer's change must be absent or complete, got {status} {types}"
    )
    assert j.launches(doomed) == 0, (
        "FR-008a: the killed writer's order is never launched"
    )
    j.close()
    assert_clean(j.root, j.log)
