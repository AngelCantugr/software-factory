# Implementation Plan: Order Workflow Integration Tests

**Branch**: `003-order-workflow-integration` | **Date**: 2026-12-02 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `/specs/003-order-workflow-integration/spec.md`

## Summary

Add journey-level tests that drive the whole order workflow through `OrderCore` on a real SQLite
file, with real spawned processes, killed and restarted, and the fake runner as the only stand-in.
The work is tests and test support only (spec: no production change). It adds a small harness
(`Journey`), a book audit (`audit_book`), process helpers for kills, swarms and lock holders, a set
of seven planted defects applied by environment variable, and five test groups: book, crash and
recover, swarms and lock, file and tamper, and meta (sensitivity, tree, coverage map). Research
resolves how each spec point is observable with the code as it is (R1 to R12).

## Technical Context

**Language/Version**: Python 3.12 or newer (the environment has 3.13).

**Primary Dependencies**: standard library plus `pytest` only; no new dependency (constitution VIII).
`multiprocessing` with the `spawn` context, `sqlite3`, `subprocess`, `os`, `stat`.

**Storage**: the real `SqliteStore` file `factory.db` (WAL, `synchronous=FULL`) under `tmp_path`,
local ext4; the runner log in a sibling temporary directory.

**Testing**: pytest, run by `uv run pytest -q` and `task test`. The session hook in
`tests/conftest.py` already fails the run on any skip.

**Target Platform**: Linux, the 4-core cloud environment, and the same on a developer machine.

**Project Type**: single Python project; this feature touches `tests/` and `Taskfile.yml` only.

**Performance Goals**: whole integration suite, sensitivity run and the child-process tree check
included, under 120 seconds; estimate about 70 seconds (R9).

**Constraints**: no production code change (FR-013); no network, no extra process beyond spawned
children (FR-012); every store file under a temporary location; the working tree unchanged after a
run (FR-011); runner text never in audit output (FR-007, FR-012).

**Scale/Scope**: 6 orders in the book journey, 20 orders and 4 processes in the swarms, 7 crash
rows, 7 planted defects; about 12 new test files and 4 support modules.

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-checked after Phase 1 design: unchanged.*

| Principle | Status | How the plan meets it |
|---|---|---|
| I. Sealed order is what runs | Pass | Journeys assert hash refusals (`HASH_MISMATCH`) and that a launch only follows a matching approval (audit `approval_match`). |
| II. Human approves every dispatch | Pass | O4 dispatches without approval first and must get `APPROVAL_REQUIRED`; defect (b) removes that check and must turn the suite red. |
| III. Done decided by the core | Not touched | `delivered` evaluation is out of scope here. |
| IV. Ports and adapters | Pass | The fake runner is the only runner; no new port. |
| V. Runner output untrusted | Pass | A marker string in raised runner errors must never reach audit output or event fields (FR-012). |
| VI. Everything traces to an order id | Pass | Every audit violation names its order id and check. |
| VII. Test-first, fakes over prose gates | Pass, with a stated reading | The product here is tests. RED is shown by the planted-defect run (a journey that cannot go red is rejected) and by audit self-tests that plant each violation first. Gates are tests and one checked-in timings file; the coverage map is a test. No skip, xfail or red baseline. |
| VIII. Stay small | Pass | No new dependency (no xdist), no new package, no production code, one subprocess mechanism reused for the sensitivity and tree checks. |

No violations; Complexity Tracking is empty.

## Project Structure

### Documentation (this feature)

```text
specs/003-order-workflow-integration/
├── plan.md
├── research.md
├── data-model.md
├── quickstart.md
├── contracts/harness-api.md
├── timings.md            # written by `task journeys:time`, never by a test run (SC-004)
└── tasks.md              # next stage, not created here
```

### Source Code (repository root)

```text
tests/
├── conftest.py                       # existing; PR 5 adds the defect hook and nested-run marker
├── fakes/runner.py                   # existing; PR 4 adds a configurable launch return value
├── support/
│   ├── journey.py                    # PR 1: Journey harness (reopen per step, clock, ids, log)
│   ├── audit.py                      # PR 1: audit_book, Violation
│   ├── procs.py                      # PR 1: spawn targets (kill points, swarm, holder, observer)
│   └── defects.py                    # PR 1 skeleton, PR 5 the seven defects
├── unit/
│   └── test_book_audit.py            # PR 1: each audit check flags its planted violation
├── journeys/
│   ├── test_book.py                  # PR 1: FR-001, FR-002, FR-009, real clock and ids
│   ├── test_file_inspection.py       # PR 1: FR-006, FR-006a
│   ├── test_crash_recover.py         # PR 2: FR-003 (seven rows, three lookup outcomes, grace row)
│   ├── test_swarm_dispatch.py        # PR 3: FR-004
│   ├── test_swarm_mixed.py           # PR 3: FR-005 with the observer
│   ├── test_busy_and_lock.py         # PR 3: FR-008a
│   ├── test_tamper.py                # PR 4: FR-008, UNSAFE_STORE_PATH cases
│   ├── test_late_handle.py           # PR 4: FR-008b
│   ├── test_defect_sensitivity.py    # PR 5: FR-010
│   └── test_tree_unchanged.py        # PR 5: FR-011
└── contract/
    └── test_journey_coverage.py      # PR 5: FR-014 coverage map
Taskfile.yml                          # PR 5: task journeys:time
```

**Structure Decision**: one new test directory, `tests/journeys/`, beside `tests/integration/`,
because journeys are long, spawn many processes and are the unit the defect run and the tree check
select as a group (`pytest tests/journeys`). Shared helpers go in the existing `tests/support/`,
which production code never imports. No `src/` file changes.

## PR Stack (gh stack, bottom to top)

Each layer is green on its own and merges without breaking main; later layers only add files, except
PR 4 (one small edit to `tests/fakes/runner.py`) and PR 5 (edits to `tests/conftest.py` and
`Taskfile.yml`). A layer holding a journey that finds a real defect waits for its fix (FR-013); the
layers below still merge.

| PR | Branch | Contents | Spec |
|---|---|---|---|
| 1 | `003-order-workflow-integration-1-harness-book` | Harness, audit and its self-tests, process helpers, defects skeleton, book journey, real clock journey, file inspection | FR-001, 002, 006, 006a, 007, 009 |
| 2 | `003-order-workflow-integration-2-crash-recover` | Crash and recover rows, three lookup outcomes, within-grace row | FR-003 |
| 3 | `003-order-workflow-integration-3-swarms-lock` | Dispatch swarm, mixed swarm with observer, STORE_BUSY, kill-while-locked | FR-004, 005, 008a |
| 4 | `003-order-workflow-integration-4-tamper-late-handle` | Tamper journeys, UNSAFE_STORE_PATH, late-handle journey, runner launch return option | FR-008, 008b, 012 |
| 5 | `003-order-workflow-integration-5-meta` | Seven defects, sensitivity run, tree check, coverage map, timings task and file, quickstart check | FR-010, 011, 013, 014 |

## Risks and how the plan handles them

| Risk | Handling |
|---|---|
| A journey finds a real defect (the spec expects this might happen) | FR-013: it fails with the requirement named, its layer waits, an issue is opened; no skip, no xfail. |
| 120-second budget | R9: keep journeys small, run the sensitivity run with `-x` per variant, record 3 timings in `timings.md` before PR 5 merges. If over budget, shrink round counts, not coverage. |
| Read-only observer on a WAL file | R6: connect `mode=ro` only after the store has created `-shm`; the observer starts after the store opens. |
| Planted event fails a table constraint | R8: the event insert is checked against the real schema in PR 4; any constraint found is recorded in research, not worked around by editing production code. |
| Defect hooks leak into normal runs | R3: defects apply only when `SF_DEFECT` is set; a test asserts the variable is unset in a normal session. |
