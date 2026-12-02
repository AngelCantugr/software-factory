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
  functions in `tests/support/procs.py`. A kill is `os._exit(77)` from the store's `fault` hook
  (called with `commit:before` and `commit:after`, counted per point) or from
  `FakeRunner.exit_after_launch`. The survivor is a second spawned process, or the parent after the
  victim has exited, always a fresh `OrderCore` on the same directory.
- **Rationale**: a monkeypatch in the parent does not reach a spawned child (see
  `tests/integration/_crash_helpers.py`); `os._exit` skips every cleanup, as a power cut does.
- **Alternatives**: `fork` (rejected: inherits connections, which 002 R2 forbids), `SIGKILL` from
  the parent (rejected: cannot hit an exact point).

## R3. Planted defects reach children through an environment variable

- **Decision**: `SF_DEFECT=<letter>` is read by `defects.apply_from_env()`, called at the top of
  every spawn target and once in `tests/conftest.py`. Each defect is a monkeypatch of a production
  class or method done at runtime; with the variable unset nothing is patched. A test asserts the
  variable is unset in the normal run.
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
  log itself and fails first if the file is missing (`FakeRunner._count` returns 0 for a missing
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

- **Decision**: a spawned process opens `sqlite3.connect("file:...?mode=ro", uri=True)`, runs
  `BEGIN`, reads every order and its events, checks each order's status against its last event's
  to-status, then `ROLLBACK`, in a loop until told to stop. It starts after the store has opened,
  so `-shm` exists.
- **Rationale**: no public core operation reads orders and events in one transaction; a plain
  read-only connection is the only way to a consistent snapshot (WAL readers do not block writers).
- **Alternatives**: `list_orders` then `get_events` (rejected: two snapshots give false mismatches).

## R7. The sensitivity run

- **Decision**: for each defect letter, one `subprocess` runs `python -m pytest tests/journeys -x -q
  -p no:cacheprovider` with `SF_DEFECT` set, excluding the sensitivity and tree tests themselves
  (`SF_NESTED=1` deselects them in `conftest.py`). The test passes when the exit code is non-zero
  and records the first failing test id from the output; a zero exit code is a failure
  (`defect <x> not caught`).
- **Rationale**: FR-010 needs a pass that means "a journey failed"; a subprocess keeps the red run
  out of the outer report, with no xfail or skip.
- **Alternatives**: in-process `pytest.main` (rejected: leaks patched modules between variants).

## R8. Tamper details

- **Decision**: tamper 1 drops `requests_sealed_no_update` on its own store, edits one request
  field, and expects `HASH_MISMATCH` from dispatch. Tamper 2 inserts an event with the next free
  `seq` and the order's current `version` for a sealed order (no trigger blocks a new `seq`), no
  approval row, and expects three violations: `approval_match`, `unapproved_dispatches` and
  `replay`. The event's `version` and the `orders_version_steps` trigger are checked in PR 4; any
  constraint found there is recorded here as an amendment.
- **Rationale**: `tests/support/raw_db.py` already provides `raw`, `drop_trigger` and
  `edit_sealed_request`; reuse them.
- **Alternatives**: none; these are the only outsider routes the schema leaves open.

## R9. Time budget

- **Decision**: budget 120 s; estimate book 5 s, crash and recover 15 s (7 rows plus lookup
  outcomes, spawn cost about 0.4 s each), swarms 12 s, lock 5 s, tamper and late handle 3 s, tree
  check 30 s (child run of the journeys), sensitivity 7 variants at 3 s each with `-x`. About 70 s
  total. Three timings are recorded in `timings.md` by `task journeys:time`, before PR 5 merges.
- **Rationale**: SC-004; the existing 514 tests take 14 s, so journeys are the larger share.
- **Alternatives**: `pytest-xdist` (rejected: a new dependency, and the swarms already use
  processes).

## R10. The late-handle journey is forged on purpose

- **Decision**: the blocked launch's hook commits `launching` to `running` through the store with
  handle H1 (as `tests/integration/test_dispatch_launch.py::test_late_handle_recorded_without_transition`
  does), because a real resolve is refused while the launch is live (`_launch_in_flight` is checked
  before lookup). The runner is configured so the released launch returns H2; `_store_handle` then
  writes `late_handle`. `FakeRunner` gains one option, the value `launch` returns, in PR 4.
- **Rationale**: spec FR-008b; this is the only public route to `late_handle`.
- **Alternatives**: a real resolve race (rejected: cannot happen by design).

## R11. Real clock and ids

- **Decision**: one journey (the book journey) is parametrized with a fixed clock and fixed ids and
  with the real ones (no `clock` or `ids` arguments to `OrderCore`). Timestamp comparisons in the
  audit use event order and `seq`, never wall time.
- **Rationale**: FR-011; edge case "same-second writes" is ordered by `seq`.

## R12. Coverage map and tree check

- **Decision**: the coverage map is a dict in `tests/contract/test_journey_coverage.py` from each
  FR-014 item to `file::function`; the test checks each target exists using `ast`, in the style of
  `tests/contract/test_sc_coverage.py`. The tree check runs `git status --porcelain`, then a child
  `pytest tests/journeys` with `SF_NESTED=1`, then `git status --porcelain` again, and compares.
- **Rationale**: FR-011, FR-014; a test cannot observe its own session's end, so a child run is the
  honest mechanism.
- **Alternatives**: a session-finish hook (rejected: a failure there cannot name a journey).
