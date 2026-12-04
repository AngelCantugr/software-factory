# Research: Order Workflow Integration Tests

Decisions that resolve the plan's open points. Each cites the spec requirement it serves and the
code it was checked against. Nothing here changes production code.

## R1. Where the tests live and what they may touch

- **Decision**: new directory `tests/journeys/`; helpers in `tests/support/`; edits limited to
  `tests/`, `Taskfile.yml` and this spec directory. Production code in `src/` is read-only.
- **Rationale**: FR-013 forbids production changes; a separate directory lets the sensitivity and
  tree checks run exactly the journeys with one path argument.
- **Alternatives**: put journeys in `tests/integration/` (rejected: mixes single-behaviour and
  journey tests, and the child runs would need a marker to select them).

## R2. Child processes and kills

- **Decision**: the `spawn` start method, as the existing 001/002 tests use, with top-level target
  functions in `tests/support/procs_kill.py` (PR 2) and `tests/support/procs_swarm.py` (PR 3). A kill is `os._exit(77)` from the store's `fault` hook
  (called with `commit:before` and `commit:after`, counted per point) or from
  `FakeRunner.exit_after_launch`. The parent MUST `join()` the victim and assert exit code 77 before
  any survivor starts: an unreaped zombie still answers `os.kill(pid, 0)` and keeps its `/proc`
  start time, so `_marker_process_alive` would call the launch live whatever the clock says. The
  survivor is then a fresh `OrderCore` on the same directory. `OrderCore` has no `close()`; the
  harness closes through `core._store.close()` and reads store settings through
  `core._store._conn()`, the only two private attributes the tests use, both in `journey.py`.
  FR-008a's kill-while-locked has no store fault point (the writer waits inside the busy
  handler), so the writer writes a ready file just before its write call and the parent calls
  `Process.kill()` after it appears, then joins.
- **Rationale**: a monkeypatch in the parent does not reach a spawned child (see
  `tests/integration/_crash_helpers.py`); `os._exit` skips every cleanup, as a power cut does.
- **Alternatives**: `fork` (rejected: inherits connections, which 002 R2 forbids), `SIGKILL` from
  the parent (rejected: cannot hit an exact point).

## R3. Planted defects reach children through an environment variable

- **Decision**: `SF_DEFECT=<letter>` is read by `defects.apply_from_env()`, called at the top of
  every spawn target and once in `tests/conftest.py`. It is idempotent (a module-level guard) and
  raises on an unknown letter. `FixedClock` and `FixedIds` stay in `tests/conftest.py`; children get
  plain values, not those objects, so they never import `conftest`. Each defect is a monkeypatch of
  one named symbol, done at runtime; with the variable unset nothing is patched.
  `tests/unit/test_defect_hook.py` asserts the variable is unset unless `SF_NESTED` is set, and
  each defect has a unit check, landed with it, that the patched build really misbehaves.
- **The seven defects and their symbols** (the store's own guards block the obvious patches, so the
  patch sits above or beside them):
  - (a) `SqliteStore.commit` writes the order and drops the event row.
  - (b) `OrderCore._check_dispatchable` skips the `APPROVAL_REQUIRED` check.
  - (c) `OrderCore.dispatch` on an `ALREADY_DISPATCHED` refusal still calls `runner.launch` (the
    store's `approvals_one_per_order`, `attempts_one_per_order` triggers and `_write_side_tables`
    stop a second commit, so the second launch has to happen outside them).
  - (d) `OrderCore.list_orders` ignores `status`.
  - (e) `SqliteStore._event_extra` drops the earlier handle from a `late_handle` event, so a
    replaced response loses H1. This is the plan's reading of spec FR-010 (e): a bare response
    replacement is already refused by the store (`STORE_IMMUTABLE`), so the detectable defect is
    losing the earlier handle.
  - (f) `SqliteStore._ensure_ready` appends an event when it opens a store.
  - (g) `SqliteStore._connect` sets `synchronous = NORMAL`.
- **Rationale**: spawned children re-import modules, so only something they read themselves
  reaches them (FR-010 says defects apply in children too).
- **Alternatives**: subclasses passed as arguments (rejected: cannot cross the spawn boundary and
  leaves the real classes untouched, so a defect could not affect `OrderCore`'s own calls).

## R4. The launch grace and the survivor's clock

- **Decision**: the survivor `OrderCore` takes a `clock` that returns the victim's marker
  `started_at` plus 61 seconds (the default `launch_grace` is 60), set by the harness. A separate
  row uses a clock 5 seconds past the marker and asserts `resolution_inconclusive` with 0 lookups.
- **Rationale**: `_launch_in_flight` counts a marker younger than the grace as live even when its
  pid is dead (core.py `_launch_in_flight`); without this the table of FR-003 would not hold.
- **Alternatives**: pass `launch_grace=0` (rejected: loses the within-grace behaviour the operator
  meets after a crash).

## R5. What the audit reads, and from where

- **Decision**: `audit_book(store_root, runner_log)` opens the store through `SqliteStore` for the
  questions (`count_by_status`, `unapproved_dispatches`, `repeated_dispatches`, `export_events`,
  `list_order_ids`) and a plain `sqlite3` connection for what the store does not expose: the
  `responses`, `approvals` and `attempts` tables and the events' `extra` column. It reads the runner
  log itself and fails first if the file is missing; `Journey.__init__` creates an empty log, so a
  journey that never calls the runner (tamper 1, `UNSAFE_STORE_PATH`, `STORE_BUSY`, seal and cancel
  kills) audits clean, while the audit self-test still covers a missing log (`FakeRunner._count` returns 0 for a missing
  file). Check names: `status_last_event`, `replay`, `launches`, `dispatched_count`,
  `approval_match`, `response_event`, `count_by_status`, `unapproved_dispatches`,
  `repeated_dispatches`, `export_equal`, `runner_log`.
- **Rationale**: the existing `check_invariants` already reads through a raw connection "so the
  store cannot hide a defect" (002 R10); the audit extends that idea across the whole book.
- **Replay rule**: `created` starts the history; the event-only types `draft_updated`,
  `dispatch_refused`, `launch_outcome_unknown`, `resolution_inconclusive` and `late_handle` keep the
  status; every other event must be a row of `lifecycle.TRANSITIONS`.
- **Alternatives**: reuse `check_invariants` (rejected: it does not check launches, approvals vs
  hashes, counts vs listings or export equality).

## R6. The observer

- **Decision**: a spawned process opens `sqlite3.connect("file:...?mode=ro", uri=True)`, asserts
  `PRAGMA journal_mode` is `wal`, runs `BEGIN`, reads every order and its events, checks each
  order's status against its last event's to-status, then `ROLLBACK`, in a loop until a stop file
  appears, and writes its snapshot count. The parent keeps one `SqliteStore` connection open for
  the observer's whole lifetime: `close()` checkpoints with TRUNCATE and SQLite deletes `-wal` and
  `-shm` when the last read-write connection closes, and a read-only connection with no `-wal`
  reads in rollback mode, which gives no snapshot protection. The test requires at least 1
  snapshot, so an observer that never read cannot pass.
- **Rationale**: no public core operation reads orders and events in one transaction.
- **Alternatives**: `list_orders` then `get_events` (rejected: two snapshots give false mismatches).

## R7. The sensitivity run

- **Decision**: for each defect letter, one `subprocess` runs `python -m pytest <caught_by node id>
  tests/journeys -x -q -p no:cacheprovider --basetemp <outer tmp>/<letter>` with `SF_DEFECT` and
  `SF_NESTED=1` set (the sensitivity and tree tests deselect themselves under `SF_NESTED`). The
  variant is caught only when the exit code is exactly 1 and the first failing node id is the
  variant's `caught_by` or a test under `tests/journeys`; exit codes 2 to 5 (interrupted, internal
  error, usage, nothing collected), a timeout and an import error are failures of the sensitivity
  test itself, not catches. Journey assertion messages carry the check or requirement name, and the
  test confirms the named check fired. Variants run three at a time with `subprocess.Popen` (the
  swarm uses 4 processes, so more would distort timing).
- **Rationale**: FR-010 needs "at least one journey fails"; a subprocess keeps the red run out of
  the outer report with no xfail or skip.
- **Alternatives**: in-process `pytest.main` (rejected: leaks patched modules between variants).

## R8. Tamper details

- **Decision**: tamper 1 drops `requests_sealed_no_update` on its own store, edits one request
  field, and expects `HASH_MISMATCH` from dispatch. Tamper 2 inserts an event with the next free
  `seq` for a sealed order, no approval row, and expects three violations: `approval_match`,
  `unapproved_dispatches` and `replay`. Closed by reading the schema: `orders_version_steps` is
  `BEFORE UPDATE ON orders`, and the only insert guard on `events` is `events_no_replace` on
  `(order_id, seq)` (sqlite_store.py lines 111 to 116 and 169 to 173), so a new-seq insert passes.
  `tests/support/raw_db.py` already has `raw`, `drop_trigger`, `edit_sealed_request` and
  `plant_event`; reuse them.

## R9. Time budget

- **Decision**: the budget is for `uv run pytest -q`, so it includes the existing 514 tests
  (about 14 s). Estimates: book 5 s, crash and recover 15 s, dispatch swarm 8 s, mixed swarm 6 s,
  busy and lock 7 s (a 3 s hold, 1 s wait, kill-while-locked), file inspection, tamper and late
  handle 5 s: journeys about 46 s in the outer run. The tree check runs the same journeys in a
  child (about 46 s) and the sensitivity variants run each only the file that catches them (about 4
  to 12 s each, three at a time); the tree check and the variants run concurrently, so they add
  about 50 s together. Total about 14 + 46 + 50 = 110 s: inside 120 s, with little margin.
- **Measurement**: the first timing is taken when PR 3 lands, not only at PR 5; `task
  journeys:time` runs the full suite three times and appends each run's exit status, duration and
  tree result to `timings.md` (SC-004 and SC-005).
- **Fallback**: never smaller swarms (FR-004 and FR-005 fix the sizes). If the measured total is
  over 120 s, the plan goes back to the spec as an amendment to SC-004, for Angel to decide.
- **Alternatives**: `pytest-xdist` (rejected: a new dependency, and the swarms already use
  processes).

## R10. The late-handle journey is forged on purpose

- **Decision**: a synchronous launch hook, the pattern of `HookRunner` in
  `tests/integration/test_dispatch_launch.py`, commits `launching` to `running` through the store
  with handle H1 while the launch is "in flight" (a real resolve is refused while the launch is
  live: `_launch_in_flight` is checked before lookup), then the launch returns H2 and
  `_store_handle` writes `late_handle`. No thread and no `block_launch`, so a failed assertion
  cannot hang the run. `FakeRunner` gains `launch_returns(handle)` and a `hook` callable in PR 4,
  with unit cases in `tests/unit/test_fake_runner.py` and the default return unchanged
  (`{"order_id": id}`). The clock advances between the two commits so `launched_at` differs.
- **Rationale**: spec FR-008b; the only public route to `late_handle`.

## R11. Real clock and ids

- **Decision**: one journey (the book journey) is parametrized with a fixed clock and fixed ids and
  with the real ones (no `clock` or `ids` arguments to `OrderCore`). Timestamp comparisons in the
  audit use event order and `seq`, never wall time.
- **Rationale**: FR-011; edge case "same-second writes" is ordered by `seq`.

## R12. Coverage map and tree check

- **Decision**: the coverage map is an append-only dict, one entry per line, in `tests/contract/test_journey_coverage.py`, with its checker in `tests/support/coverage_map.py` from each
  FR-014 item to a pytest node id, checked against real `pytest --collect-only -q` output as
  `tests/contract/test_sc_coverage.py` does (so renames and parametrize ids are caught), plus a
  check that no two test files under `tests/` share a basename. The harness lands in PR 1 and each
  layer adds its entries. The tree check compares a filesystem snapshot of the repository
  (excluding `__pycache__`, `.venv` and `.pytest_cache`) before and after a child run of the
  journeys with `SF_NESTED=1`, `-p no:cacheprovider` and `--basetemp` under the outer `tmp_path`;
  `git` is not required, so a checkout without `.git` still passes.
- **Rationale**: FR-011, FR-014; a test cannot observe its own session's end, so a child run is
  the honest mechanism.
