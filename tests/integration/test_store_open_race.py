"""Two processes opening a fresh root at once both succeed and initialise once (FR-007, FR-011)."""

import multiprocessing

from tests.integration._store_helpers import open_only
from tests.support.raw_db import raw


def test_two_process_first_open(store_root):
    ctx = multiprocessing.get_context("spawn")
    for _ in range(5):
        root = store_root / f"race-{_}"
        procs = [ctx.Process(target=open_only, args=(root, "never")) for _ in range(2)]
        for proc in procs:
            proc.start()
        for proc in procs:
            proc.join(60)
            assert proc.exitcode == 0, "both openers succeed"
        with raw(root) as conn:
            assert conn.execute("SELECT count(*) FROM sqlite_master WHERE name='orders'").fetchone()[0] == 1
            assert conn.execute("PRAGMA user_version").fetchone()[0] == 1
