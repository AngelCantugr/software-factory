# Implementation Plan: Factory Database (Order Store Migration)

**Branch**: `002-factory-database` | **Date**: 2026-12-02 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `/specs/002-factory-database/spec.md`

## Summary

Replace 001's file-per-order store with one SQLite database, `<root>/factory.db`, in WAL mode with
`synchronous=FULL`, owned by the gateway-to-be and reached only through a small public store
interface. The order change and its event are written in one transaction, so the gap that
`last_commit` and `reconcile` repaired cannot occur. Consume-once approval and attempt, append-only
events and the write-once sealed request become constraints and triggers in the store, on top of
the core's own checks. The core's behaviour, reason codes and hash rules do not change. The same
store answers the success-measure questions (counts, unapproved and repeated dispatches) and
exports history as JSON lines. No new runtime dependency, no entry point (FR-016), no importer.
Delivered in five stacked layers that start by hiding the file store behind the interface the new
store will implement and end by deleting it.

## Technical Context

**Language/Version**: Python 3.12 or newer (as 001)

**Primary Dependencies**: none at runtime (standard library `sqlite3`, `os`, `json`, `datetime`);
`pytest` for development

**Storage**: one SQLite file, `<store_root>/factory.db`, WAL, `synchronous=FULL`, mode 0600; see
[research.md](research.md) R2 to R4 and [data-model.md](data-model.md)

**Testing**: `pytest`, run with `uv run pytest -q` (also `task test`); `spawn` child processes with
`os._exit` injected through the store's `fault` hook for crash points (R10); threads and a second
process for concurrency

**Target Platform**: macOS and Linux on a local disk; Windows and network filesystems are not
targets

**Project Type**: single library (no CLI, no service)

**Performance Goals**: none beyond correctness; 100 concurrent dispatches across 2 processes finish
inside a test timeout of 60 seconds

**Constraints**: no runtime dependency, no entry point, every write all-or-nothing and durable on
return, owner-only permissions, symlinks refused

**Scale/Scope**: one operator, hundreds of orders, one machine, one store file

## Constitution Check

*GATE: passed before Phase 0 research; re-checked after Phase 1 design.*

| Principle | Status | How the plan satisfies it |
|---|---|---|
| I. The sealed order is what runs | Pass | Request is write-once after seal (FR-005, R6); dispatch still recomputes the hash from the stored body; one tamper test per sealed field (SC-004) |
| II. A human approves every dispatch | **Deviation, carried from 001, justified below** | Approval is still only written by `dispatch`; the store adds a one-approval constraint (R7); still no entry point |
| III. Done is decided by the core | Pass (unchanged) | No change to lifecycle or evaluation; deliverable evaluation stays a later feature |
| IV. Ports and adapters, no speculative ports | Pass | No store protocol or registry; one concrete `SqliteStore`; the file store is deleted, not kept as a second adapter (FR-009, FR-015) |
| V. Runner output is untrusted | Pass, with one accepted window (Complexity Tracking) | Store never keeps runner text; file and side files 0600; symlinks refused (R3) |
| VI. Everything traces to an order id | **Deviation, carried from 001, justified below** | Every event row carries the order id and a gap-free `seq`; "written only by the gateway" is still not enforceable without a gateway |
| VII. Test-first, fakes over prose gates | Pass | RED/GREEN pairs; fake runner and `fault` hook; `test_sc_coverage.py` keeps every 001 and 002 criterion mapped to a test (FR-014) |
| VIII. Prove before building, stay small | Pass | stdlib only; no importer, no hash chain, no backup tooling, no schema-migration machinery; the two `[unverified]` SQLite behaviours (R3 side-file modes `T-perm`, header authority `T-header`) each get a spike task before dependent code |

### Recorded deviation from principles II and VI (required by FR-016)

- **What**: as in 001's plan, the core accepts an approval signal from whoever calls `dispatch`,
  and any caller can write the store, because no gateway or permission prompt exists yet.
- **Why it is acceptable now**: this feature adds no command, script, MCP tool or listener, and the
  existing contract test `tests/contract/test_no_entry_points.py` still fails the build if one is
  added. The new store does not widen the surface: the export and question operations are library
  calls reachable only from tests. The recorded approval source stays `operator_signal`. A caller
  could still import the module from a shell; that gap is the exploration's risk R5 and closes with
  the gateway and OAuth work.
- **Simpler alternative rejected**: holding this change until the gateway exists. The gateway will
  wrap the core and read the success measures from the store, so the store has to be right first.
- **Exit condition**: unchanged from 001: the gateway feature's spec MUST make `operator_prompt` the
  only approval source it records and MUST keep the core unreachable from model-facing tools except
  through the prompted `dispatch` tool.

## Project Structure

### Documentation (this feature)

```text
specs/002-factory-database/
├── exploration.md       # the design ledger this spec came from
├── spec.md
├── plan.md
├── research.md
├── data-model.md
├── quickstart.md
├── contracts/
│   └── store-api.md
└── tasks.md             # produced by /spec-kit-dev:tasks
```

### Source Code (repository root)

```text
src/software_factory/
├── errors.py            # + StoreConflict (PR 1); + STORE_IMMUTABLE, STORE_BUSY, STORE_SCHEMA_UNSUPPORTED, STORE_CORRUPT, STORE_WRITE_FAILED (PR 2)
├── store.py             # 001 file store; gains the seam in PR 1; deleted in PR 5
├── sqlite_store.py      # new: SqliteStore (open checks, schema, commit, events, questions, export)
├── core.py              # public store operations only; retry helper; no lock, reconcile, last_commit
│                        # (OrderCore gains store_options for wait_seconds and fault)
└── ...                  # lifecycle, hashing, secrets_scan, runner, entry_points unchanged
tests/
├── support/             # new: seed.py (the one shared way tests seed an order, switched in PR 1),
│                        #      raw_db.py (drop a trigger on a test copy to tamper or plant events)
├── unit/                # + test_store_open, test_store_immutability, test_store_busy,
│                        #   test_store_write_failed, test_store_questions, test_core_retry
├── integration/         # + test_store_crash, test_store_concurrency, test_store_open_race;
│                        #   001 crash, concurrency and tamper tests adapted per FR-014 in PR 4
├── contract/            # + test_store_seam; test_sc_coverage keys namespaced (001/SC-n, 002/SC-n)
docs/lifecycle.md        # unchanged (it has no file-store terms)
specs/001-order-core/data-model.md  # reason-code list extended in PR 2; superseded note for its
                                    # storage and event sections added in PR 5 (points to 002)
```

**Structure Decision**: keep the single `src/` library. One new module for the new store; the old
one is deleted in the last layer, so no layer leaves two live stores selectable by the core.

## PR Stack

Five independently mergeable layers, bottom to top, driven from one worktree with `gh stack`
(AGENTS.md: `git status --porcelain` empty before switching layers, navigate by branch name).
Each layer's tests pass without the layers above it. Each FR or SC has one primary layer under
"Owns".

| PR | Layer | Delivers | Owns |
|---|---|---|---|
| 1 | Seam on the file store | `StoreConflict` in `errors.py`; file store gains `read_request`, `write_request`, `commit(order_id, record, event, expected_version)` (checks the version under its flock, derives `last_commit` from the event so `reconcile` still works), `append_event(..., expected_version)`, `clear_marker`, `create_order(record, event)`, and `commit` accepts `request=` (the file store writes the request then the order, as today); core stops calling `lock` and private store members and gets the retry helper; `tests/support/seed.py` and every test that seeded through `commit(..., last_commit)` switch to it (call-shape edits only, listed per file in tasks.md); `test_store_seam.py`; a test that forces a conflict and sees one retry | FR-009, SC-006, the retry part of FR-007 |
| 2 | SqliteStore | `sqlite_store.py`: open checks and idempotent initialisation (R3, R4), tables, triggers, constraints, `commit`/`append_event`/`clear_marker`/`read_*`, busy and write-failed handling, `fault` hook, `close()`; the five new reason codes with `test_errors.py` and 001's reason-code list; spikes `T-perm` and `T-header` first; store-level crash, concurrency, immutability, open-race and write-failed tests; not used by the core yet | FR-001 to FR-008, FR-010, FR-011, FR-017, SC-003, SC-008, store-level SC-001 and SC-002 |
| 3 | Questions and export | `count_created`, `count_by_status`, `unapproved_dispatches`, `repeated_dispatches`, `export_events`, with `raw_db.py` to plant mismatches; export compared to `read_events` | FR-012, FR-013, SC-007 (store part) |
| 4 | Switch-over | `OrderCore` builds `SqliteStore` (`store_options`); `commit`/`create_order` shapes; the retry helper wraps dispatch phases separately; the 001 suite adapted per FR-014 (crash helpers, tamper via `raw_db.py`); file store still present but unreferenced; `test_sc_coverage.py` namespaced and updated, with a replacement for `test_recovered_dispatched_event_passes_join`; `get_events` compared to export | FR-003, FR-014, FR-016, SC-001, SC-002, SC-004, SC-005 through the core, SC-007 (core part) |
| 5 | Remove the file store | delete `store.py`, `reconcile`, `last_commit`, `recovered`, file-layout tests and the PR 1 shims; superseded note in `specs/001-order-core/data-model.md`; docs | FR-015 |

If PR 4 has to be reverted, main keeps layers 1 to 3 (an unused new store) and the 001 behaviour.

## Complexity Tracking

| Violation | Why Needed | Simpler Alternative Rejected Because |
|-----------|------------|-------------------------------------|
| Principles II and VI deviation (see above) | The store must be right before the gateway wraps it | Waiting for the gateway leaves nothing to test its guarantees against |
| Symlink window between the `O_NOFOLLOW` checks and SQLite's by-path open (constitution V, research R3) | Python 3.12 has no `SQLITE_OPEN_NOFOLLOW`; a post-connect identity check narrows it | Opening through `/proc/self/fd` (Linux only, not macOS); accepted for a single-operator machine |
