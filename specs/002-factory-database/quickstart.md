# Quickstart: validating the factory database

Runs the feature's checks end to end. No entry point exists, so everything goes through `pytest`.

## Prerequisites

- Python 3.12 or newer and `uv`; `uv sync` from the repository root (installs `pytest` only).
- A local disk for the temporary store (WAL does not work on network filesystems).

## Run

```bash
uv run pytest -q     # or: task test
```

Expected: all tests pass, none skipped (constitution VII).

## Scenarios the suite proves

| Scenario | Spec | Where |
|---|---|---|
| Open refusals: symlink, broad permissions, newer schema, corrupt file; no `-wal`/`-shm` created | FR-010, FR-011, SC-008 | `tests/unit/test_store_open.py` |
| Events and sealed request cannot be changed; one approval, one attempt | FR-004 to FR-006, SC-003 | `tests/unit/test_store_immutability.py` |
| Kill at every commit point leaves order and events in step | FR-002, FR-003, SC-001 | `tests/integration/test_crash_points.py` |
| 100 racing dispatches over 20 orders and 2 processes: one launch each | FR-007, SC-002 | `tests/integration/test_dispatch_concurrency.py` |
| Busy store refuses `STORE_BUSY` and writes nothing | FR-007 | `tests/unit/test_store_busy.py` |
| Out-of-band edit of a sealed request refuses dispatch (raw-db helper) | FR-005, SC-004 | `tests/integration/test_tamper.py`, `tests/support/raw_db.py` |
| Read-only or full store: `STORE_WRITE_FAILED`, previous state kept | FR-011, FR-017 | `tests/unit/test_store_write_failed.py` |
| First open from two processes; kill during initialisation | FR-011, SC-001, SC-008 | `tests/integration/test_store_open_race.py` |
| `REPLACE` on events and requests is refused; marker clearing; late handle replaces a response | FR-004 to FR-006 | `tests/unit/test_store_immutability.py` |
| Store-level kill points and 100-racer dispatch | SC-001, SC-002 | `tests/integration/test_store_crash.py`, `tests/integration/test_store_concurrency.py` |
| Core kill at every write point; 100 racing dispatches through the core; racing seals; per-field tamper | SC-001, SC-002, SC-004 | `tests/integration/test_core_crash_points.py`, `test_core_concurrency.py`, `test_seal_race.py`, `test_tamper.py` |
| Forced `StoreConflict` retries exactly once | FR-007 | `tests/unit/test_core_retry.py` |
| Counts, planted unapproved and double dispatches, export | FR-012, FR-013, SC-007 | `tests/unit/test_store_questions.py` |
| Core touches no store internals | FR-009, SC-006 | `tests/contract/test_store_seam.py` |
| Every 001 success criterion still has a passing test | FR-014, SC-005 | `tests/contract/test_sc_coverage.py` |

## Manual check

None. The store has no entry point; the suite is the check.
