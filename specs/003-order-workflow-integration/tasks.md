# Tasks: Order Workflow Integration Tests

**Input**: Design documents from `specs/003-order-workflow-integration/` (plan.md, spec.md,
data-model.md, contracts/harness-api.md, research.md, quickstart.md)

Tasks are grouped by PR layer, bottom to top. Each PR section is independently mergeable. This
feature adds tests and test support only, so a `[RED]` task writes a failing test for the support
code (audit, harness, defects hook, helpers) and its `[GREEN]` task implements only that. A journey
over behaviour that 001 and 002 already built is `[SKIP-TDD: ...]`: it passes on first run by
design. Its red proof is stated in its own reason: a planted defect of FR-010 (the sensitivity
journey run at the end of the stack must see it fail first), the audit self-tests that plant the
violation its final `assert_clean` checks, or the journey planting the violation itself. A few
journeys no defect trips (marked "accepted gap" in their reason); that gap is accepted and recorded,
not hidden (constitution VII). If a journey fails, that is a finding
(FR-013): name the spec requirement, open an issue, never skip or xfail it, and move its layer to
the top of the stack so the others merge.

## Driving the stack

- Branches, bottom to top: `003-order-workflow-integration-1-harness-book`,
  `003-order-workflow-integration-2-crash-recover`,
  `003-order-workflow-integration-3-swarms-lock`,
  `003-order-workflow-integration-4-tamper-late-handle`,
  `003-order-workflow-integration-5-tree-timings`.
- Create them once with `gh stack init <b1> ... <b5>` from **one** worktree; do not create a
  worktree per layer.
- Before switching layers, confirm `git status --porcelain` prints nothing. Navigate by branch name.
- When a layer's tasks are done, run `uv run pytest -q` (or `task test`), then
  `gh stack submit --auto --open`. After any layer merges, run `gh stack sync --prune`.
- PRs 2 to 4 depend only on PR 1. Each layer ends every journey with `assert_clean` (or the exact
  expected violation set for the tamper journeys) and names the spec requirement in its assertion
  messages. Every new test file has a basename not used elsewhere under `tests/`.
- `COVERAGE_MAP` and `DEFECTS` are append-only, one entry per line, so layers merge without
  conflicts; each layer adds only its own entries.
- PR 5 order: the tree snapshot (`tests/support/tree.py`) and its tests come before the timing
  and sensitivity journeys that use it.
- Support modules added here beyond the plan's first list: `tests/support/sensitivity.py`,
  `tests/support/coverage_map.py`, `tests/support/tree.py`, `tests/support/procs_kill.py` (PR 2),
  `tests/support/procs_swarm.py` (PR 3). Guard tests: `tests/contract/test_journey_rules.py`,
  `tests/unit/test_coverage_map_checker.py`, plus unit files `test_journey_harness`,
  `test_procs_kill`, `test_procs_swarm`, `test_sensitivity_runner`, `test_nested_deselect` and
  `test_tree_snapshot` under `tests/unit/`.

## PR 1: Harness, audit, book journey, file inspection, defects hook

Base layer. Depends on nothing; PRs 2 to 4 depend only on this one. Owns FR-001, 002, 006,
006a, 007, 009, 012 (launch marker) and the sensitivity, coverage-map and nested-run machinery.

### Journey harness

- [x] T001 [RED] Write failing test: Journey creates an empty runner log in a directory outside the
      store root, and launches() fails when the log is missing —
      tests/unit/test_journey_harness.py::test_log_is_created_empty_outside_store_root (FR-007,
      FR-006)
- [x] T002 [GREEN] Implement: Journey creates an empty runner log in a directory outside the store
      root, and launches() fails when the log is missing — tests/support/journey.py (FR-007, FR-006)
      (pairs: T001)
- [x] T003 [RED] Write failing test: core() closes the previous store through core._store.close()
      and events_total() is the same across a reopen —
      tests/unit/test_journey_harness.py::test_core_reopens_and_event_count_survives (FR-009)
- [x] T004 [GREEN] Implement: core() closes the previous store through core._store.close() and
      events_total() is the same across a reopen — tests/support/journey.py (FR-009) (pairs: T003)
- [x] T005 [RED] Write failing test: Journey(real=True) builds OrderCore with no clock and no ids —
      tests/unit/test_journey_harness.py::test_real_mode_passes_no_clock_or_ids (FR-011)
- [x] T006 [GREEN] Implement: Journey(real=True) builds OrderCore with no clock and no ids —
      tests/support/journey.py (FR-011) (pairs: T005)
- [x] T007 [RED] Write failing test: assert_no_marker fails when the marker string is in any events
      column, in extra, in the audit output or in the raw database text —
      tests/unit/test_journey_harness.py::test_assert_no_marker_scans_every_place (FR-012)
- [x] T008 [GREEN] Implement: assert_no_marker fails when the marker string is in any events column,
      in extra, in the audit output or in the raw database text — tests/support/journey.py (FR-012)
      (pairs: T007)
- [x] T009 [RED] Write failing test: store_connection() returns the connection the store itself
      opened, so its PRAGMA values are the store's own —
      tests/unit/test_journey_harness.py::test_store_connection_is_the_stores_own (FR-006a)
- [x] T010 [GREEN] Implement: store_connection() returns the connection the store itself opened, so
      its PRAGMA values are the store's own — tests/support/journey.py (FR-006a) (pairs: T009)
- [x] T011 [RED] Write failing test: seal(fields) creates and seals as operator and returns
      (order_id, request_hash); dispatch(order_id, hash) returns the status or the FactoryError —
      tests/unit/test_journey_harness.py::test_seal_and_dispatch_helpers (FR-001)
- [x] T012 [GREEN] Implement: seal(fields) creates and seals as operator and returns (order_id,
      request_hash); dispatch(order_id, hash) returns the status or the FactoryError —
      tests/support/journey.py (FR-001) (pairs: T011)
- [x] T013 [RED] Write failing test: close() closes the store so a later core() opens a fresh one on
      the same root — tests/unit/test_journey_harness.py::test_close_then_core_opens_fresh_store
      (FR-009)
- [x] T014 [GREEN] Implement: close() closes the store so a later core() opens a fresh one on the
      same root — tests/support/journey.py (FR-009) (pairs: T013)

### Book audit

- [x] T015 [RED] Write failing test: audit_book on a clean six-order book returns no violations —
      tests/unit/test_book_audit.py::test_clean_book_has_no_violations (FR-007, FR-002)
- [x] T016 [GREEN] Implement: audit_book on a clean six-order book returns no violations —
      tests/support/audit.py (FR-007, FR-002) (pairs: T015)
- [x] T017 [RED] Write failing test: a missing runner log yields exactly [(None, 'runner_log')] and
      no other check runs —
      tests/unit/test_book_audit.py::test_missing_runner_log_is_the_only_violation (FR-007)
- [x] T018 [GREEN] Implement: a missing runner log yields exactly [(None, 'runner_log')] and no
      other check runs — tests/support/audit.py (FR-007) (pairs: T017)
- [x] T019 [RED] Write failing test: an order whose status differs from its last event's to-status
      is flagged status_last_event —
      tests/unit/test_book_audit.py::test_status_must_equal_last_event_to_status (FR-007)
- [x] T020 [GREEN] Implement: an order whose status differs from its last event's to-status is
      flagged status_last_event — tests/support/audit.py (FR-007) (pairs: T019)
- [x] T021 [RED] Write failing test: an event that is not a lifecycle-table row, outside the event-
      only types, is flagged replay —
      tests/unit/test_book_audit.py::test_replay_flags_event_outside_lifecycle_table (FR-007)
- [x] T022 [GREEN] Implement: an event that is not a lifecycle-table row, outside the event-only
      types, is flagged replay — tests/support/audit.py (FR-007) (pairs: T021)
- [x] T023 [RED] Write failing test: created as the first event, the event-only types draft_updated,
      dispatch_refused, launch_outcome_unknown, resolution_inconclusive and late_handle, and
      launching as an end state are not flagged —
      tests/unit/test_book_audit.py::test_replay_allows_event_only_types (FR-007)
- [x] T024 [GREEN] Implement: created as the first event, the event-only types draft_updated,
      dispatch_refused, launch_outcome_unknown, resolution_inconclusive and late_handle, and
      launching as an end state are not flagged — tests/support/audit.py (FR-007) (pairs: T023)
- [x] T025 [RED] Write failing test: more than one launch, or a launch for an order with no
      dispatched event, is flagged launches — tests/unit/test_book_audit.py::test_launches_flagged
      (FR-007, SC-002)
- [x] T026 [GREEN] Implement: more than one launch, or a launch for an order with no dispatched
      event, is flagged launches — tests/support/audit.py (FR-007, SC-002) (pairs: T025)
- [x] T027 [RED] Write failing test: more than one dispatched event for an order is flagged
      dispatched_count — tests/unit/test_book_audit.py::test_dispatched_count_flagged (FR-007)
- [x] T028 [GREEN] Implement: more than one dispatched event for an order is flagged
      dispatched_count — tests/support/audit.py (FR-007) (pairs: T027)
- [x] T029 [RED] Write failing test: a dispatched event with no approval, or an approval hash
      differing from the sealed hash, is flagged approval_match —
      tests/unit/test_book_audit.py::test_approval_match_flagged (FR-007, SC-002)
- [x] T030 [GREEN] Implement: a dispatched event with no approval, or an approval hash differing
      from the sealed hash, is flagged approval_match — tests/support/audit.py (FR-007, SC-002)
      (pairs: T029)
- [x] T031 [RED] Write failing test: a response with no launched or late_handle event of the same
      timestamp is flagged response_event —
      tests/unit/test_book_audit.py::test_response_event_flagged (FR-007)
- [x] T032 [GREEN] Implement: a response with no launched or late_handle event of the same timestamp
      is flagged response_event — tests/support/audit.py (FR-007) (pairs: T031)
- [x] T033 [RED] Write failing test: count_by_status differing from a manual count over list_orders,
      a planted unapproved dispatch and a planted repeated dispatch are each flagged under
      count_by_status, unapproved_dispatches and repeated_dispatches —
      tests/unit/test_book_audit.py::test_store_question_checks_flagged (FR-007)
- [x] T034 [GREEN] Implement: count_by_status differing from a manual count over list_orders, a
      planted unapproved dispatch and a planted repeated dispatch are each flagged under
      count_by_status, unapproved_dispatches and repeated_dispatches — tests/support/audit.py
      (FR-007) (pairs: T033)
- [x] T035 [RED] Write failing test: the export of events differing from per-order events in any
      field or order is flagged export_equal —
      tests/unit/test_book_audit.py::test_export_equal_flagged (FR-007)
- [x] T036 [GREEN] Implement: the export of events differing from per-order events in any field or
      order is flagged export_equal — tests/support/audit.py (FR-007) (pairs: T035)
- [x] T037 [RED] Write failing test: assert_clean passes on an empty violation list and raises
      listing every violation by order id and check name —
      tests/unit/test_book_audit.py::test_assert_clean_passes_and_raises (FR-002, FR-007)
- [x] T038 [GREEN] Implement: assert_clean passes on an empty violation list and raises listing
      every violation by order id and check name — tests/support/audit.py (FR-002, FR-007) (pairs:
      T037)
- [x] T039 [RED] Write failing test: a violation list and assert_clean message never contain runner
      text, only order ids and check names —
      tests/unit/test_book_audit.py::test_audit_output_has_no_runner_text (FR-007, FR-012)
- [x] T040 [GREEN] Implement: a violation list and assert_clean message never contain runner text,
      only order ids and check names — tests/support/audit.py (FR-007, FR-012) (pairs: T039)

### Defects hook, nested runs, sensitivity and coverage harness

- [x] T041 [RED] Write failing test: apply_from_env is a no-op with SF_DEFECT unset and idempotent
      when set — tests/unit/test_defect_hook.py::test_apply_is_noop_unset_and_idempotent (FR-010)
- [x] T042 [GREEN] Implement: apply_from_env is a no-op with SF_DEFECT unset and idempotent when set
      — tests/support/defects.py (FR-010) (pairs: T041)
- [x] T043 [RED] Write failing test: apply_from_env raises on an unknown defect letter —
      tests/unit/test_defect_hook.py::test_unknown_letter_raises (FR-010)
- [x] T044 [GREEN] Implement: apply_from_env raises on an unknown defect letter —
      tests/support/defects.py (FR-010) (pairs: T043)
- [x] T045 [SKIP-TDD: guard on the hook's own contract; passes on first run by design] SF_DEFECT is
      unset unless SF_NESTED is set —
      tests/unit/test_defect_hook.py::test_defect_unset_outside_nested_runs (FR-010)
- [x] T046 [RED] Write failing test: the sensitivity runner treats exit codes 2 to 5, a timeout and
      an import error as failures of the check, not catches —
      tests/unit/test_sensitivity_runner.py::test_only_exit_code_1_counts_as_caught (FR-010)
- [x] T047 [GREEN] Implement: the sensitivity runner treats exit codes 2 to 5, a timeout and an
      import error as failures of the check, not catches — tests/support/sensitivity.py (FR-010)
      (pairs: T046)
- [x] T048 [RED] Write failing test: the sensitivity runner requires the first failing node id to be
      the variant's caught_by or a test under tests/journeys —
      tests/unit/test_sensitivity_runner.py::test_first_failure_must_be_a_journey (FR-010)
- [x] T049 [GREEN] Implement: the sensitivity runner requires the first failing node id to be the
      variant's caught_by or a test under tests/journeys — tests/support/sensitivity.py (FR-010)
      (pairs: T048)
- [x] T050 [RED] Write failing test: the sensitivity result records the first failing journey node
      id and the named check that fired —
      tests/unit/test_sensitivity_runner.py::test_result_records_journey_and_named_check (FR-010,
      SC-003)
- [x] T051 [GREEN] Implement: the sensitivity result records the first failing journey node id and
      the named check that fired — tests/support/sensitivity.py (FR-010, SC-003) (pairs: T050)
- [x] T052 [RED] Write failing test: with SF_NESTED set the sensitivity and tree tests are
      deselected — tests/unit/test_nested_deselect.py::test_nested_run_deselects_meta_tests (FR-010,
      FR-011)
- [x] T053 [GREEN] Implement: with SF_NESTED set the sensitivity and tree tests are deselected —
      tests/conftest.py (FR-010, FR-011) (pairs: T052)
- [x] T054 [RED] Write failing test: check_map flags an item with no node id and a node id that does
      not collect — tests/unit/test_coverage_map_checker.py::test_flags_unmapped_and_uncollectable
      (FR-014, SC-006)
- [x] T055 [GREEN] Implement: check_map flags an item with no node id and a node id that does not
      collect — tests/support/coverage_map.py (FR-014, SC-006) (pairs: T054)
- [x] T056 [RED] Write failing test: check_map flags two test files under tests/ that share a
      basename — tests/unit/test_coverage_map_checker.py::test_flags_duplicate_basenames (FR-014)
- [x] T057 [GREEN] Implement: check_map flags two test files under tests/ that share a basename —
      tests/support/coverage_map.py (FR-014) (pairs: T056)
- [x] T058 [SKIP-TDD: data and a call to the checker; passes on first run by design] COVERAGE_MAP
      (one entry per line, append-only) holds the items of the layers present and
      test_map_is_complete runs check_map over it —
      tests/contract/test_journey_coverage.py::test_map_is_complete (FR-014, SC-006)
- [x] T059 [SKIP-TDD: contract guard over existing files; passes on first run by design] no test
      under tests/journeys uses skip or xfail, every assert carries a message naming a requirement
      id, and no file there imports socket, urllib or http (subprocess only in the sensitivity and
      tree tests) — tests/contract/test_journey_rules.py::test_journeys_follow_the_rules (FR-012,
      FR-013)

### Book journey and file inspection

- [x] T060 [SKIP-TDD: journey over behaviour 001/002 already built; passes on first run by design; red proof: planted defect a and b and d (spec FR-010)] six-order book on a fixed clock and
      ids: O1 draft, O2 sealed then cancelled, O3 running then cancelled, O4 first dispatched with
      no approval (APPROVAL_REQUIRED, one dispatch_refused event) then dispatched, O5 and O6 launch
      raises a marker error (LAUNCH_OUTCOME_UNKNOWN) then resolve finds a handle (running) or
      nothing (failed, LAUNCH_NOT_FOUND); store reopened before every operation; listings repo-a 3,
      repo-b 2, repo-c 1 and by status draft 1, cancelled 2, running 2, failed 1; ends with
      assert_clean — tests/journeys/test_book.py::test_six_order_book (FR-001, FR-002)
- [x] T061 [SKIP-TDD: journey over behaviour 001/002 already built; passes on first run by design; red proof: the audit self-tests plant each violation its final assert_clean checks (T-audit pairs)] launch and lookup marker strings are absent from audit output, every event field and
      the raw database text after O5 and O6 —
      tests/journeys/test_book.py::test_runner_marker_never_stored (FR-012)
- [x] T062 [SKIP-TDD: journey over behaviour 001/002 already built; passes on first run by design; red proof: planted defect d (spec FR-010)] unknown status filter is INVALID_FILTER, a repo
      with no orders lists empty, and a refused dispatch on a draft leaves order and request byte-
      identical — tests/journeys/test_book.py::test_refusals_inside_the_book (FR-001)
- [x] T063 [SKIP-TDD: journey over behaviour 001/002 already built; passes on first run by design; red proof: planted defect f (spec FR-010)] opening the store never appends an event: total
      event count identical before and after every reopen of the book —
      tests/journeys/test_book.py::test_reopen_never_appends_an_event (FR-009)
- [x] T064 [SKIP-TDD: journey over behaviour 001/002 already built; passes on first run by design; no planted defect of FR-010 trips it, an accepted gap recorded in the task list preamble] the
      book also passes with the real clock and the real id source —
      tests/journeys/test_book.py::test_book_with_real_clock_and_ids (FR-011)
- [x] T065 [SKIP-TDD: journey over behaviour 001/002 already built; passes on first run by design; no planted defect of FR-010 trips it, an accepted gap recorded in the task list preamble] two
      runs of the book on two empty stores in one session give the same statuses and event-type
      sequences — tests/journeys/test_book.py::test_two_runs_give_same_sequences (FR-011, SC-005)
- [x] T066 [SKIP-TDD: journey over behaviour 001/002 already built; passes on first run by design; no planted defect of FR-010 trips it, an accepted gap recorded in the task list preamble]
      store directory 0700, database file 0600, -wal and -shm 0600, journal mode wal, files in the
      store directory are a subset of factory.db, -wal and -shm —
      tests/journeys/test_file_inspection.py::test_modes_journal_and_file_set (FR-006)
- [x] T067 [SKIP-TDD: journey over behaviour 001/002 already built; passes on first run by design; red proof: planted defect g (spec FR-010)] a connection the store itself opened reports
      synchronous FULL, foreign keys on and the configured busy timeout —
      tests/journeys/test_file_inspection.py::test_store_connection_settings (FR-006a)

### Planted defects a, b, d, f, g

- [x] T068 [RED] Write failing test: defect a (SqliteStore.commit drops the event row) turns at
      least one journey red, named by its check —
      tests/journeys/test_defect_sensitivity.py::test_defect_is_caught[a] (FR-010, SC-003)
- [x] T069 [GREEN] Implement: defect a (SqliteStore.commit drops the event row) turns at least one
      journey red, named by its check — tests/support/defects.py (FR-010, SC-003) (pairs: T068)
- [x] T070 [RED] Write failing test: defect b (OrderCore._check_dispatchable skips
      APPROVAL_REQUIRED) turns the book journey red —
      tests/journeys/test_defect_sensitivity.py::test_defect_is_caught[b] (FR-010, SC-003)
- [x] T071 [GREEN] Implement: defect b (OrderCore._check_dispatchable skips APPROVAL_REQUIRED) turns
      the book journey red — tests/support/defects.py (FR-010, SC-003) (pairs: T070)
- [x] T072 [RED] Write failing test: defect d (OrderCore.list_orders ignores status) turns the book
      journey red — tests/journeys/test_defect_sensitivity.py::test_defect_is_caught[d] (FR-010,
      SC-003)
- [x] T073 [GREEN] Implement: defect d (OrderCore.list_orders ignores status) turns the book journey
      red — tests/support/defects.py (FR-010, SC-003) (pairs: T072)
- [x] T074 [RED] Write failing test: defect f (SqliteStore._ensure_ready appends an event on open)
      turns the reopen check red —
      tests/journeys/test_defect_sensitivity.py::test_defect_is_caught[f] (FR-010, SC-003)
- [x] T075 [GREEN] Implement: defect f (SqliteStore._ensure_ready appends an event on open) turns
      the reopen check red — tests/support/defects.py (FR-010, SC-003) (pairs: T074)
- [x] T076 [RED] Write failing test: defect g (SqliteStore._connect sets synchronous NORMAL) turns
      the settings check red — tests/journeys/test_defect_sensitivity.py::test_defect_is_caught[g]
      (FR-010, SC-003)
- [x] T077 [GREEN] Implement: defect g (SqliteStore._connect sets synchronous NORMAL) turns the
      settings check red — tests/support/defects.py (FR-010, SC-003) (pairs: T076)
- [x] T078 [SKIP-TDD: coverage-map data, no behaviour] add this layer's entries to the coverage map:
      the book journey, reopen check, runner marker, edge cases, real clock, two-run comparison,
      file modes, settings check and defects a, b, d, f, g — tests/contract/test_journey_coverage.py
      (FR-014, SC-006)
- [x] T079 [VERIFY: check] PR 1 suite is green with no skips (SC-001)
      check: `uv run pytest -q`
      evidence: check exit=0 tree=483552379aafc0dda7591d8e1115b58cc6c640ee log-sha256=a4b34c19e782ba1d2384b8d129a38e613bc110518bdc304c96352eceff6c5811 at=2026-12-03T01:50:50Z

## PR 2: Crash and recover journeys

Depends on PR 1 only. Owns FR-003 and the lookup half of FR-012.

### Kill targets

- [x] T080 [RED] Write failing test: run_to_kill ends the victim with exit code 77 at the named
      store fault point and the nth occurrence —
      tests/unit/test_procs_kill.py::test_victim_exits_77_at_named_point (FR-003)
- [x] T081 [GREEN] Implement: run_to_kill ends the victim with exit code 77 at the named store fault
      point and the nth occurrence — tests/support/procs_kill.py (FR-003) (pairs: T080)
- [x] T082 [RED] Write failing test: the kill helper joins the victim and fails unless its exit code
      is 77 before any survivor starts —
      tests/unit/test_procs_kill.py::test_kill_helper_joins_and_checks_exit_code (FR-003)
- [x] T083 [GREEN] Implement: the kill helper joins the victim and fails unless its exit code is 77
      before any survivor starts — tests/support/procs_kill.py (FR-003) (pairs: T082)

### Crash and recover journeys

- [x] T084 [SKIP-TDD: journey over behaviour 001/002 already built; passes on first run by design; red proof: planted defect a (spec FR-010)] dispatch killed before the commit: sealed, no
      approval, 0 launches; survivor dispatches, 1 launch, running —
      tests/journeys/test_crash_recover.py::test_dispatch_killed_before_commit (FR-003, SC-002)
- [x] T085 [SKIP-TDD: journey over behaviour 001/002 already built; passes on first run by design; red proof: planted defect a (spec FR-010)] dispatch killed after the commit and before the
      runner call: launching with one dispatched event, 0 launches —
      tests/journeys/test_crash_recover.py::test_dispatch_killed_after_commit (FR-003, SC-002)
- [x] T086 [SKIP-TDD: journey over behaviour 001/002 already built; passes on first run by design; red proof: planted defect a (spec FR-010)] dispatch killed after the runner call and before
      the handle is stored (exit_after_launch): launching, one dispatched event, 1 launch —
      tests/journeys/test_crash_recover.py::test_dispatch_killed_after_runner_call (FR-003, SC-002)
- [x] T087 [SKIP-TDD: journey over behaviour 001/002 already built; passes on first run by design; red proof: the audit self-tests plant each violation its final assert_clean checks (T-audit pairs)] seal killed before the commit: draft, no sealed event; survivor seals then dispatches
      — tests/journeys/test_crash_recover.py::test_seal_killed_before_commit (FR-003)
- [x] T088 [SKIP-TDD: journey over behaviour 001/002 already built; passes on first run by design; red proof: the audit self-tests plant each violation its final assert_clean checks (T-audit pairs)] seal killed after the commit: sealed with one sealed event; survivor dispatches —
      tests/journeys/test_crash_recover.py::test_seal_killed_after_commit (FR-003)
- [x] T089 [SKIP-TDD: journey over behaviour 001/002 already built; passes on first run by design; red proof: the audit self-tests plant each violation its final assert_clean checks (T-audit pairs)] cancel killed before the commit: still sealed; survivor cancels —
      tests/journeys/test_crash_recover.py::test_cancel_killed_before_commit (FR-003)
- [x] T090 [SKIP-TDD: journey over behaviour 001/002 already built; passes on first run by design; red proof: the audit self-tests plant each violation its final assert_clean checks (T-audit pairs)] cancel killed after the commit: cancelled with one cancelled event; survivor's
      dispatch gets ORDER_CANCELLED —
      tests/journeys/test_crash_recover.py::test_cancel_killed_after_commit (FR-003)
- [x] T091 [SKIP-TDD: journey over behaviour 001/002 already built; passes on first run by design; red proof: the audit self-tests plant each violation its final assert_clean checks (T-audit pairs)] survivor clock at least 61 s past the marker, lookup finds a handle: running, launches
      stay at 0 or 1 — tests/journeys/test_crash_recover.py::test_resolve_found_after_kill (FR-003)
- [x] T092 [SKIP-TDD: journey over behaviour 001/002 already built; passes on first run by design; red proof: the audit self-tests plant each violation its final assert_clean checks (T-audit pairs)] survivor clock past the grace, lookup finds nothing: failed with LAUNCH_NOT_FOUND —
      tests/journeys/test_crash_recover.py::test_resolve_not_found_after_kill (FR-003)
- [x] T093 [SKIP-TDD: journey over behaviour 001/002 already built; passes on first run by design; red proof: the audit self-tests plant each violation its final assert_clean checks (T-audit pairs)] survivor clock past the grace, lookup raises a marker error: launching with a
      resolution_inconclusive event, and a later resolve finishes it; marker absent from audit
      output, events and raw database text —
      tests/journeys/test_crash_recover.py::test_resolve_lookup_error_after_kill (FR-003, FR-012)
- [x] T094 [SKIP-TDD: journey over behaviour 001/002 already built; passes on first run by design; red proof: the audit self-tests plant each violation its final assert_clean checks (T-audit pairs)] survivor clock 5 s past the marker: launching, one resolution_inconclusive event and 0
      lookups — tests/journeys/test_crash_recover.py::test_resolve_within_grace_is_inconclusive
      (FR-003)
- [x] T095 [SKIP-TDD: journey over behaviour 001/002 already built; passes on first run by design; no planted defect of FR-010 trips it, an accepted gap recorded in the task list preamble]
      resolve on an order that is not launching is refused with INVALID_TRANSITION and writes
      nothing — tests/journeys/test_crash_recover.py::test_resolve_refused_when_not_launching
      (FR-003)
- [x] T096 [SKIP-TDD: journey over behaviour 001/002 already built; passes on first run by design; red proof: the audit self-tests plant each violation its final assert_clean checks (T-audit pairs)] after every kill row, -wal and -shm are 0600 and reopening appended no event; each row
      ends with assert_clean —
      tests/journeys/test_crash_recover.py::test_modes_and_event_count_after_each_kill (FR-009,
      FR-002, FR-006)
- [x] T097 [SKIP-TDD: coverage-map data, no behaviour] add this layer's entries to the coverage map:
      each FR-003 row, the three lookup outcomes, the grace row, the not-launching refusal, kill
      modes and event count — tests/contract/test_journey_coverage.py (FR-014, SC-006)
- [x] T098 [VERIFY: check] PR 2 suite is green with no skips (SC-001)
      check: `uv run pytest -q`
      evidence: check exit=0 tree=9cb95f2bf8d4b8753c8a4566dcbfa40526044da9 log-sha256=ea01b0afec547450a959898c23a3fd9750b75c0c8af69d044a7a598404483bbe at=2026-12-03T02:00:15Z

## PR 3: Swarms, lock and observer

Depends on PR 1 only. Owns FR-004, 005, 008a and defect c. First timing measurement.

### Swarm, holder and observer targets

- [x] T099 [RED] Write failing test: swarm_dispatch writes one outcome line per dispatch call and
      exits cleanly — tests/unit/test_procs_swarm.py::test_swarm_dispatch_reports_every_call
      (FR-004)
- [x] T100 [GREEN] Implement: swarm_dispatch writes one outcome line per dispatch call and exits
      cleanly — tests/support/procs_swarm.py (FR-004) (pairs: T099)
- [x] T101 [RED] Write failing test: swarm_mixed runs a per-process operation script for the given
      rounds and reports each outcome —
      tests/unit/test_procs_swarm.py::test_swarm_mixed_runs_its_script (FR-005)
- [x] T102 [GREEN] Implement: swarm_mixed runs a per-process operation script for the given rounds
      and reports each outcome — tests/support/procs_swarm.py (FR-005) (pairs: T101)
- [x] T103 [RED] Write failing test: hold_lock keeps the write lock for the given seconds and writes
      a ready file first — tests/unit/test_procs_swarm.py::test_hold_lock_holds_and_signals
      (FR-008a)
- [x] T104 [GREEN] Implement: hold_lock keeps the write lock for the given seconds and writes a
      ready file first — tests/support/procs_swarm.py (FR-008a) (pairs: T103)
- [x] T105 [RED] Write failing test: observe asserts journal mode wal, takes read-only snapshots
      until the stop file appears and reports its snapshot count —
      tests/unit/test_procs_swarm.py::test_observe_snapshots_in_wal_mode (FR-005)
- [x] T106 [GREEN] Implement: observe asserts journal mode wal, takes read-only snapshots until the
      stop file appears and reports its snapshot count — tests/support/procs_swarm.py (FR-005)
      (pairs: T105)

### Swarm and lock journeys

- [x] T107 [SKIP-TDD: journey over behaviour 001/002 already built; passes on first run by design; red proof: planted defect c (spec FR-010)] 4 processes each dispatch all 20 sealed orders:
      each order has one dispatched event and one launch (20 of 20) and every other dispatch got
      ALREADY_DISPATCHED; ends with assert_clean —
      tests/journeys/test_swarm_dispatch.py::test_dispatch_swarm_one_launch_each (FR-004, SC-002)
- [x] T108 [SKIP-TDD: journey over behaviour 001/002 already built; passes on first run by design; red proof: the audit self-tests plant each violation its final assert_clean checks (T-audit pairs)] mixed swarm of 10 rounds over 4 processes with 3 cancels before dispatch and 3 cancel-
      versus-dispatch races, each race ending in cancel-first, cancel-while-launching
      (INVALID_TRANSITION) or cancel-after-running; launches per order at most 1; resolve outcomes
      limited to INVALID_TRANSITION or resolution_inconclusive with 0 lookups —
      tests/journeys/test_swarm_mixed.py::test_mixed_swarm_and_races (FR-005, SC-002)
- [x] T109 [SKIP-TDD: journey over behaviour 001/002 already built; passes on first run by design; no planted defect of FR-010 trips it, an accepted gap recorded in the task list preamble] the
      observer, with the parent holding one store connection open, takes at least 1 snapshot and
      never sees a status differing from the last event's to-status —
      tests/journeys/test_swarm_mixed.py::test_observer_sees_consistent_snapshots (FR-005)
- [x] T110 [SKIP-TDD: journey over behaviour 001/002 already built; passes on first run by design; no planted defect of FR-010 trips it, an accepted gap recorded in the task list preamble]
      writer core built before the holder signals; holder keeps the lock 3 s, writer with a 1 s wait
      is refused STORE_BUSY from the write call and the event count is unchanged —
      tests/journeys/test_busy_and_lock.py::test_store_busy_refuses_and_writes_nothing (FR-008a)
- [x] T111 [SKIP-TDD: journey over behaviour 001/002 already built; passes on first run by design; no planted defect of FR-010 trips it, an accepted gap recorded in the task list preamble] a
      writer killed with Process.kill after its ready file while another holds the lock: its change
      is absent or complete, survivors (waiting longer than the hold) finish and the audit is clean
      — tests/journeys/test_busy_and_lock.py::test_kill_while_locked (FR-008a)

### Planted defect c

- [x] T112 [RED] Write failing test: defect c (OrderCore.dispatch calls runner.launch again on an
      ALREADY_DISPATCHED refusal) turns the dispatch swarm red on launches —
      tests/journeys/test_defect_sensitivity.py::test_defect_is_caught[c] (FR-010, SC-003)
- [x] T113 [GREEN] Implement: defect c (OrderCore.dispatch calls runner.launch again on an
      ALREADY_DISPATCHED refusal) turns the dispatch swarm red on launches —
      tests/support/defects.py (FR-010, SC-003) (pairs: T112)
- [x] T114 [VERIFY: attest] first timing measurement (SC-004)
      attest: Record in the PR description the wall time of `uv run pytest -q` and of `uv run pytest
        tests/journeys -q` on the 4-core environment. If the projection for the finished feature
        exceeds 120 s, stop and raise a spec amendment for Angel; never shrink the swarm sizes.
      evidence: attest at=2026-12-03T04:27:00Z — Angel, 2026-12-02 8:26 PM Pacific, replying to the timing measurements (full suite 26.9 s, tests/journeys 13 s, projection under 120 s): "That's good. Proceed"
- [x] T115 [SKIP-TDD: coverage-map data, no behaviour] add this layer's entries to the coverage map:
      the dispatch swarm, mixed swarm, observer, STORE_BUSY, kill-while-locked and defect c —
      tests/contract/test_journey_coverage.py (FR-014, SC-006)
- [x] T116 [VERIFY: check] PR 3 suite is green with no skips (SC-001)
      check: `uv run pytest -q`
      evidence: check exit=0 tree=d5ad3cc3fceeb8777f6e428d52419db3f4f0a8a6 log-sha256=d8cfd4af11623c0ffc6f4b9d50d540c9d3f9dc96e645ccc7af44db50bbfe620a at=2026-12-03T02:17:48Z

## PR 4: Tamper, unsafe paths, late handle

Depends on PR 1 only. Owns FR-008, 008b and defect e.

### FakeRunner options

- [x] T117 [RED] Write failing test: FakeRunner.launch_returns(handle) makes launch return that
      handle — tests/unit/test_fake_runner.py::test_launch_returns_configured_handle (FR-008b)
- [x] T118 [GREEN] Implement: FakeRunner.launch_returns(handle) makes launch return that handle —
      tests/fakes/runner.py (FR-008b) (pairs: T117)
- [x] T119 [RED] Write failing test: FakeRunner.hook runs synchronously inside launch, before it
      returns — tests/unit/test_fake_runner.py::test_hook_runs_inside_launch (FR-008b)
- [x] T120 [GREEN] Implement: FakeRunner.hook runs synchronously inside launch, before it returns —
      tests/fakes/runner.py (FR-008b) (pairs: T119)
- [x] T121 [SKIP-TDD: guard on existing default; passes on first run by design] FakeRunner.launch
      still returns {'order_id': order_id} when no handle is configured —
      tests/unit/test_fake_runner.py::test_default_launch_return_unchanged (FR-008b)

### Tamper, unsafe paths and late handle

- [x] T122 [SKIP-TDD: journey that plants the violation itself, so its expected result is its own red proof] outsider drops requests_sealed_no_update and edits one request field: dispatch is
      refused HASH_MISMATCH and the audit reports no violation —
      tests/journeys/test_tamper_journey.py::test_edited_request_is_refused (FR-008)
- [x] T123 [SKIP-TDD: journey that plants the violation itself, so its expected result is its own red proof] outsider inserts a dispatched event with the next free seq and no approval row: the
      audit reports exactly (id, approval_match), (id, unapproved_dispatches) and (id, replay) —
      tests/journeys/test_tamper_journey.py::test_planted_dispatch_event_is_reported (FR-008)
- [x] T124 [SKIP-TDD: journey that plants the violation itself, so its expected result is its own red proof] a symlinked store path is refused UNSAFE_STORE_PATH and nothing is written —
      tests/journeys/test_tamper_journey.py::test_symlinked_store_path_refused (FR-008)
- [x] T125 [SKIP-TDD: journey that plants the violation itself, so its expected result is its own red proof] a group-readable database file is refused UNSAFE_STORE_PATH and nothing is written
      — tests/journeys/test_tamper_journey.py::test_group_readable_db_refused (FR-008)
- [x] T126 [SKIP-TDD: journey over behaviour 001/002 already built; passes on first run by design; red proof: planted defect e (spec FR-010)] launch hook commits running with H1 through the
      store, the launch returns H2: one late_handle event keeping H1 in extra, order running with
      H2, clock advanced between commits; ends with assert_clean —
      tests/journeys/test_late_handle.py::test_late_handle_keeps_earlier_handle (FR-008b)

### Planted defect e

- [x] T127 [RED] Write failing test: defect e (SqliteStore._event_extra drops the earlier handle
      from a late_handle event) turns the late-handle journey red —
      tests/journeys/test_defect_sensitivity.py::test_defect_is_caught[e] (FR-010, SC-003)
- [x] T128 [GREEN] Implement: defect e (SqliteStore._event_extra drops the earlier handle from a
      late_handle event) turns the late-handle journey red — tests/support/defects.py (FR-010,
      SC-003) (pairs: T127)
- [x] T129 [SKIP-TDD: coverage-map data, no behaviour] add this layer's entries to the coverage map:
      tamper 1 and 2, both UNSAFE_STORE_PATH cases, the late-handle journey and defect e —
      tests/contract/test_journey_coverage.py (FR-014, SC-006)
- [x] T130 [VERIFY: check] PR 4 suite is green with no skips (SC-001)
      check: `uv run pytest -q`
      evidence: check exit=0 tree=46fea8dde947593c8be7f2a419be49233de98a3e log-sha256=eb958de591afb8d2e2af81c09a9a13a8d2c909b359166f7195fb60850a6fb0d1 at=2026-12-03T02:28:32Z

## PR 5: Tree check and timings

Depends on PR 1 only (adds its meta test to the sensitivity harness). Owns FR-011, SC-004, SC-005.

### Tree snapshot and check

- [ ] T131 [RED] Write failing test: tree snapshot ignores __pycache__, .venv and .pytest_cache and
      detects an added, changed or removed file —
      tests/unit/test_tree_snapshot.py::test_snapshot_detects_changes_and_ignores_caches (FR-011,
      SC-005)
- [x] T132 [GREEN] Implement: tree snapshot ignores __pycache__, .venv and .pytest_cache and detects
      an added, changed or removed file — tests/support/tree.py (FR-011, SC-005) (pairs: T131)
- [x] T133 [SKIP-TDD: red proof: tests/unit/test_tree_snapshot.py plants added, changed and removed files; passes on first run by design] a child run of the journeys (SF_NESTED=1, -p
      no:cacheprovider, --basetemp under the outer tmp_path) leaves the repository tree unchanged —
      tests/journeys/test_tree_unchanged.py::test_journeys_leave_tree_unchanged (FR-011, SC-005)

### Timings

- [x] T134 [SKIP-TDD: build config, no behaviour to test] Taskfile.yml: add task journeys:time that
      runs the whole suite three times and appends each run's exit status, duration and tree result
      to specs/003-order-workflow-integration/timings.md — Taskfile.yml (SC-004, SC-005)
- [x] T135 [VERIFY: check] three timed runs complete and write timings.md (SC-004, SC-005)
      check: `task journeys:time`
      evidence: check exit=0 tree=804bfe55197fb8d93cb301b1efa6755893391fdb log-sha256=cd9b1ce1e3aacdf96dd9161781835d5a0b618bfec25409d04772a3436b5102e3 at=2026-12-03T04:22:08Z
- [x] T136 [VERIFY: attest] timings.md shows each of the three runs under 120 s with exit status 0
      and a clean tree (SC-004, SC-005)
      attest: Open specs/003-order-workflow-integration/timings.md and confirm all three rows; if
        any is over 120 s, stop and raise a spec amendment.
      evidence: attest at=2026-12-03T04:27:00Z — Angel, 2026-12-02 8:26 PM Pacific, replying to the timings table (runs 1-3: exit 0, 39.6 s, 38.6 s, 38.3 s, tree clean): "That's good. Proceed"
- [x] T137 [VERIFY: check] coverage map is complete and every entry collects (SC-006)
      check: `uv run pytest tests/contract/test_journey_coverage.py -q`
      evidence: check exit=0 tree=3082310862c52dd747ad2728c9aac86ef1a1ef23 log-sha256=167b26d8001b918a87ef1dc64fdcd2456410d551d5fde787f84371284ef5f7cb at=2026-12-03T02:36:07Z
- [x] T138 [VERIFY: check] quickstart journeys-only command passes (SC-001)
      check: `uv run pytest tests/journeys -q`
      evidence: check exit=0 tree=89d5df928f8af36fb5c82cc11d063c3a0fbeeded log-sha256=db2d61baa5bfb3cec64b47c39188b1977062881976420afaa33a500e1aea1059 at=2026-12-03T02:36:32Z
- [x] T139 [VERIFY: check] full suite is green with no skips (SC-001)
      check: `uv run pytest -q`
      evidence: check exit=0 tree=b5911babdd68067a17eeff345c69573ea1054801 log-sha256=ba514de6668866f64960ee5b36b97827c8670d921ae42236408c214443a4f0ff at=2026-12-03T02:37:11Z
