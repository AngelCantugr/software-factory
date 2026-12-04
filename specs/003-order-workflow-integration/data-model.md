# Data Model: Order Workflow Integration Tests

No production data model changes. These are the test-side shapes, named in the spec's Key Entities.

## Journey

One scripted sequence on one store directory.

| Field | Meaning |
|---|---|
| `root` | the store directory under `tmp_path` |
| `log` | the runner log path, in a sibling temporary directory (never inside `root`) |
| `clock` / `ids` | fixed (`FixedClock`, `FixedIds`) or `None` for the real ones |
| `core()` | a fresh `OrderCore` on `root`; the previous one is closed first (reopen per step) |
| `events_total()` | total event count, read before and after each reopen (FR-009) |

## Violation

`(order_id, check)`; `order_id` is `None` only for book-wide checks. `check` is one of the names in
research R5. `audit_book` returns a list of them; a journey passes when it equals the expected
list (empty for most, the exact set for the tamper journeys).

## KillPoint

`(operation, point, nth)`: the store fault name (`commit:before` or `commit:after`) and which
occurrence kills; or the runner option `exit_after_launch`. Seven rows, from spec FR-003.

## PlantedDefect

`(letter, patch, caught_by)`; letters a to g as in spec FR-010. `patch` is applied by
`defects.apply_from_env()`; `caught_by` is the journey test the sensitivity run is expected to
name (informational; the pass condition is only "some journey fails").

## CoverageEntry

`(item, target)`; `target` is `tests/...py::test_name`. Items: book journey, each FR-003 row, late
handle, settings check, reopen check, two `UNSAFE_STORE_PATH` cases, dispatch swarm, mixed swarm,
observer, `STORE_BUSY`, kill-while-locked, grace row, tamper 1 and 2, file modes, defects a to g.
