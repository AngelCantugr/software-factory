# Contract: Test support API

Used only by tests; nothing here is reachable from a model session (001 FR-018 is unchanged). Names
are the contract; bodies belong to the tasks stage.

## `tests/support/journey.py`

```text
Journey(tmp_path, *, real=False, runner_options=None)
  .root, .log                  # store dir; runner log in a sibling temp dir
  .core(clock=None) -> OrderCore   # closes the previous core, opens a fresh one on .root
  .seal(order_fields) -> (order_id, request_hash)   # create + seal as operator
  .dispatch(order_id, request_hash) -> status | FactoryError
  .events_total() -> int
  .launches(order_id) -> int   # read from .log; fails if .log is missing
  .close()                     # core._store.close(); the only way a reopen closes the old store
  .store_connection()          # core._store._conn(), for the FR-006a settings check
  .assert_no_marker(marker)    # marker absent from every events column (incl. extra), the audit
                               # output and the raw database text (FR-012)
```

`real=True` passes no `clock` and no `ids` to `OrderCore` (spec FR-011). `__init__` creates an
empty runner log, so a journey that never calls the runner still audits clean. Assertion messages
name the spec requirement they check (FR-013).

## `tests/support/audit.py`

```text
audit_book(root, log) -> list[Violation]       # Violation = (order_id | None, check)
assert_clean(root, log)                        # raises with every violation, never runner text
CHECKS = (status_last_event, replay, launches, dispatched_count, approval_match,
          response_event, count_by_status, unapproved_dispatches, repeated_dispatches,
          export_equal, runner_log)
```

Reads the store questions through `SqliteStore` and the rest through a plain connection (research
R5). A missing `log` returns `[(None, "runner_log")]` and no other check runs.

## `tests/support/procs_kill.py` and `tests/support/procs_swarm.py`

All targets are top-level and call `defects.apply_from_env()` first. Each is added in the layer
whose tests use it: `run_to_kill` in PR 2; `swarm_dispatch`, `swarm_mixed`, `hold_lock` and
`observe` in PR 3.

```text
run_to_kill(root, log, operation, point, nth, args)   # victim: dies at the kill point
swarm_dispatch(root, log, targets, results_path)      # 4 workers x 20 orders
swarm_mixed(root, log, script, results_path)          # 10 rounds, per-process operation script
hold_lock(root, seconds, ready_path)                  # BEGIN IMMEDIATE, sleep, ROLLBACK
observe(root, stop_path, results_path)                # read-only snapshots until stopped
```

## `tests/support/defects.py`

```text
DEFECTS = {letter: PlantedDefect}   # a, b, d, f, g in PR 1; c in PR 3; e in PR 4
apply_from_env()   # no-op unless SF_DEFECT is set; idempotent; raises on an unknown letter
```

## `tests/fakes/runner.py` (PR 4)

Adds `FakeRunner.launch_returns(handle)` and `FakeRunner.hook` (a callable run inside `launch`,
synchronously); without them `launch` returns `{"order_id": order_id}` as
today. No existing call changes.
