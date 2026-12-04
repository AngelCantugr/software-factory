# Quickstart: order workflow integration tests

Everything goes through `pytest`; there is no entry point.

## Prerequisites

- Python 3.12 or newer and `uv`; `uv sync --frozen` from the repository root.
- A local disk for temporary stores (WAL needs one); the setup script's preflight checks this.

## Run

```bash
uv run pytest -q                    # whole suite, journeys included, no skips
uv run pytest tests/journeys -q     # journeys only
task journeys:time                  # one invocation runs the suite three times, appending each run's
                                    # exit status, duration and tree result to timings.md
```

## What each journey group proves

| Group | Spec | File |
|---|---|---|
| Six-order book, reopen every step, real clock and ids | FR-001, 002, 009 | `tests/journeys/test_book.py` |
| File modes, journal mode, store settings | FR-006, 006a | `tests/journeys/test_file_inspection.py` |
| Seven kill points, three lookup outcomes, within-grace row | FR-003 | `tests/journeys/test_crash_recover.py` |
| 20 orders x 4 processes, one launch each | FR-004 | `tests/journeys/test_swarm_dispatch.py` |
| Mixed swarm, racing cancel, observer | FR-005 | `tests/journeys/test_swarm_mixed.py` |
| STORE_BUSY, kill while locked | FR-008a | `tests/journeys/test_busy_and_lock.py` |
| Out-of-band tampering, unsafe store paths | FR-008 | `tests/journeys/test_tamper_journey.py` |
| Late handle | FR-008b | `tests/journeys/test_late_handle.py` |
| Seven planted defects each turn a journey red | FR-010 | `tests/journeys/test_defect_sensitivity.py` |
| Working tree unchanged | FR-011 | `tests/journeys/test_tree_unchanged.py` |
| Coverage map | FR-014 | `tests/contract/test_journey_coverage.py` |
| Audit checks each flag a planted violation | FR-007 | `tests/unit/test_book_audit.py` |

## Manual check

Run `task journeys:time` once on the 4-core environment and commit the resulting `timings.md`
with PR 5; each of its three runs must be under 120 seconds and show a clean tree (SC-004, SC-005).
