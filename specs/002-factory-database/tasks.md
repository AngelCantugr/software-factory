# Tasks: Factory Database (Order Store Migration)

**Input**: Design documents from `specs/002-factory-database/` (plan.md, spec.md, data-model.md,
contracts/store-api.md, research.md, quickstart.md)

Tasks are grouped by PR layer, bottom to top. Each PR section is independently mergeable. Every
`[RED]` task writes one failing test for one behavior and cites its FR or SC; its `[GREEN]` task
implements only that. `[SKIP-TDD: ...]` tasks are test support, refactors covered by the existing
001 suite, spikes, test adaptation (FR-014) or regression guards on behavior an earlier pair
already built, which pass on first run by design. If a guard fails, fix the behavior in the layer
that owns it and record it as a bug in that layer's PR description.

## Driving the stack

- Branches, bottom to top: `002-factory-database-1-seam`, `002-factory-database-2-sqlite-store`,
  `002-factory-database-3-questions`, `002-factory-database-4-switch-over`,
  `002-factory-database-5-remove-file-store`.
- Create them once with `gh stack init <b1> ... <b5>` from **one** worktree; do not create a
  worktree per layer.
- Before switching layers, confirm `git status --porcelain` prints nothing. Navigate by branch name.
- When a layer's tasks are done, run `uv run pytest -q` (or `task test`; there is no CI yet), then
  `gh stack submit --auto --open`. After any layer merges, run `gh stack sync --prune`.
- Plan layers 4a and 4b are PR 4 and PR 5 here. If PR 4 has to be reverted, main keeps layers 1 to 3.
- Test-file rule (FR-014): a class (a) test is deleted or replaced, a class (b) test changes only
  how it seeds, tampers or crashes, and a class (c) test is not edited. Every edit to an existing
  test file below is named in its task.

## PR 1: Seam on the file store

Hide the file store behind the operations the new store will implement, and move the core onto them
without changing behaviour. Depends on nothing. The old three-argument `commit` and `reconcile` stay
as shims inside the file store until PR 5. Owns FR-009, SC-006 and the retry part of FR-007.


### Store operations on the file store

- [x] T001 [RED] Write failing test: commit(order_id, record, event, expected_version) writes the
      record at version+1 and appends its one event, deriving last_commit from the event so
      reconcile still finds nothing missing —
      tests/unit/test_store.py::test_commit_writes_record_and_its_event (FR-009, FR-014)
- [x] T002 [GREEN] Implement: commit(order_id, record, event, expected_version) writes the record
      at version+1 and appends its one event, deriving last_commit from the event so reconcile
      still finds nothing missing — src/software_factory/store.py (FR-009, FR-014) (pairs: T001)
- [x] T003 [RED] Write failing test: a commit whose expected_version is stale raises
      StoreConflict, an internal exception and not a reason code, and writes nothing —
      tests/unit/test_store.py::test_stale_expected_version_raises_store_conflict (FR-007)
- [x] T004 [GREEN] Implement: a commit whose expected_version is stale raises StoreConflict, an
      internal exception and not a reason code, and writes nothing —
      src/software_factory/errors.py, src/software_factory/store.py (FR-007) (pairs: T003)
- [x] T005 [RED] Write failing test: append_event(order_id, event, expected_version) refuses a
      stale version with StoreConflict and appends nothing —
      tests/unit/test_store.py::test_append_event_checks_expected_version (FR-002, FR-007)
- [x] T006 [GREEN] Implement: append_event(order_id, event, expected_version) refuses a stale
      version with StoreConflict and appends nothing — src/software_factory/store.py (FR-002,
      FR-007) (pairs: T005)
- [x] T007 [RED] Write failing test: clear_marker(order_id, expected_version) clears
      launch_attempt's marker with no event and no version change, and refuses a stale version —
      tests/unit/test_store.py::test_clear_marker_writes_no_event_and_keeps_version (FR-002)
- [x] T008 [GREEN] Implement: clear_marker(order_id, expected_version) clears launch_attempt's
      marker with no event and no version change, and refuses a stale version —
      src/software_factory/store.py (FR-002) (pairs: T007)
- [x] T009 [RED] Write failing test: create_order(record, event) writes the order at version 1
      with the created event at version 1, and a duplicate id leaves the first order unchanged —
      tests/unit/test_store.py::test_create_order_writes_version_one_and_created_event (FR-009,
      FR-014)
- [x] T010 [GREEN] Implement: create_order(record, event) writes the order at version 1 with the
      created event at version 1, and a duplicate id leaves the first order unchanged —
      src/software_factory/store.py (FR-009, FR-014) (pairs: T009)
- [x] T011 [RED] Write failing test: read_request and write_request are public operations, and
      read_request refuses a body that is not valid JSON or not an object with HASH_MISMATCH —
      tests/unit/test_store.py::test_read_request_refuses_invalid_or_non_object_body (FR-005,
      FR-009)
- [x] T012 [GREEN] Implement: read_request and write_request are public operations, and
      read_request refuses a body that is not valid JSON or not an object with HASH_MISMATCH —
      src/software_factory/store.py (FR-005, FR-009) (pairs: T011)
- [x] T013 [RED] Write failing test: commit accepts request= and writes the sealed request, then
      the order, as seal does today — tests/unit/test_store.py::test_commit_accepts_request
      (FR-002, FR-009)
- [x] T014 [GREEN] Implement: commit accepts request= and writes the sealed request, then the
      order, as seal does today — src/software_factory/store.py (FR-002, FR-009) (pairs: T013)

### Seeding helper on the new operations

- [x] T015 [SKIP-TDD: test support helper, call-shape edits only (FR-014 class b/c)] Create the
      shared seeding helper `seed_order(store, record, event)` over the new `create_order(record,
      event)` and `commit(..., expected_version)` operations, so PR 2 to PR 5 change only this
      helper and switch every test that seeds with `store.commit(..., last_commit)` plus
      `store.reconcile(...)` to it, editing no assertion — tests/support/__init__.py,
      tests/support/seed.py, tests/unit/test_dispatch_checks.py, tests/unit/test_seal.py,
      tests/unit/test_order_book.py, tests/unit/test_create.py, tests/integration/test_resolve.py,
      tests/integration/test_refusal_sweep.py, tests/integration/test_dispatch_launch.py,
      tests/integration/_crash_helpers.py (FR-014)

### The core uses public operations only

- [ ] T016 [RED] Write failing test: create_order, update_draft and seal_order touch no
      store-private name, no lock and no reconcile —
      tests/contract/test_store_seam.py::test_create_update_seal_use_public_store_operations
      (FR-009, SC-006)
- [ ] T017 [GREEN] Implement: create_order, update_draft and seal_order touch no store-private
      name, no lock and no reconcile — src/software_factory/core.py (FR-009, SC-006) (pairs: T016)
- [ ] T018 [RED] Write failing test: dispatch touches no store-private name, no lock and no
      reconcile, and its phases pass expected_version —
      tests/contract/test_store_seam.py::test_dispatch_uses_public_store_operations (FR-009,
      SC-006)
- [ ] T019 [GREEN] Implement: dispatch touches no store-private name, no lock and no reconcile,
      and its phases pass expected_version — src/software_factory/core.py (FR-009, SC-006) (pairs: T018)
- [ ] T020 [RED] Write failing test: resolve, cancel_order, get_order, get_events, list_orders and
      the marker, audit and handle helpers touch no store-private name, no lock and no reconcile;
      marker clearing goes through clear_marker —
      tests/contract/test_store_seam.py::test_remaining_operations_use_public_store_operations
      (FR-009, SC-006)
- [ ] T021 [GREEN] Implement: resolve, cancel_order, get_order, get_events, list_orders and the
      marker, audit and handle helpers touch no store-private name, no lock and no reconcile;
      marker clearing goes through clear_marker — src/software_factory/core.py (FR-009, SC-006)
      (pairs: T020)
- [ ] T022 [RED] Write failing test: a StoreConflict makes the core re-read and re-check once and
      counts the retry in a counter tests can read; five conflicts re-raise StoreConflict
      (STORE_BUSY arrives in PR 2 and is mapped in PR 4) —
      tests/unit/test_core_retry.py::test_conflict_retries_and_counts (FR-007)
- [ ] T023 [GREEN] Implement: a StoreConflict makes the core re-read and re-check once and counts
      the retry in a counter tests can read; five conflicts re-raise StoreConflict (STORE_BUSY
      arrives in PR 2 and is mapped in PR 4) — src/software_factory/core.py (FR-007) (pairs: T022)
- [ ] T024 [VERIFY: check] the 001 suite, including the 100-way dispatch race without the
      per-order lock, passes with no skips (FR-014, SC-006)
      check: `uv run pytest -q`

## PR 2: SqliteStore

The new store beside the old one, not yet used by the core: open checks, initialisation, tables,
triggers, commits, events, busy and write-failure handling, crash hooks, and the store-level tests.
Depends on PR 1 for `StoreConflict`. Owns FR-001 to FR-008, FR-010, FR-011, FR-017, SC-003, SC-008
and the store-level parts of SC-001 and SC-002.

- [ ] T025 [SKIP-TDD: spike, throwaway exploration] Spike T-perm: on a real run confirm SQLite
      gives -wal and -shm the main file's mode, and record the result and the fchmod fallback in
      research.md R3 — specs/002-factory-database/research.md (FR-010)
- [ ] T026 [SKIP-TDD: spike, throwaway exploration] Spike T-header: confirm bytes 60 and 68 of a
      WAL-mode file are current when read without connecting, after init, after a write and after
      close, and record the result in research.md R3 — specs/002-factory-database/research.md
      (FR-011)
- [ ] T027 [SKIP-TDD: test support helper, no product behavior] Create the raw-database helper:
      open a raw sqlite3 connection to a test store, drop a named trigger on that copy, edit a
      sealed request or plant events, and attempt REPLACE — tests/support/raw_db.py (SC-003,
      SC-004)

### Reason codes

- [ ] T028 [RED] Write failing test: the reason-code enumeration is exactly 001's plus
      STORE_IMMUTABLE, STORE_BUSY, STORE_SCHEMA_UNSUPPORTED, STORE_CORRUPT and STORE_WRITE_FAILED
      (the one declared assertion edit, FR-014) —
      tests/unit/test_errors.py::test_reason_codes_exact_and_error_is_structured (FR-014, FR-011)
- [ ] T029 [GREEN] Implement: the reason-code enumeration is exactly 001's plus STORE_IMMUTABLE,
      STORE_BUSY, STORE_SCHEMA_UNSUPPORTED, STORE_CORRUPT and STORE_WRITE_FAILED (the one declared
      assertion edit, FR-014) — src/software_factory/errors.py, specs/001-order-core/data-model.md
      (FR-014, FR-011) (pairs: T028)

### Opening and initialising

- [ ] T030 [RED] Write failing test: a new store root gets factory.db with mode 0600, WAL,
      synchronous FULL, foreign_keys ON, application_id and user_version 1, and pragmas read back
      (fullfsync pragmas on darwin) —
      tests/unit/test_store_open.py::test_new_store_is_owner_only_wal_full_sync (FR-001, FR-002,
      FR-010)
- [ ] T031 [GREEN] Implement: a new store root gets factory.db with mode 0600, WAL, synchronous
      FULL, foreign_keys ON, application_id and user_version 1, and pragmas read back (fullfsync
      pragmas on darwin) — src/software_factory/sqlite_store.py (FR-001, FR-002, FR-010) (pairs: T030)
- [ ] T032 [RED] Write failing test: a symlinked root, factory.db, factory.db-journal, -wal or
      -shm is refused with UNSAFE_STORE_PATH and nothing is created —
      tests/unit/test_store_open.py::test_symlinked_paths_refused (FR-010, SC-008)
- [ ] T033 [GREEN] Implement: a symlinked root, factory.db, factory.db-journal, -wal or -shm is
      refused with UNSAFE_STORE_PATH and nothing is created — src/software_factory/sqlite_store.py
      (FR-010, SC-008) (pairs: T032)
- [ ] T034 [RED] Write failing test: a store file or side file with group or other permission bits
      is refused with UNSAFE_STORE_PATH, file unchanged —
      tests/unit/test_store_open.py::test_broad_permissions_refused (FR-010, SC-008)
- [ ] T035 [GREEN] Implement: a store file or side file with group or other permission bits is
      refused with UNSAFE_STORE_PATH, file unchanged — src/software_factory/sqlite_store.py
      (FR-010, SC-008) (pairs: T034)
- [ ] T036 [RED] Write failing test: a store with a newer user_version is refused with
      STORE_SCHEMA_UNSUPPORTED, main file bytes unchanged and no -wal or -shm created —
      tests/unit/test_store_open.py::test_newer_schema_refused_without_side_files (FR-011, SC-008)
- [ ] T037 [GREEN] Implement: a store with a newer user_version is refused with
      STORE_SCHEMA_UNSUPPORTED, main file bytes unchanged and no -wal or -shm created —
      src/software_factory/sqlite_store.py (FR-011, SC-008) (pairs: T036)
- [ ] T038 [RED] Write failing test: a non-SQLite file, a foreign SQLite file and a file with the
      factory ids but no tables are refused with STORE_CORRUPT, unchanged —
      tests/unit/test_store_open.py::test_corrupt_or_foreign_file_refused (FR-011, SC-008)
- [ ] T039 [GREEN] Implement: a non-SQLite file, a foreign SQLite file and a file with the factory
      ids but no tables are refused with STORE_CORRUPT, unchanged —
      src/software_factory/sqlite_store.py (FR-011, SC-008) (pairs: T038)
- [ ] T040 [RED] Write failing test: a zero-length factory.db, and one a hot journal rolls back to
      empty, are initialised —
      tests/unit/test_store_open.py::test_zero_length_and_hot_journal_files_are_initialised
      (FR-011)
- [ ] T041 [GREEN] Implement: a zero-length factory.db, and one a hot journal rolls back to empty,
      are initialised — src/software_factory/sqlite_store.py (FR-011) (pairs: T040)
- [ ] T042 [RED] Write failing test: an inode that changes between the O_NOFOLLOW check and the
      connection is refused with UNSAFE_STORE_PATH —
      tests/unit/test_store_open.py::test_identity_change_after_connect_refused (FR-010)
- [ ] T043 [GREEN] Implement: an inode that changes between the O_NOFOLLOW check and the
      connection is refused with UNSAFE_STORE_PATH — src/software_factory/sqlite_store.py (FR-010)
      (pairs: T042)
- [ ] T044 [RED] Write failing test: two processes opening a fresh root at once both succeed and
      the schema exists once —
      tests/integration/test_store_open_race.py::test_two_process_first_open (FR-007, FR-011)
- [ ] T045 [GREEN] Implement: two processes opening a fresh root at once both succeed and the
      schema exists once — src/software_factory/sqlite_store.py (FR-007, FR-011) (pairs: T044)
- [ ] T046 [RED] Write failing test: opening a store never appends an event, and SqliteStore is a
      context manager whose close checkpoints the WAL —
      tests/unit/test_store_open.py::test_open_writes_no_event_and_close_checkpoints (FR-003)
- [ ] T047 [GREEN] Implement: opening a store never appends an event, and SqliteStore is a context
      manager whose close checkpoints the WAL — src/software_factory/sqlite_store.py (FR-003)
      (pairs: T046)
- [ ] T048 [RED] Write failing test: an SQLite older than 3.38 is refused with
      STORE_SCHEMA_UNSUPPORTED — tests/unit/test_store_open.py::test_sqlite_version_floor (FR-011)
- [ ] T049 [GREEN] Implement: an SQLite older than 3.38 is refused with STORE_SCHEMA_UNSUPPORTED —
      src/software_factory/sqlite_store.py (FR-011) (pairs: T048)
- [ ] T050 [RED] Write failing test: the opened store creates the tables, indexes and triggers of
      data-model.md at user_version 1, and the schema exists once —
      tests/unit/test_store_open.py::test_schema_matches_data_model (FR-001, FR-004)
- [ ] T051 [GREEN] Implement: the opened store creates the tables, indexes and triggers of
      data-model.md at user_version 1, and the schema exists once —
      src/software_factory/sqlite_store.py (FR-001, FR-004) (pairs: T050)
- [ ] T052 [RED] Write failing test: a store root that does not exist is created with mode 0700,
      and -wal and -shm are created owner-only (with the fchmod fallback from spike T-perm) —
      tests/unit/test_store_open.py::test_root_0700_and_side_files_owner_only (FR-010)
- [ ] T053 [GREEN] Implement: a store root that does not exist is created with mode 0700, and -wal
      and -shm are created owner-only (with the fchmod fallback from spike T-perm) —
      src/software_factory/sqlite_store.py (FR-010) (pairs: T052)

### Orders, events and commits

- [ ] T054 [RED] Write failing test: create_order(record, event) stores the order at version 1 and
      its created event, and read_order rebuilds 001's record shape in one read transaction —
      tests/unit/test_store_commit.py::test_create_and_read_round_trip (FR-001, FR-002)
- [ ] T055 [GREEN] Implement: create_order(record, event) stores the order at version 1 and its
      created event, and read_order rebuilds 001's record shape in one read transaction —
      src/software_factory/sqlite_store.py (FR-001, FR-002) (pairs: T054)
- [ ] T056 [RED] Write failing test: a second create with an id already in use is refused and the
      first order is unchanged; repeated collisions end in UNSAFE_STORE_PATH —
      tests/unit/test_store_commit.py::test_duplicate_order_id_refused (FR-001, FR-017)
- [ ] T057 [GREEN] Implement: a second create with an id already in use is refused and the first
      order is unchanged; repeated collisions end in UNSAFE_STORE_PATH —
      src/software_factory/sqlite_store.py (FR-001, FR-017) (pairs: T056)
- [ ] T058 [RED] Write failing test: read_order, commit, append_event, clear_marker, read_events
      and read_request on an unknown order id are each refused with ORDER_NOT_FOUND and write
      nothing — tests/unit/test_store_commit.py::test_unknown_order_refused_everywhere (FR-017)
- [ ] T059 [GREEN] Implement: read_order, commit, append_event, clear_marker, read_events and
      read_request on an unknown order id are each refused with ORDER_NOT_FOUND and write nothing
      — src/software_factory/sqlite_store.py (FR-017) (pairs: T058)
- [ ] T060 [RED] Write failing test: read_events returns events in seq order and list_order_ids
      returns sorted ids — tests/unit/test_store_commit.py::test_read_events_order_and_list_ids
      (FR-004, FR-013)
- [ ] T061 [GREEN] Implement: read_events returns events in seq order and list_order_ids returns
      sorted ids — src/software_factory/sqlite_store.py (FR-004, FR-013) (pairs: T060)
- [ ] T062 [RED] Write failing test: commit writes the order change and its one event in a single
      transaction at version+1, with seq 1, 2, 3 and no gaps —
      tests/unit/test_store_commit.py::test_commit_writes_order_and_event_together (FR-002,
      FR-004)
- [ ] T063 [GREEN] Implement: commit writes the order change and its one event in a single
      transaction at version+1, with seq 1, 2, 3 and no gaps —
      src/software_factory/sqlite_store.py (FR-002, FR-004) (pairs: T062)
- [ ] T064 [RED] Write failing test: a stale expected_version raises StoreConflict and writes no
      row — tests/unit/test_store_commit.py::test_stale_version_conflicts_and_writes_nothing
      (FR-007)
- [ ] T065 [GREEN] Implement: a stale expected_version raises StoreConflict and writes no row —
      src/software_factory/sqlite_store.py (FR-007) (pairs: T064)
- [ ] T066 [RED] Write failing test: append_event writes only an event at the current version,
      checks expected_version and changes no order field —
      tests/unit/test_store_commit.py::test_append_event_is_event_only_and_version_checked
      (FR-002, FR-004)
- [ ] T067 [GREEN] Implement: append_event writes only an event at the current version, checks
      expected_version and changes no order field — src/software_factory/sqlite_store.py (FR-002,
      FR-004) (pairs: T066)
- [ ] T068 [RED] Write failing test: clear_marker sets the marker to NULL with no event and no
      version change — tests/unit/test_store_commit.py::test_clear_marker_no_event_no_version
      (FR-002)
- [ ] T069 [GREEN] Implement: clear_marker sets the marker to NULL with no event and no version
      change — src/software_factory/sqlite_store.py (FR-002) (pairs: T068)
- [ ] T070 [RED] Write failing test: the dispatched commit inserts the approval and the attempt
      with its marker; an equal row on a later commit is a no-op; the marker is not written by any
      other event type —
      tests/unit/test_store_commit.py::test_side_tables_map_equal_new_and_marker_rules (FR-006,
      FR-008)
- [ ] T071 [GREEN] Implement: the dispatched commit inserts the approval and the attempt with its
      marker; an equal row on a later commit is a no-op; the marker is not written by any other
      event type — src/software_factory/sqlite_store.py (FR-006, FR-008) (pairs: T070)
- [ ] T072 [RED] Write failing test: a second, different approval or attempt for one order is
      refused with ALREADY_DISPATCHED and the first rows are unchanged —
      tests/unit/test_store_immutability.py::test_second_approval_or_attempt_refused (FR-006,
      SC-003)
- [ ] T073 [GREEN] Implement: a second, different approval or attempt for one order is refused
      with ALREADY_DISPATCHED and the first rows are unchanged —
      src/software_factory/sqlite_store.py (FR-006, SC-003) (pairs: T072)
- [ ] T074 [RED] Write failing test: a response is replaced only by a late_handle commit, with the
      earlier handle kept in that event's extra, and any other replacement is refused —
      tests/unit/test_store_immutability.py::test_response_replaced_only_by_late_handle (FR-006)
- [ ] T075 [GREEN] Implement: a response is replaced only by a late_handle commit, with the
      earlier handle kept in that event's extra, and any other replacement is refused —
      src/software_factory/sqlite_store.py (FR-006) (pairs: T074)
- [ ] T076 [RED] Write failing test: the launch-marker liveness fields (pid, process_token,
      started_at, pid_start) round-trip unchanged —
      tests/unit/test_store_commit.py::test_marker_fields_round_trip (FR-008)
- [ ] T077 [GREEN] Implement: the launch-marker liveness fields (pid, process_token, started_at,
      pid_start) round-trip unchanged — src/software_factory/sqlite_store.py (FR-008) (pairs: T076)

### Immutability

- [ ] T078 [RED] Write failing test: updating or deleting an event is refused with STORE_IMMUTABLE
      and the event is unchanged —
      tests/unit/test_store_immutability.py::test_event_update_and_delete_refused (FR-004, SC-003)
- [ ] T079 [GREEN] Implement: updating or deleting an event is refused with STORE_IMMUTABLE and
      the event is unchanged — src/software_factory/sqlite_store.py (FR-004, SC-003) (pairs: T078)
- [ ] T080 [RED] Write failing test: REPLACE on events and requests through a raw connection is
      refused and changes nothing —
      tests/unit/test_store_immutability.py::test_replace_route_closed (FR-004, FR-005, SC-003)
- [ ] T081 [GREEN] Implement: REPLACE on events and requests through a raw connection is refused
      and changes nothing — src/software_factory/sqlite_store.py (FR-004, FR-005, SC-003) (pairs: T080)
- [ ] T082 [RED] Write failing test: the sealed request is written in the seal commit; a rewrite
      after seal is refused with STORE_IMMUTABLE, a draft's request may be overwritten —
      tests/unit/test_store_immutability.py::test_sealed_request_is_write_once (FR-005, SC-003)
- [ ] T083 [GREEN] Implement: the sealed request is written in the seal commit; a rewrite after
      seal is refused with STORE_IMMUTABLE, a draft's request may be overwritten —
      src/software_factory/sqlite_store.py (FR-005, SC-003) (pairs: T082)
- [ ] T084 [RED] Write failing test: read_request refuses a body that is invalid JSON or not an
      object with HASH_MISMATCH —
      tests/unit/test_store_immutability.py::test_read_request_tampered_body_refused (FR-005)
- [ ] T085 [GREEN] Implement: read_request refuses a body that is invalid JSON or not an object
      with HASH_MISMATCH — src/software_factory/sqlite_store.py (FR-005) (pairs: T084)

### Busy, write failures and crash points

- [ ] T086 [RED] Write failing test: a writer that cannot get the store within wait_seconds is
      refused with STORE_BUSY and writes nothing, not even an event —
      tests/unit/test_store_busy.py::test_busy_store_refuses_and_writes_nothing (FR-007)
- [ ] T087 [GREEN] Implement: a writer that cannot get the store within wait_seconds is refused
      with STORE_BUSY and writes nothing, not even an event — src/software_factory/sqlite_store.py
      (FR-007) (pairs: T086)
- [ ] T088 [RED] Write failing test: a non-positive wait_seconds is refused with INVALID_FIELD —
      tests/unit/test_store_busy.py::test_non_positive_wait_refused (FR-007)
- [ ] T089 [GREEN] Implement: a non-positive wait_seconds is refused with INVALID_FIELD —
      src/software_factory/sqlite_store.py (FR-007) (pairs: T088)
- [ ] T090 [RED] Write failing test: a read-only or full store gives STORE_WRITE_FAILED and every
      row is equal before and after —
      tests/unit/test_store_write_failed.py::test_write_failure_keeps_previous_state (FR-011,
      FR-017)
- [ ] T091 [GREEN] Implement: a read-only or full store gives STORE_WRITE_FAILED and every row is
      equal before and after — src/software_factory/sqlite_store.py (FR-011, FR-017) (pairs: T090)
- [ ] T092 [RED] Write failing test: a kill before and after the commit of create_order and commit
      leaves each order consistent: last event version equals order version, version-changing
      events equal version, status equals the last such event's to_status, and reopening writes no
      event — tests/integration/test_store_crash.py::test_kill_around_create_and_commit (FR-002,
      FR-003, SC-001)
- [ ] T093 [GREEN] Implement: a kill before and after the commit of create_order and commit leaves
      each order consistent: last event version equals order version, version-changing events
      equal version, status equals the last such event's to_status, and reopening writes no event
      — src/software_factory/sqlite_store.py (FR-002, FR-003, SC-001) (pairs: T092)
- [ ] T094 [RED] Write failing test: a kill before and after append_event, ending on an event-only
      append, keeps the same invariants —
      tests/integration/test_store_crash.py::test_kill_around_event_only_append (FR-002, SC-001)
- [ ] T095 [GREEN] Implement: a kill before and after append_event, ending on an event-only
      append, keeps the same invariants — src/software_factory/sqlite_store.py (FR-002, SC-001)
      (pairs: T094)
- [ ] T096 [RED] Write failing test: a kill before and after clear_marker leaves the marker set or
      cleared, never torn — tests/integration/test_store_crash.py::test_kill_around_clear_marker
      (FR-002, SC-001)
- [ ] T097 [GREEN] Implement: a kill before and after clear_marker leaves the marker set or
      cleared, never torn — src/software_factory/sqlite_store.py (FR-002, SC-001) (pairs: T096)
- [ ] T098 [RED] Write failing test: a kill before and after initialisation's commit lets the next
      open succeed on an empty store at schema 1 —
      tests/integration/test_store_crash.py::test_kill_during_initialisation (FR-011, SC-001)
- [ ] T099 [GREEN] Implement: a kill before and after initialisation's commit lets the next open
      succeed on an empty store at schema 1 — src/software_factory/sqlite_store.py (FR-011,
      SC-001) (pairs: T098)
- [ ] T100 [RED] Write failing test: two processes racing dispatched commits over 20 orders leave
      exactly one approval and one attempt each, no lost update and no skipped version, with 0
      STORE_BUSY at a raised wait_seconds —
      tests/integration/test_store_concurrency.py::test_two_process_race_leaves_one_attempt_each
      (FR-006, FR-007, SC-002)
- [ ] T101 [GREEN] Implement: two processes racing dispatched commits over 20 orders leave exactly
      one approval and one attempt each, no lost update and no skipped version, with 0 STORE_BUSY
      at a raised wait_seconds — src/software_factory/sqlite_store.py (FR-006, FR-007, SC-002)
      (pairs: T100)
- [ ] T102 [VERIFY: check] the store-level suite passes with no skips (SC-001, SC-002, SC-003,
      SC-008)
      check: `uv run pytest -q tests/unit tests/integration tests/contract`

## PR 3: Questions and export

The success-measure questions and the history export on the new store, as library calls. Depends on
PR 2. Owns FR-012, FR-013 and the store part of SC-007.

### Counting

- [ ] T103 [RED] Write failing test: count_created counts orders created in the half-open UTC
      range [start, end) and includes an order created exactly at start —
      tests/unit/test_store_questions.py::test_count_created_includes_start (FR-012)
- [ ] T104 [GREEN] Implement: count_created counts orders created in the half-open UTC range
      [start, end) and includes an order created exactly at start —
      src/software_factory/sqlite_store.py (FR-012) (pairs: T103)
- [ ] T105 [RED] Write failing test: count_created excludes an order created exactly at end —
      tests/unit/test_store_questions.py::test_count_created_excludes_end (FR-012)
- [ ] T106 [GREEN] Implement: count_created excludes an order created exactly at end —
      src/software_factory/sqlite_store.py (FR-012) (pairs: T105)
- [ ] T107 [RED] Write failing test: count_created normalises an explicit non-UTC offset to UTC —
      tests/unit/test_store_questions.py::test_count_created_normalises_offset (FR-012)
- [ ] T108 [GREEN] Implement: count_created normalises an explicit non-UTC offset to UTC —
      src/software_factory/sqlite_store.py (FR-012) (pairs: T107)
- [ ] T109 [RED] Write failing test: count_created filtered by one repo counts only that repo's
      orders, and a repo with no orders counts 0 —
      tests/unit/test_store_questions.py::test_count_created_by_repo (FR-012)
- [ ] T110 [GREEN] Implement: count_created filtered by one repo counts only that repo's orders,
      and a repo with no orders counts 0 — src/software_factory/sqlite_store.py (FR-012) (pairs: T109)
- [ ] T111 [RED] Write failing test: count_created on an empty store or an empty range returns 0 —
      tests/unit/test_store_questions.py::test_count_created_empty_cases (FR-012)
- [ ] T112 [GREEN] Implement: count_created on an empty store or an empty range returns 0 —
      src/software_factory/sqlite_store.py (FR-012) (pairs: T111)
- [ ] T113 [RED] Write failing test: count_created refuses an end before the start with
      INVALID_FILTER — tests/unit/test_store_questions.py::test_count_created_end_before_start
      (FR-012)
- [ ] T114 [GREEN] Implement: count_created refuses an end before the start with INVALID_FILTER —
      src/software_factory/sqlite_store.py (FR-012) (pairs: T113)
- [ ] T115 [RED] Write failing test: count_created refuses a bound that is not ISO 8601 with an
      explicit offset with INVALID_FILTER —
      tests/unit/test_store_questions.py::test_count_created_non_iso_bound (FR-012)
- [ ] T116 [GREEN] Implement: count_created refuses a bound that is not ISO 8601 with an explicit
      offset with INVALID_FILTER — src/software_factory/sqlite_store.py (FR-012) (pairs: T115)
- [ ] T117 [RED] Write failing test: count_created refuses an empty-string repo with
      INVALID_FILTER — tests/unit/test_store_questions.py::test_count_created_empty_repo (FR-012)
- [ ] T118 [GREEN] Implement: count_created refuses an empty-string repo with INVALID_FILTER —
      src/software_factory/sqlite_store.py (FR-012) (pairs: T117)
- [ ] T119 [RED] Write failing test: count_by_status lists every lifecycle state with 0 where none
      exist, the counts sum to the number of orders, and an empty store is all zeros —
      tests/unit/test_store_questions.py::test_count_by_status_all_states (FR-012)
- [ ] T120 [GREEN] Implement: count_by_status lists every lifecycle state with 0 where none exist,
      the counts sum to the number of orders, and an empty store is all zeros —
      src/software_factory/sqlite_store.py (FR-012) (pairs: T119)

### Audit questions

- [ ] T121 [RED] Write failing test: unapproved_dispatches returns [] when every dispatched order
      has one approval whose hash equals the sealed hash and the event's hash —
      tests/unit/test_store_questions.py::test_unapproved_dispatches_clean_store (FR-012)
- [ ] T122 [GREEN] Implement: unapproved_dispatches returns [] when every dispatched order has one
      approval whose hash equals the sealed hash and the event's hash —
      src/software_factory/sqlite_store.py (FR-012) (pairs: T121)
- [ ] T123 [RED] Write failing test: unapproved_dispatches names an order whose dispatched event
      has no approval, an approval with a different hash, or an event hash that differs from the
      sealed hash, one case per plant —
      tests/unit/test_store_questions.py::test_unapproved_dispatches_each_plant (FR-012, SC-007)
- [ ] T124 [GREEN] Implement: unapproved_dispatches names an order whose dispatched event has no
      approval, an approval with a different hash, or an event hash that differs from the sealed
      hash, one case per plant — src/software_factory/sqlite_store.py (FR-012, SC-007) (pairs: T123)
- [ ] T125 [RED] Write failing test: unapproved_dispatches does not raise on a tampered non-object
      request body —
      tests/unit/test_store_questions.py::test_unapproved_dispatches_tolerates_tampered_body
      (FR-012)
- [ ] T126 [GREEN] Implement: unapproved_dispatches does not raise on a tampered non-object
      request body — src/software_factory/sqlite_store.py (FR-012) (pairs: T125)
- [ ] T127 [RED] Write failing test: repeated_dispatches names an order with two dispatched events
      and returns [] otherwise and on an empty store —
      tests/unit/test_store_questions.py::test_repeated_dispatches (FR-012, SC-007)
- [ ] T128 [GREEN] Implement: repeated_dispatches names an order with two dispatched events and
      returns [] otherwise and on an empty store — src/software_factory/sqlite_store.py (FR-012,
      SC-007) (pairs: T127)

### Export

- [ ] T129 [RED] Write failing test: export_events writes one JSON object per line for one order,
      in seq order, with exactly the read_events fields and no recovered key —
      tests/unit/test_store_questions.py::test_export_one_order_matches_read_events (FR-013,
      SC-007)
- [ ] T130 [GREEN] Implement: export_events writes one JSON object per line for one order, in seq
      order, with exactly the read_events fields and no recovered key —
      src/software_factory/sqlite_store.py (FR-013, SC-007) (pairs: T129)
- [ ] T131 [RED] Write failing test: export_events for all orders writes lines in (order id, seq)
      order, and an empty store writes 0 lines without error —
      tests/unit/test_store_questions.py::test_export_all_and_empty_store (FR-013)
- [ ] T132 [GREEN] Implement: export_events for all orders writes lines in (order id, seq) order,
      and an empty store writes 0 lines without error — src/software_factory/sqlite_store.py
      (FR-013) (pairs: T131)
- [ ] T133 [RED] Write failing test: export_events for an unknown order id is refused with
      ORDER_NOT_FOUND and writes nothing to the stream —
      tests/unit/test_store_questions.py::test_export_unknown_order_refused (FR-013)
- [ ] T134 [GREEN] Implement: export_events for an unknown order id is refused with
      ORDER_NOT_FOUND and writes nothing to the stream — src/software_factory/sqlite_store.py
      (FR-013) (pairs: T133)
- [ ] T135 [RED] Write failing test: on a seeded store of 30 orders across 2 repos and 3 statuses
      the counts, the three unapproved-dispatch plants and the double dispatch return the known
      answers, and each exported history equals read_events —
      tests/integration/test_store_seeded_questions.py::test_seeded_store_known_answers (SC-007)
- [ ] T136 [GREEN] Implement: on a seeded store of 30 orders across 2 repos and 3 statuses the
      counts, the three unapproved-dispatch plants and the double dispatch return the known
      answers, and each exported history equals read_events — src/software_factory/sqlite_store.py
      (SC-007) (pairs: T135)
- [ ] T137 [VERIFY: check] the suite passes with no skips (FR-012, FR-013, SC-007)
      check: `uv run pytest -q`

## PR 4: Switch-over

`OrderCore` runs on `SqliteStore`; the file store stays in the tree, unreferenced, until PR 5. The 001
suite is adapted as FR-014 partitions it. Depends on PR 3. Owns FR-003, FR-014, FR-016 and the
through-the-core parts of SC-001, SC-002, SC-004, SC-005 and SC-007.

### Core on the new store

- [ ] T138 [RED] Write failing test: OrderCore builds a SqliteStore at <root>/factory.db, forwards
      store_options (wait_seconds, fault), creates no ord_ directory, and uses commit(request=) so
      seal is one step — tests/unit/test_core_store.py::test_core_runs_on_sqlite_store (FR-001,
      FR-002, FR-003)
- [ ] T139 [GREEN] Implement: OrderCore builds a SqliteStore at <root>/factory.db, forwards
      store_options (wait_seconds, fault), creates no ord_ directory, and uses commit(request=) so
      seal is one step — src/software_factory/core.py (FR-001, FR-002, FR-003) (pairs: T138)
- [ ] T140 [RED] Write failing test: two racing seals leave one sealed order and the loser gets
      INVALID_TRANSITION, not STORE_IMMUTABLE —
      tests/integration/test_seal_race.py::test_racing_seals_loser_gets_invalid_transition
      (FR-002, FR-014)
- [ ] T141 [GREEN] Implement: two racing seals leave one sealed order and the loser gets
      INVALID_TRANSITION, not STORE_IMMUTABLE — src/software_factory/core.py (FR-002, FR-014)
      (pairs: T140)
- [ ] T142 [RED] Write failing test: a retry helper that exhausts its five re-reads under the
      wait_seconds deadline refuses with STORE_BUSY and writes nothing —
      tests/unit/test_core_retry.py::test_retry_exhaustion_is_store_busy (FR-007)
- [ ] T143 [GREEN] Implement: a retry helper that exhausts its five re-reads under the
      wait_seconds deadline refuses with STORE_BUSY and writes nothing —
      src/software_factory/core.py (FR-007) (pairs: T142)
- [ ] T144 [RED] Write failing test: when dispatch's second phase cannot store the handle because
      the store is busy, the caller gets LAUNCH_OUTCOME_UNKNOWN, the order stays launching and
      resolve finds the launch —
      tests/integration/test_dispatch_launch.py::test_phase_two_busy_reports_unknown_and_resolve_recovers
      (FR-007, FR-008, FR-014)
- [ ] T145 [GREEN] Implement: when dispatch's second phase cannot store the handle because the
      store is busy, the caller gets LAUNCH_OUTCOME_UNKNOWN, the order stays launching and resolve
      finds the launch — src/software_factory/core.py (FR-007, FR-008, FR-014) (pairs: T144)

### Adapt the 001 suite (FR-014)

- [ ] T146 [SKIP-TDD: adapts existing tests per FR-014, assertions untouched] Rewrite the crash
      helpers to pass the store_options fault hook to OrderCore in the spawn child instead of
      patching os.replace, and move test_crash_points.py and test_seal_crash.py to those helpers —
      tests/integration/_crash_helpers.py, tests/integration/test_crash_points.py,
      tests/integration/test_seal_crash.py (FR-014, SC-001)
- [ ] T147 [SKIP-TDD: deletes tests of the removed recovery mechanism, FR-014 class a] Delete
      test_recovered_dispatched_event_passes_join and test_crash_between_request_and_order_files;
      the SC-002 launch-log join they carried is replaced by the join assertion in the SC-002
      guard below — tests/integration/test_crash_points.py, tests/integration/test_seal_crash.py
      (FR-014, SC-002)
- [ ] T148 [SKIP-TDD: adapts existing tests per FR-014, assertions untouched] Make test_tamper.py
      alter a sealed request through the raw-database helper instead of editing request.json, and
      run the concurrency, refusal-sweep and resolve tests against the new store without changing
      an assertion — tests/integration/test_tamper.py,
      tests/integration/test_dispatch_concurrency.py, tests/integration/test_refusal_sweep.py,
      tests/integration/test_resolve.py (FR-014, SC-004)
- [ ] T149 [SKIP-TDD: test-only regression guard on behavior the switch-over built] Add the
      through-the-core SC-001 guard: kill at every write point of every operation, clear_marker,
      an event-only append and initialisation, then check the SC-001 invariants —
      tests/integration/test_core_crash_points.py (SC-001)
- [ ] T150 [SKIP-TDD: test-only regression guard on behavior the switch-over built] Add the
      through-the-core SC-002 guard: 100 racing dispatches over 20 orders and 2 processes with a
      raised wait_seconds give one launch each, one approval each and 0 STORE_BUSY, and the launch
      log joins the dispatched events by hash (this is the replacement for the deleted
      recovered-event join test, and the SC coverage map points to it) —
      tests/integration/test_core_concurrency.py (SC-002)
- [ ] T151 [SKIP-TDD: test-only regression guard on behavior the switch-over built] Add one tamper
      test per sealed field: an out-of-band edit refuses dispatch with HASH_MISMATCH, nothing is
      launched and one dispatch_refused event is appended — tests/integration/test_tamper.py
      (FR-005, SC-004)
- [ ] T152 [SKIP-TDD: test-only regression guard on behavior the switch-over built] Add the core
      part of SC-007: get_events for every seeded order equals the store's exported history —
      tests/integration/test_store_seeded_questions.py (SC-007)
- [ ] T153 [SKIP-TDD: updates the coverage map the contract test reads] Namespace the SC_TESTS
      keys as 001/SC-n and 002/SC-n, map every 001 criterion to a surviving or replacement test,
      add 002's SC-001 to SC-008, and assert every key resolves to a passing test —
      tests/contract/test_sc_coverage.py (FR-014, SC-005)
- [ ] T154 [VERIFY: check] the whole suite passes with no skips and the no-entry-points contract
      test is green (FR-014, FR-016, SC-005)
      check: `uv run pytest -q`

## PR 5: Remove the file store

Delete what the switch-over left unreferenced. Depends on PR 4. Owns FR-015.

- [ ] T155 [SKIP-TDD: deletes tests of the removed file layout, FR-014 class a] Delete the tests
      that assert the file layout itself (ord_ folders, order.lock, symlinked directory walks,
      torn lines), re-map each affected 001 criterion in the coverage map to its SqliteStore test,
      and keep every property covered — tests/unit/test_store.py,
      tests/integration/test_store_atomicity.py, tests/contract/test_sc_coverage.py (FR-014,
      FR-015, SC-005)
- [ ] T156 [RED] Write failing test: the file-store module, reconcile, last_commit, the recovered
      event field and the PR 1 shims are gone: no module in src or in tests other than this file
      imports software_factory.store or names them —
      tests/contract/test_store_seam.py::test_file_store_and_recovery_code_removed (FR-003,
      FR-015)
- [ ] T157 [GREEN] Implement: the file-store module, reconcile, last_commit, the recovered event
      field and the PR 1 shims are gone: no module in src or in tests other than this file imports
      software_factory.store or names them — src/software_factory/store.py,
      src/software_factory/core.py (FR-003, FR-015) (pairs: T156)
- [ ] T158 [SKIP-TDD: documentation only, no product behavior] Add only a superseded note to the
      001 data-model.md (the reason-code list was edited in PR 2): its storage, order-record and
      event sections are replaced by specs/002-factory-database/data-model.md; state in 002's
      data-model.md that the file store is gone — specs/001-order-core/data-model.md,
      specs/002-factory-database/data-model.md (FR-015)
- [ ] T159 [VERIFY: check] the whole suite passes with no skips (FR-014, FR-015, SC-005)
      check: `uv run pytest -q`
- [ ] T160 [VERIFY: check] the quickstart suite command passes (SC-001, SC-002, SC-003, SC-004,
      SC-005, SC-006, SC-007, SC-008)
      check: `uv run pytest -q tests/unit tests/integration tests/contract`
