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
```

`real=True` passes no `clock` and no `ids` to `OrderCore` (spec FR-011).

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

## `tests/support/procs.py`

All targets are top-level and call `defects.apply_from_env()` first.

```text
run_to_kill(root, log, operation, point, nth, args)   # victim: dies at the kill point
swarm_dispatch(root, log, targets, results_path)      # 4 workers x 20 orders
swarm_mixed(root, log, script, results_path)          # 10 rounds, per-process operation script
hold_lock(root, seconds, ready_path)                  # BEGIN IMMEDIATE, sleep, ROLLBACK
observe(root, stop_path, results_path)                # read-only snapshots until stopped
```

## `tests/support/defects.py`

```text
DEFECTS = {a..g: PlantedDefect}
apply_from_env()   # no-op unless SF_DEFECT is set
```

## `tests/fakes/runner.py` (PR 4)

Adds `FakeRunner.launch_returns(handle)`; without it `launch` returns `{"order_id": order_id}` as
today. No existing call changes.
