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

**Performance Goals**: the full command `uv run pytest -q` (existing 514 tests plus every journey,
the sensitivity run and the tree check) under 120 seconds; honest estimate about 100 seconds with
the checks run concurrently (R9). Measured at PR 3, not only at PR 5.

**Constraints**: no production code change (FR-013); no network, no extra process beyond spawned
children (FR-012); every store file under a temporary location; the working tree unchanged after a
run (FR-011); runner text never in audit output (FR-007, FR-012).

**Scale/Scope**: 6 orders in the book journey, 20 orders and 4 processes in the swarms (fixed by
the spec, never shrunk to save time), 7 crash rows, 7 planted defects; about 14 new test files and
4 support modules.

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
├── conftest.py                       # existing; PR 1 adds the SF_NESTED deselection
├── fakes/runner.py                   # existing; PR 4 adds launch_returns and a synchronous launch hook
├── support/
│   ├── journey.py                    # PR 1: Journey harness (reopen per step, empty log, assert_no_marker)
│   ├── audit.py                      # PR 1: audit_book, Violation, assert_clean
│   ├── tree.py                       # PR 5: filesystem snapshot for the tree check
│   ├── defects.py                    # PR 1: apply_from_env (idempotent, raises on unknown); defects land with their journey
│   ├── sensitivity.py                # PR 1: sensitivity runner logic (nested run, first failing journey and named check)
│   ├── coverage_map.py               # PR 1: check_map (uncollectable ids, unmapped items, duplicate basenames)
│   ├── procs_kill.py                 # PR 2: kill targets (run_to_kill, kill helper)
│   └── procs_swarm.py                # PR 3: swarm_dispatch, swarm_mixed, hold_lock, observer
├── unit/
│   ├── test_book_audit.py            # PR 1: each audit check flags its planted violation, missing log, no runner text
│   ├── test_defect_hook.py           # PR 1: no-op unset, refuses unknown letter, idempotent, SF_DEFECT unset outside nested runs
│   └── test_fake_runner.py           # existing; PR 4 adds launch_returns and hook cases
│   ├── test_journey_harness.py       # PR 1: Journey harness cases
│   ├── test_procs_kill.py            # PR 2: kill targets
│   ├── test_procs_swarm.py           # PR 3: swarm, holder, observer targets
│   ├── test_sensitivity_runner.py    # PR 1: what counts as a catch
│   ├── test_nested_deselect.py       # PR 1: SF_NESTED deselection
│   └── test_tree_snapshot.py         # PR 5: tree snapshot helper
├── journeys/
│   ├── test_book.py                  # PR 1: FR-001, 002, 009, 012 (launch marker); fixed and real clock; two-store compare; INVALID_FILTER, empty repo, refused step unchanged
│   ├── test_file_inspection.py       # PR 1: FR-006, FR-006a
│   ├── test_crash_recover.py         # PR 2: FR-003 rows, lookup outcomes, grace row, resolve refused when not launching, file modes and event count after each kill, lookup marker
│   ├── test_swarm_dispatch.py        # PR 3: FR-004
│   ├── test_swarm_mixed.py           # PR 3: FR-005 with the observer
│   ├── test_busy_and_lock.py         # PR 3: FR-008a
│   ├── test_tamper_journey.py        # PR 4: FR-008, UNSAFE_STORE_PATH cases
│   ├── test_late_handle.py           # PR 4: FR-008b
│   ├── test_defect_sensitivity.py    # PR 1 parametrization over tests/support/sensitivity.py; each layer adds its defects
│   └── test_tree_unchanged.py        # PR 5: FR-011
└── contract/
    └── test_journey_coverage.py      # PR 1 harness; each layer adds its entries
Taskfile.yml                          # PR 5: task journeys:time
```

**Structure Decision**: one new test directory, `tests/journeys/`, beside `tests/integration/`,
because journeys are long, spawn many processes and are what the defect run and the tree check
select as a group. Shared helpers go in the existing `tests/support/`, which production code never
imports. No `src/` file changes. **Basename rule**: no directory under `tests/` has an
`__init__.py` and pytest runs in its default import mode, so two test files with the same
basename break collection of the whole suite; every new test file here has a basename that does not
exist elsewhere under `tests/` (the plan's tamper file is `test_tamper_journey.py` for this reason,
and `tests/contract/test_journey_coverage.py` checks it).

## PR Stack (gh stack, bottom to top)

PR 1 is the only base. PRs 2, 3 and 4 depend only on PR 1 and not on one another, so any of them
can wait for a fix without blocking the rest: reorder it to the top of the stack with `gh stack`
and merge the others. Each layer ends every journey with `assert_clean` (FR-002), or the exact
expected violation set for the tamper journeys, names the spec requirement in its assertion
messages (FR-013), and brings its own defects, sensitivity entries and coverage-map entries, so
the proof that a journey can go red lands with the journey.

| PR | Branch | Contents | Spec |
|---|---|---|---|
| 1 | `003-order-workflow-integration-1-harness-book` | Harness, audit and self-tests, defects hook with defects a, b, d, f, g, sensitivity and coverage-map harness, book journey (incl. O5/O6 launch marker, INVALID_FILTER, empty repo, refused step, two-store compare), real clock journey, file inspection | FR-001, 002, 006, 006a, 007, 009, 012 (launch), 013 |
| 2 | `003-order-workflow-integration-2-crash-recover` | Kill targets, FR-003 rows, three lookup outcomes with lookup marker, within-grace row, resolve refused when not launching, modes and event count after each kill | FR-003, 012 (lookup), 009 |
| 3 | `003-order-workflow-integration-3-swarms-lock` | Dispatch swarm with defect c, mixed swarm with observer, STORE_BUSY, kill-while-locked; first timing measurement | FR-004, 005, 008a |
| 4 | `003-order-workflow-integration-4-tamper-late-handle` | Tamper journeys, UNSAFE_STORE_PATH, late-handle journey with defect e, FakeRunner options with their unit cases | FR-008, 008b |
| 5 | `003-order-workflow-integration-5-tree-timings` | Tree check, `task journeys:time`, `timings.md`, final budget and coverage review | FR-011, SC-004, SC-005 |

SC to artifact: SC-001 all journey files; SC-002 swarm, crash and book audits; SC-003
`test_defect_sensitivity.py`; SC-004 and SC-005 `timings.md` (three runs, each with exit status,
duration and tree result) plus `test_tree_unchanged.py`; SC-006 `test_journey_coverage.py`.
FR-013 applies to every layer (requirement ids in assertion messages, no skip or xfail).

## Risks and how the plan handles them

| Risk | Handling |
|---|---|
| A journey finds a real defect | FR-013: it fails naming the requirement, its layer waits and is moved to the top of the stack, the others merge; an issue is opened. No skip, no xfail. |
| 120-second budget | R9: variants run only against the file that catches them, the sensitivity variants and the tree check run concurrently (three at a time), and the first measurement is at PR 3. The fallback is never smaller swarms (spec FR-004 and FR-005 fix them); if the measured total is over, the plan goes back to the spec as an amendment to SC-004, decided by Angel. |
| Observer loses WAL protection | R6: the parent keeps one store connection open for the observer's lifetime; the observer asserts `journal_mode = wal` and reports its snapshot count, which must be at least 1. |
| Killed victim looks alive | R2: the parent joins the victim and checks exit code 77 before any survivor starts. |
| Defect hooks leak into normal runs | R3: the hook refuses unknown letters, is idempotent, and `tests/unit/test_defect_hook.py` asserts `SF_DEFECT` is unset unless `SF_NESTED` is set, so it passes in nested sensitivity runs and cannot make a defect look caught. |
