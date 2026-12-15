# Tasks: Verification and Result Storage

**Input**: `specs/006-verification-results/` (spec.md, plan.md, research.md, data-model.md, contracts/core-operations.md, contracts/verifier-port.md, contracts/store-api.md, quickstart.md)

**Profile**: spec-kit-tdd, gh-stack, unit cadence. Five stacked PRs, bottom to top. Each layer is green and mergeable on its own (AGENTS.md).

**Tests**: `uv run pytest -q` after each layer; 0 skipped, 0 expected-to-fail. The fake runner (`tests/fakes/runner.py`), the `FakeVerifier` (`tests/fakes/verifier.py`), real temporary git repositories for the adapter, an injected clock and injectable limits; nothing in the default suite starts a real session. Every adapter test passes an explicit root under `tmp_path`, never `~/.software-factory`.

**Conventions**: paths are repository-relative. `src/` must not contain the words `tests/contract/test_store_seam.py` forbids (`reconcile`, `recovered`, `last_commit`, `write_request`, `order.lock`). `verification=` is passed to `commit` by keyword. No command output, environment value or path outside the checkout is stored, returned, logged or raised. Reason codes of checks are values of the `reason` column (data-model.md), not refusal codes. Real-git tests write `user.name` and `user.email` into a temporary `HOME/.gitconfig` and pass that `HOME`.

**Operations note**: merging PR 1 migrates a live store to version 2 before PR 4 uses it, so `data-model.md` is frozen before PR 1 merges, and a gateway built before PR 1 must be restarted.

---

## PR 1: Store schema v2 (`006-verification-results-1-store`)

**Goal**: three tables, triggers, a forward migration, the claim and verification-commit operations, reads, four questions and two audit checks. Nothing in the core calls them yet.

### Reason code and frozen schema

- [x] T001 [RED] Write failing test: `ReasonCode.VERIFY_IN_PROGRESS` exists and the exact reason-code set of `errors.py` equals the expected set including it — `tests/unit/test_errors.py::test_reason_code_set_includes_verify_in_progress` (FR-016)
- [x] T002 [GREEN] Add `VERIFY_IN_PROGRESS` to `ReasonCode` — `src/software_factory/errors.py` (FR-016) (pairs: T001)
- [x] T003 [SKIP-TDD: pure refactor, no new behaviour; the schema is asserted by T004-T005] Split `_schema()` into a frozen `_SCHEMA_V1` (today's statement list, unchanged) and an empty `_SCHEMA_V2`; a fresh store runs both, and `SCHEMA_VERSION` stays 1 until T005 — `src/software_factory/sqlite_store.py`

### Tables, constraints and triggers

- [x] T004 [RED] Write failing test: a fresh store has `user_version` 2 and the tables `verifications`, `verification_checks` and `verify_claims` with the columns, indexes and triggers of data-model.md (update the hard-coded table, index and trigger sets) — `tests/unit/test_store_open.py::test_schema_matches_data_model`; in the same step update the version assertions at `tests/unit/test_store_open.py` lines 60 and 284 and `tests/integration/test_store_open_race.py:21` to 2, and rewrite `test_newer_schema_refused_without_side_files` to build a version 3 file and expect `STORE_SCHEMA_UNSUPPORTED` with no `-wal` or `-shm` file (FR-010, FR-011; Story 2 scenario 4)
- [x] T005 [GREEN] Add `_SCHEMA_V2` (tables, `CHECK`s on `kind`, `outcome` and `reason` NULL if and only if `pass`, `head_sha` nullable, indexes) and set `SCHEMA_VERSION = 2` — `src/software_factory/sqlite_store.py` (FR-010) (pairs: T004)
- [x] T006 [RED] Write failing test (parametrized over update, delete and replace): a stored verification or check row cannot be changed or removed (`STORE_IMMUTABLE`), a check row cannot be inserted for an order that is not `running`, and a check row cannot be inserted whose verification row does not exist — `tests/unit/test_store_verification.py::test_results_are_immutable` (FR-010)
- [x] T007 [GREEN] Add the immutability triggers and `checks_only_while_running` — `src/software_factory/sqlite_store.py` (FR-010) (pairs: T006)
- [x] T008 [RED] Write failing test: an update that sets an order to `delivered` or `partial` is refused (`STORE_IMMUTABLE`) unless a verification with that outcome exists for it, and is accepted when it does — `tests/unit/test_store_verification.py::test_verdict_status_needs_a_matching_verification` (FR-015, SC-009)
- [x] T009 [GREEN] Add `orders_verdict_needs_verification`, and change the four call sites of `_tamper_status` in `tests/unit/test_book_audit.py` (lines 88-90, used at 116, 126, 307 and 324) to drop the trigger through `raw_db.drop_trigger` first; and make `tests/support/seed.py::seed_commit` insert a matching verification row when the event is `delivered` or `partial`, so the fixtures that reach those states through it (`tests/unit/test_seal.py::_non_draft_order`, `tests/unit/test_order_book.py::test_cancel_other_states_and_actor_refused`, and any other user found by running the suite) keep working — `src/software_factory/sqlite_store.py`, `tests/unit/test_book_audit.py`, `tests/support/seed.py` (FR-015) (pairs: T008)

### Forward migration

- [x] T010 [RED] Write failing test: a store built from `_SCHEMA_V1` with `user_version` 1 holding 1,000 orders in every status, with events, approvals, attempts and responses, opens at version 2 in under 5 s with every old row byte-equal and the new tables empty — `tests/integration/test_store_migration.py::test_v1_migrates_unchanged_in_time` (FR-011, SC-006)
- [x] T011 [GREEN] Run `_SCHEMA_V2` and set `user_version` 2 inside the one `BEGIN EXCLUSIVE` of `_ensure_ready` when it finds version 1 — `src/software_factory/sqlite_store.py` (FR-011) (pairs: T010)
- [x] T012 [RED] Write failing test: a kill at `migrate:before` leaves a version 1 store unchanged, at `migrate:after` a complete version 2 store; two concurrent openers of one v1 file migrate once; version 0 with tables and a missing application id stay `STORE_CORRUPT` — `tests/integration/test_store_migration.py::test_migration_faults_and_races` (FR-011)
- [x] T013 [GREEN] Add the `migrate:before` and `migrate:after` fault points and keep the other refusals — `src/software_factory/sqlite_store.py` (FR-011) (pairs: T012)

### Claim operations

- [x] T014 [RED] Write failing test: `claim_verification` inserts a claim for a `running` order with `run_finished` and no verification, and refuses with `INVALID_TRANSITION` for any other order and `ORDER_NOT_FOUND` for an unknown id — `tests/unit/test_store_verification.py::test_claim_requires_running_finished_unverified` (FR-001, FR-009)
- [x] T015 [GREEN] Add `claim_verification` and `read_claim` — `src/software_factory/sqlite_store.py` (FR-009) (pairs: T014)
- [x] T016 [RED] Write failing test: a second claim fails with `VERIFY_IN_PROGRESS` unless it passes `dead=True` for the row it read, and `dead=True` is ignored when the row's token changed since the read — `tests/unit/test_store_verification.py::test_claim_in_progress_and_takeover` (FR-009)
- [x] T017 [GREEN] Refuse a live claim, replace a dead one only when its token still matches — `src/software_factory/sqlite_store.py` (FR-009) (pairs: T016)
- [x] T018 [RED] Write failing test: `record_command_group` sets the group on the claim of its token and does nothing for another token; `release_claim` deletes only the claim of its token — `tests/unit/test_store_verification.py::test_claim_group_and_release_by_token` (FR-009)
- [x] T019 [GREEN] Add `record_command_group` and `release_claim` — `src/software_factory/sqlite_store.py` (FR-009) (pairs: T018)

### Verification commit

- [x] T020 [RED] Write failing test: `commit(..., verification=...)` writes the verification, every check, the status change, one event and the claim removal in one transaction, and a kill at every write point leaves the old state or the whole new one — `tests/unit/test_store_verification.py::test_verification_commit_is_atomic` (FR-008, FR-010, SC-003)
- [x] T021 [GREEN] Add keyword-only `verification=` to `commit` — `src/software_factory/sqlite_store.py` (FR-008) (pairs: T020)
- [x] T022 [RED] Write failing test (parametrized): `commit` refuses with `STORE_IMMUTABLE` an event that is not `delivered` or `partial`, or a status change other than `running -> delivered|partial`, and raises `StoreConflict` on a stale version, a claim token that no longer holds the claim, and an existing verification — `tests/unit/test_store_verification.py::test_verification_commit_refusals_and_fence` (FR-008, FR-009)
- [x] T023 [GREEN] Add the event and status check, delete the claim `WHERE token` requiring one row, and raise `StoreConflict` otherwise — `src/software_factory/sqlite_store.py` (FR-009) (pairs: T022)

### Reads and questions

- [x] T024 [RED] Write failing test: `read_verification` returns the verification and its checks in `seq` order, `None` for an unverified order and `ORDER_NOT_FOUND` for an unknown id — `tests/unit/test_store_verification.py::test_read_verification` (FR-012)
- [x] T025 [GREEN] Add `read_verification` — `src/software_factory/sqlite_store.py` (FR-012) (pairs: T024)
- [x] T026 [RED] Write failing test: `count_by_verification_outcome` and `failed_checks_by_kind_reason` return exact counts over three seeded verifications (two `delivered`, one `partial`), both outcomes always present, the second sorted and counting only `fail` and `not_evaluated` — `tests/unit/test_store_verification.py::test_outcome_and_failed_check_questions` (FR-013, SC-009)
- [x] T027 [GREEN] Add the two counting questions — `src/software_factory/sqlite_store.py` (FR-013) (pairs: T026)
- [x] T028 [RED] Write failing test: `delivered_without_clean_verification` lists a `delivered` order with no verification or with any `fail` or `not_evaluated` check, and `verification_hash_mismatches` lists a verification whose `request_hash` differs from the order's request; both are empty on a clean store (seed the bad rows through `tests/support/raw_db.py` with the triggers dropped) — `tests/unit/test_store_verification.py::test_audit_questions_find_bad_rows` (FR-013, SC-009)
- [x] T029 [GREEN] Add the two audit questions — `src/software_factory/sqlite_store.py` (FR-013) (pairs: T028)

### Audit checks

- [x] T030 [RED] Write failing test: the two audit questions are part of `CHECKS` in `tests/support/audit.py` and run on every journey; a seeded `delivered` order with no verification is reported; `test_status_must_equal_last_event_to_status` and `test_audit_output_has_no_runner_text` in the same file also expect the new `delivered_without_clean_verification` finding, with no other change to them — `tests/unit/test_book_audit.py::test_audit_flags_delivered_without_verification` (SC-009)
- [x] T031 [GREEN] Add the two checks to the audit — `tests/support/audit.py` (SC-009) (pairs: T030)
- [x] T032 [VERIFY: check] PR 1 suite is green with 0 skipped (FR-010, FR-011, SC-006)
      check: `uv run pytest -q`
      evidence: check exit=0 tree=4cf6e58b204c326d0b729ee286bc45cb71403ed4 log-sha256=252c0c41d4a2715a63c4e792515e41d063ff2c9fd650f2ddea8695a9fb5347ec at=2026-12-10T06:16:44Z

---

## PR 2: Port, fake and decision (`006-verification-results-2-checks`)

**Goal**: the `Verifier` port types, a fake, and the pure decision `evaluate` with every reason code and the precedence table. Nothing calls it yet.

### Port and fake

- [x] T033 [RED] Write failing test: `Verifier`, `CommandResult` and `VerifyLimits` (defaults 600, 3600, 4000) are importable from `software_factory.verifier`; `FakeVerifier` answers every port method from a table, logs each call durably, counts its own calls (`run_commands`, `stop_group`), can block in `run_commands` until a gate opens, and simulates holders — `tests/unit/test_fake_verifier.py::test_fake_verifier_is_scriptable_and_counts` (FR-005a, FR-017)
- [x] T034 [GREEN] Add the port types and the fake — `src/software_factory/verifier.py`, `tests/fakes/verifier.py` (FR-005a) (pairs: T033)

### Decision skeleton and properties

- [x] T035 [RED] Write failing test (seeded sweep, at least 200 generated predicate and fake-repository-fact combinations): rows come in the order `branch`, `commits`, each `verify`, each `task`, `report`, `pr` with `seq` from 1; the row count equals 1 + 1 + the verify entries (1 if not a list) + the task ids (1 if not a list) + 1 + 1; `reason` is NULL exactly when `outcome` is `pass`; no order is `delivered` with a `fail` or `not_evaluated` row; `skipped` does not block delivery — `tests/unit/test_verification_checks.py::test_seeded_sweep_properties` (FR-003, FR-004, SC-001, SC-002)
- [x] T036 [GREEN] Add `evaluate(predicate, branch, repo, base_sha, verifier, budget)` with row ordering, `seq`, the delivered rule and each kind's check as a conservative stub returning `fail` `check_error`, which the GREEN of that kind (branch to pr) replaces — `src/software_factory/verification_checks.py` (FR-004) (pairs: T035)

### Branch and commits

- [x] T037 [RED] Write failing test (parametrized): `branch` is `pass` when the collected branch equals the predicate's and resolves to a commit, `fail` `branch_mismatch` when they differ, `fail` `branch_missing` when it does not resolve (then every later row except `pr` is `not_evaluated` `branch_failed` and `head_sha` is `None`) — `tests/unit/test_verification_checks.py::test_branch_check` (FR-004)
- [x] T038 [GREEN] Implement the `branch` check and the head fact — `src/software_factory/verification_checks.py` (FR-004) (pairs: T037)
- [x] T039 [RED] Write failing test (parametrized): `commits` passes at exactly the minimum and above, passes with minimum 0, fails `too_few_commits` with `found` and `needed` stored, fails `base_not_ancestor` with no counts — `tests/unit/test_verification_checks.py::test_commits_check` (FR-004; S3 rationale)
- [x] T040 [GREEN] Implement the `commits` check — `src/software_factory/verification_checks.py` (FR-004) (pairs: T039)

### Verify commands

- [x] T041 [RED] Write failing test (parametrized): a command's exit code equal to `expect` passes, a different one is `fail` `wrong_exit_code` with the code stored, a returned `timed_out` and `not_started` give those reasons, and `duration_ms` is stored for each — `tests/unit/test_verification_checks.py::test_verify_command_outcomes` (FR-004)
- [x] T042 [GREEN] Implement the `verify` rows from `run_commands` results — `src/software_factory/verification_checks.py` (FR-004) (pairs: T041)
- [x] T043 [RED] Write failing test: when `branch` or `commits` fails no command is run (0 `run_commands` calls on the fake) and every valid `verify` row is `not_evaluated` with `branch_failed` or `commits_failed` — `tests/unit/test_verification_checks.py::test_no_command_runs_after_branch_or_commits_failure` (FR-004, FR-005)
- [x] T044 [GREEN] Skip the command run and mark the rows — `src/software_factory/verification_checks.py` (FR-005) (pairs: T043)
- [x] T045 [RED] Write failing test: when `run_commands` raises, `evaluate` lets the exception propagate and builds no rows, so the core can refuse `OUTPUTS_UNAVAILABLE`; a command that cannot start is a returned `not_started`, not a raise — `tests/unit/test_verification_checks.py::test_checkout_failure_propagates` (FR-004, FR-005)
- [x] T046 [GREEN] Do not catch setup failures from `run_commands` — `src/software_factory/verification_checks.py` (FR-005) (pairs: T045)

### Tasks, report and PR

- [x] T047 [RED] Write failing test (parametrized): a bare id reads `tasks.md` at the head and `<path>:T012` reads that file; a checked line (`- [x]` or `- [X]`, the id as a whole token) passes, an unchecked one is `task_unchecked`, a missing id is `task_absent`, a missing file is `task_file_absent`, an id on several lines passes only if every line is checked, `T1` does not match `T12`, and a `<path>:T12` id with an absolute path or a `..` component is `fail` `unsafe_path` — `tests/unit/test_verification_checks.py::test_task_check` (FR-004)
- [x] T048 [GREEN] Implement the `task` rows — `src/software_factory/verification_checks.py` (FR-004) (pairs: T047)
- [x] T049 [RED] Write failing test (parametrized): an absolute path, a `..` component, a NUL, a symlink and a directory at `tasks.md` or `report_path` are `fail` `unsafe_path` and are never read; a missing report is `report_missing`, an empty one `report_empty`, a regular non-empty one `pass` — `tests/unit/test_verification_checks.py::test_report_and_unsafe_paths` (FR-004; Edge Cases)
- [x] T050 [GREEN] Implement the `report` row and the path rule shared with `task` — `src/software_factory/verification_checks.py` (FR-004) (pairs: T049)
- [x] T051 [RED] Write failing test: `pr: optional` is `skipped` `pr_optional` and does not block delivery; `pr: required` is `not_evaluated` `no_git_host` and makes the order `partial` — `tests/unit/test_verification_checks.py::test_pr_check` (FR-004)
- [x] T052 [GREEN] Implement the `pr` row and the outcome rule — `src/software_factory/verification_checks.py` (FR-004) (pairs: T051)

### Invalid predicates, precedence and errors

- [x] T053 [RED] Write failing test (parametrized, one case per field): a missing `branch`; `min_commits_past_base` missing, negative, `True` or `1.5`; `pr` outside `required` and `optional`; an empty or missing `report_path`; an empty `cmd`, a non-string `cmd` and an unbalanced quote; an `expect` that is not an integer string; an empty task id; a non-list `verify` or `tasks` (one row, `ref` null) and a duplicate task id (one row per occurrence) each give `fail` `invalid_predicate` on their own row, never an exception, and the order is `partial`; an empty `verify` or `tasks` list stores no row of that kind — `tests/unit/test_verification_checks.py::test_invalid_predicate_parts` (FR-004)
- [x] T054 [GREEN] Implement the invalid-predicate rules before each check — `src/software_factory/verification_checks.py` (FR-004) (pairs: T053)
- [x] T055 [RED] Write failing test: every cell of the precedence table in data-model.md (rows `commits`, `verify` valid and invalid, `task` valid and invalid, `report` valid and invalid, `pr`; columns branch failed, commits failed, neither) gives its stored outcome and reason; the test reads the table from the document so the two cannot drift — `tests/unit/test_verification_checks.py::test_precedence_table` (FR-003, FR-004)
- [x] T056 [GREEN] Apply the precedence rules — `src/software_factory/verification_checks.py` (FR-004) (pairs: T055)
- [x] T057 [SKIP-TDD: guard over behaviour the earlier pairs built; each already catches a read error on its own row] Write guard test (passes on arrival by design): a git read that raises is that row's `fail` `check_error`, valid for every kind, and later rows are still evaluated; a file over 1 MiB is `check_error` — `tests/unit/test_verification_checks.py::test_read_errors_are_check_error` (FR-003, FR-004)
- [x] T058 [SKIP-TDD: already built by T038-T052; closed with no code change] Catch read errors per row — `src/software_factory/verification_checks.py` (FR-003)
- [x] T059 [SKIP-TDD: guard over behaviour the earlier pairs built; each kind removes its own stub in its GREEN] Write guard test (passes on arrival by design): every reason code in the closed set of data-model.md is produced by at least one case of this file and no other value is ever stored — `tests/unit/test_verification_checks.py::test_every_reason_code_is_reachable` (FR-004, SC-002)
- [x] T060 [VERIFY: check] PR 2 suite is green with 0 skipped (FR-017)
      check: `uv run pytest -q`
      evidence: check exit=0 tree=bf8a479b2ee752c2b01e2b81535957a61d8910e8 log-sha256=49cadfb8afe18b9f6cdb7d463e5e30f279addf9800ee7ef6b4fce6745d32b0a7 at=2026-12-10T19:21:46Z

---

## PR 3: Local git adapter (`006-verification-results-3-local-git`)

**Goal**: the only `Verifier` adapter: git facts, the throwaway shared clone, bounded commands, process liveness, cleanup. Nothing in the core calls it yet, apart from the move of the pid read out of `core.py` (the plan's file map is amended to match).

### Process identity

- [x] T061 [RED] Write failing test: `process_identity.start_time(pid)` returns the integer start ticks from `/proc` where available and, with `/proc` absent (monkeypatched), the `ps -o lstart=` text read with `LC_ALL=C` and `TZ=UTC`; it returns `None` for a dead pid; `core._pid_start` is gone from `core.py` — `tests/unit/test_process_identity.py::test_start_time_reads` (FR-009)
- [x] T062 [GREEN] Move the pid and start-time read into a shared module and import it from `core.py` — `src/software_factory/process_identity.py`, `src/software_factory/core.py` (FR-009) (pairs: T061)

### Git facts on real repositories

- [x] T063 [RED] Write failing test: `head` returns the 40-hex tip of `refs/heads/<branch>` and `None` for an unknown branch; `is_ancestor` and `count_commits` are right for a linear history, a diverged base (not an ancestor) and equal base and head — `tests/integration/test_local_git_verifier.py::test_head_ancestry_and_counts` (FR-004)
- [x] T064 [GREEN] Implement the adapter's git helper (list argv, no shell, environment `PATH` `HOME` `USER`, a timeout on every call) and the three methods — `src/software_factory/verifiers/__init__.py`, `src/software_factory/verifiers/local_git.py` (FR-004) (pairs: T063)
- [x] T065 [RED] Write failing test: `file_kind` is `file` for a regular blob, `absent` for a missing path, `unsafe` for a symlink, a directory, an absolute path, a `..` component and a NUL; `read_file` returns the text and raises for a file over 1 MiB — `tests/integration/test_local_git_verifier.py::test_file_facts_never_follow_links` (FR-004; Edge Cases)
- [x] T066 [GREEN] Implement `file_kind`, `file_size` and `read_file` with `ls-tree` and `cat-file` — `src/software_factory/verifiers/local_git.py` (FR-004) (pairs: T065)
- [x] T067 [RED] Write failing test: a repository whose configuration defines `core.hooksPath`, a `hook.<name>.*` command and a `post-checkout` hook sees none run during any adapter call, and a git call that exceeds its injected timeout raises — `tests/integration/test_local_git_verifier.py::test_hooks_off_and_timeouts` (FR-006, FR-007)
- [x] T068 [GREEN] Run every git call with hooks disabled (`_hooks_off` approach), `core.fsmonitor=false`, `GIT_TERMINAL_PROMPT=0`, `GIT_CONFIG_NOSYSTEM=1` — `src/software_factory/verifiers/local_git.py` (FR-006) (pairs: T067)

### Throwaway checkout and commands

- [x] T069 [RED] Write failing test: `run_commands` makes `<root>/<order_id>/<token>` as a shared clone detached at exactly `head`, runs every argv with the checkout as working directory, and removes the directory and an empty `<order_id>` parent on success, on a timeout and on an exception — `tests/integration/test_local_git_verifier.py::test_checkout_is_exact_and_always_removed` (FR-005, SC-005)
- [x] T070 [GREEN] Implement the clone, detach, run loop and removal in a `finally`, with a swallowed removal failure — `src/software_factory/verifiers/local_git.py` (FR-005) (pairs: T069)
- [x] T071 [RED] Write failing test: a clone that cannot be made (unwritable root, missing repo) raises and leaves no directory; a removal failure after the results exist is swallowed and the results are returned — `tests/integration/test_local_git_verifier.py::test_setup_failure_raises_and_cleanup_failure_is_swallowed` (FR-005)
- [x] T072 [GREEN] Separate setup failures from removal failures — `src/software_factory/verifiers/local_git.py` (FR-005) (pairs: T071)
- [x] T073 [RED] Write failing test: the command sees exactly `PATH` (absolute entries only), `HOME` and `USER`, no stdin; a unique marker written to stdout or stderr appears in no return value, file under the root, log or exception; exit codes (0, 3, a signal as negative) and `FileNotFoundError` as `not_started` are returned — `tests/integration/test_local_git_verifier.py::test_environment_output_and_exit_codes` (FR-005, FR-007, SC-005)
- [x] T074 [GREEN] Start each command with `Popen(argv, cwd, env, DEVNULL streams, start_new_session=True, shell=False)` — `src/software_factory/verifiers/local_git.py` (FR-005, FR-007) (pairs: T073)
- [x] T075 [RED] Write failing test: a command that never exits is stopped at the injected per-command limit with its children, a command that exits 0 leaving a background child has the child killed, and the total bound (`seconds_left` counted on an injected wall clock, one jump past the limit with a command running) stops the running command and returns the rest `timed_out` with duration 0 — `tests/integration/test_local_git_verifier.py::test_time_bounds_and_group_kill` (FR-006, SC-005)
- [x] T076 [GREEN] Wait in 0.25 s slices against the injected wall clock and `killpg` after every command — `src/software_factory/verifiers/local_git.py` (FR-006) (pairs: T075)
- [x] T077 [RED] Write failing test: `on_group(pgid, started_at)` is called before each wait with the group of the running command; a command that runs `git branch x`, `git tag y` and `git config a b` inside the checkout leaves the source repository's refs, tags and configuration identical, and two runs add no commit to the order's branch — `tests/integration/test_local_git_verifier.py::test_group_callback_and_source_repo_untouched` (FR-002, FR-005)
- [x] T078 [GREEN] Call `on_group` before the wait — `src/software_factory/verifiers/local_git.py` (FR-005) (pairs: T077)

### Liveness, stop and cleanup

- [x] T079 [RED] Write failing test (real processes): `holder_alive` is true for a live pid with its start time, false for a dead pid or a live pid with another start time, and true when the start time is unreadable; `stop_group` kills the group only when its start time is readable and matches, leaves a sibling process of the caller's own group alive, and never signals a group whose start time is unreadable — `tests/integration/test_local_git_verifier.py::test_holder_liveness_and_stop_group` (FR-009)
- [x] T080 [GREEN] Implement `holder_alive` and `stop_group` on `process_identity` — `src/software_factory/verifiers/local_git.py` (FR-009) (pairs: T079)
- [x] T081 [RED] Write failing test: `clean(order_id)` removes that order's leftover directories and those of orders with no live claim, plus empty parents; a root that is a symlink, not owned or not mode 0700 is refused; a symlink planted inside a leftover directory is not followed on removal — `tests/integration/test_local_git_verifier.py::test_clean_and_root_safety` (FR-005, FR-007)
- [x] T082 [GREEN] Open the root with `safe_paths` semantics, sweep leftovers and remove without following links — `src/software_factory/verifiers/local_git.py` (FR-005) (pairs: T081)

### Real-repository sweep

- [x] T083 [SKIP-TDD: guard over behaviour the earlier pairs built; it already holds] Write guard test (passes on arrival by design): (seeded, small) generated repositories (linear, diverged, no commit past base, symlinked and empty report, task file states) give the same rows through `local_git` as through `FakeVerifier` loaded with the same facts — `tests/integration/test_local_git_verifier.py::test_real_and_fake_agree_on_generated_repositories` (SC-001, SC-002)
- [x] T084 [SKIP-TDD: the sweep passes; closed with no code change] If the sweep is red, fix the disagreement it names in the adapter or the fake; if green, record no change — `src/software_factory/verifiers/local_git.py`, `tests/fakes/verifier.py` (SC-001)
### No push remote in the checkout

- [x] T127 [RED] Write failing test (real repository): inside a verify command the checkout lists no remote, `git push` and `git push origin` fail, and the source repository's branches and tags are unchanged — `tests/integration/test_local_git_verifier.py::test_checkout_has_no_push_remote` (FR-002)
- [x] T128 [GREEN] Remove the shared clone's `origin` remote before any verify command runs — `src/software_factory/verifiers/local_git.py` (FR-002) (pairs: T127)

### PR 3 check

- [x] T085 [VERIFY: check] PR 3 suite is green with 0 skipped (FR-017)
      check: `uv run pytest -q`
      evidence: check exit=0 tree=01b03875103de66c2bd14f2a3d52da508b6cb6eb log-sha256=3c44a00b3fe72934ed154da0b0e6b62a02003572c20c94f4a417b2728c59c5be at=2026-12-10T23:49:58Z

---

## PR 4: verify_order, get_verification and teardown (`006-verification-results-4-verify`)

**Goal**: the core operations, the claim protocol, the teardown amendment and the 005 acceptance-test fix.

### Refusals and wiring

- [x] T125 [RED] Write failing test: the `ALLOWED` table of `tests/unit/test_actors.py` gains `verify_order` (`core`, `operator`) and `get_verification` (`core`, `operator`, `model`), so its table-driven actor tests cover them — `tests/unit/test_actors.py::test_actor_table_and_invalid_actor` (FR-001, FR-015, FR-016)
- [x] T126 [GREEN] Add the `ALLOWED_ACTORS` rows `verify_order` and `get_verification` — `src/software_factory/lifecycle.py` (FR-001) (pairs: T125)
- [x] T086 [RED] Write failing test (parametrized): `verify_order` refuses `INVALID_ACTOR` for `model`, `None` and an unknown string, `ORDER_NOT_FOUND` for an unknown id, `INVALID_TRANSITION` for `draft`, `sealed`, `launching`, `running` without `run_finished`, `failed`, `cancelled` and `closed`, and `OUTPUTS_UNAVAILABLE` with no verifier configured; each makes 0 `collect` calls, runs 0 commands and stores nothing — `tests/integration/test_verify_order.py::test_refusals_store_nothing` (FR-001, FR-015, FR-016)
- [x] T087 [GREEN] Add the `Verification` mixin with the checks of FR-001, the optional `verifier=None` and `verify_limits=None` keywords on `OrderCore` — `src/software_factory/verification.py`, `src/software_factory/core.py` (FR-001) (pairs: T086)

### The verdict

- [x] T088 [RED] Write failing test: on `FakeVerifier`, an order meeting 1 verify entry, task ids `T1` and `T2`, a report and `pr: optional` is `delivered` with 7 stored rows, one `delivered` event (`reason` NULL, actor as called), the `head_sha` of the branch tip after `collect`, and one `collect` call; a failing verify command gives `partial` with every other row still evaluated, and too few commits runs no command; a branch that does not resolve stores `head_sha` NULL end to end; a command that prints a unique marker leaves it in no stored row, result, event or exception text — `tests/integration/test_verify_order.py::test_story_one_scenarios` (FR-002, FR-008; Story 1 scenarios 1-3, SC-001)
- [x] T089 [GREEN] Implement the verify flow: take a plain claim (no fence token yet), hash check, `collect`, `evaluate`, one `commit(verification=...)`, release the claim on refusal — `src/software_factory/verification.py` (FR-002, FR-008) (pairs: T088)
- [x] T090 [RED] Write failing test: a second `verify_order` on a verified order returns the stored result with 0 runner calls, 0 commands and no new event; an order cancelled while verifying (gate in `run_commands`) writes nothing, returns its status with no verification and releases the claim — `tests/integration/test_verify_order.py::test_repeat_and_cancel_race` (FR-001, FR-008; Story 3 scenario 1)
- [x] T091 [GREEN] Return the stored verification first and re-read after `StoreConflict` — `src/software_factory/verification.py` (FR-001, FR-008) (pairs: T090)
- [x] T092 [RED] Write failing test: a stored request that no longer matches its hash gives `HASH_MISMATCH` with 0 `collect` calls and the claim released; `collect` raising, `checkout is None` and `run_commands` raising each give `OUTPUTS_UNAVAILABLE`, store nothing, release the claim and let a later call succeed — `tests/integration/test_verify_order.py::test_hash_and_outputs_refusals_release_the_claim` (FR-001, FR-005; Story 3 scenarios 3-4)
- [x] T093 [GREEN] Release the claim on every refusal after it is taken — `src/software_factory/verification.py` (FR-001) (pairs: T092)

### Claims, concurrency and crashes

- [x] T094 [RED] Write failing test: while a verification holds a live claim, a second caller gets `VERIFY_IN_PROGRESS`, makes 0 `collect` calls and runs no command, and the first completes; two threads started together end with 1 verification, 1 set of checks and 1 status event, the loser getting the stored result or `VERIFY_IN_PROGRESS`, repeated 50 times — `tests/integration/test_verify_concurrency.py::test_one_verification_under_concurrent_callers` (FR-009, SC-004; Story 3 scenarios 2 and 5)
- [x] T095 [GREEN] Add the per-call token fence, record `command_pgid` through `on_group`, and sweep with `clean` on every claim (the plain claim of the previous GREEN already refuses a second live caller, so this RED fails only on the token, group and sweep assertions) — `src/software_factory/verification.py` (FR-009) (pairs: T094)
- [x] T096 [RED] Write failing test (subprocess holders, using the existing helpers of `tests/support/procs_kill.py`; any new holder script lives in the test file): a claim whose holder process is gone is taken over and the order is verified; a live holder under 4000 s keeps the claim; a live holder past 4000 s has its recorded command group stopped (a sibling in its own group survives), is taken over, and its later commit fails the token fence with no error and no second verdict; an unreadable start time is never signalled; two threads of one process do not mistake each other as dead — `tests/integration/test_verify_concurrency.py::test_takeover_rules` (FR-009)
- [x] T097 [GREEN] Decide `dead` before the transaction (`holder_alive`, the age rule, `stop_group`, `clean`) and pass it with the row's token — `src/software_factory/verification.py` (FR-009) (pairs: T096)
- [x] T098 [RED] Write failing test: a process killed at every write point of the verify commit leaves, on reopening, either a `running` order with no verification (and at most one dead claim) or a verification, all its checks and a `delivered` or `partial` order, and the next call completes it — `tests/integration/test_verify_concurrency.py::test_kill_at_every_write_point` (FR-008, SC-003)
- [x] T099 [GREEN] If the test is red, add the fault points it needs around the verify commit; if the store's existing `fault=` hook already makes it pass, this GREEN is a no-op and is recorded as such — `src/software_factory/verification.py`, `src/software_factory/sqlite_store.py` (FR-008) (pairs: T098)

### Reads

- [x] T100 [RED] Write failing test: `get_verification` returns exactly the fixed fields (outcome, `head_sha`, times, and per check `seq`, `kind`, `ref`, `outcome`, `reason`, `exit_code`, `duration_ms`, `found`, `needed`) with no hash-derived field, `{verification: None}` for an unverified order, `ORDER_NOT_FOUND` for an unknown id and `INVALID_ACTOR` for another actor; `verify_order` returns the same shape — `tests/integration/test_verify_order.py::test_get_verification_fixed_fields` (FR-012)
- [x] T101 [GREEN] Implement `get_verification` and the result builder — `src/software_factory/verification.py` (FR-012) (pairs: T100)

### Limits

- [x] T102 [RED] Write failing test: `OrderCore(verify_limits=...)` bounds the whole verify from claim to commit on its injected clock (including `collect` and the checkout), passes the seconds left to the verifier, and `verify_order` returns within the injected limit with a gated hanging command on `FakeVerifier` and one hang through `local_git` — `tests/integration/test_verify_order.py::test_limits_are_injected_and_bound_the_whole_verify` (FR-006, SC-005)
- [x] T103 [GREEN] Plumb the limits and the remaining-time budget from the core to the port — `src/software_factory/verification.py` (FR-006) (pairs: T102)

### End to end on a real repository

- [x] T104 [SKIP-TDD: guard over behaviour the earlier pairs built; it already holds] Write guard test (passes on arrival by design): with the stand-in runner, `local_git` and a temporary repository, Story 1 scenarios 1 to 4 end as stated, including the S3 replay (failing-test-only commit is `partial`, failing test plus its fix is `delivered`), the branch ref and tags are identical before and after, and a retry after `OUTPUTS_UNAVAILABLE` adds no commit — `tests/integration/test_verify_real_git.py::test_story_one_on_a_real_repository` (FR-002, FR-005, SC-001)
- [x] T105 [SKIP-TDD: fix only if the T104 guard is red; if green, record no change] If the end-to-end run is red, fix the wiring defect it names; if green, record no change — `src/software_factory/verification.py`, `src/software_factory/verifiers/local_git.py` (FR-002)
- [x] T106 [SKIP-TDD: test-only wiring, no production code; the sweep and seam guard are themselves the tests] `verify_order` joins the refusal sweep (every refusal code in order, no event written) and the seam guard allows the new store operations (`claim_verification`, `release_claim`, `read_verification`, `read_claim`, `record_command_group`; plan.md lists three and is amended) — `tests/integration/test_refusal_sweep.py`, `tests/contract/test_store_seam.py` (FR-001, FR-017)

### Teardown amendment

- [x] T107 [RED] Write failing test: `teardown_order` on a `delivered` or `partial` order with a handle calls `release` only (never `cancel`) and records one `released` with the same from and to status, a second call is a no-op, a failing `release` records `teardown_incomplete` and a retry succeeds; on a `running` order, finished or not and verified or not, it refuses `INVALID_TRANSITION` with 0 runner calls and 0 events — `tests/integration/test_cancel_teardown.py::test_teardown_of_a_verified_order_and_refusal_of_a_running_one`; in the same step rewrite `test_teardown_of_a_finished_run` (line 300) around a verified `delivered` order, add the finished-unverified `running` case to `test_teardown_refusals`, and fix any journey that tears down a finished `running` order (FR-014; Story 3 scenario 3)
- [x] T108 [GREEN] Accept `delivered` and `partial`, refuse `running`, and remove the finished-run branch — `src/software_factory/run_control.py` (FR-014) (pairs: T107)
- [x] T109 [RED] Write failing test: `acceptance/test_claude_local_observe_real.py` calls `verify_order` before `teardown_order` and no longer asserts a finished order is `running` after teardown (static check of the source, since the paid test cannot run) — `tests/contract/test_acceptance_excluded.py::test_observe_acceptance_verifies_before_teardown` (FR-014)
- [x] T110 [GREEN] Verify the finished order before `teardown_order` (line 137 asserted `== "running"`) and assert the branch commit survives the verified teardown — `acceptance/test_claude_local_observe_real.py`, `acceptance/teardown.py` if it needs the same (FR-014) (pairs: T109)
- [x] T111 [VERIFY: check] PR 4 suite is green with 0 skipped (FR-017)
      check: `uv run pytest -q`
      evidence: check exit=0 tree=6f55c64766f55347f8ece5792a4abb6f6e2ef883 log-sha256=0061928a6245db993cb2a9ef11f4d3602b326687174f7e8672bb03fb7256c94b at=2026-12-11T03:51:56Z

---

## PR 5: Acceptance and success criteria (`006-verification-results-5-acceptance`)

**Goal**: US4. One opt-in, confirmation-gated paid run shows one order verified `delivered` and one `partial`. Merge waits for the two attest tasks (the paid run and the quickstart), which need Angel.

- [ ] T112 [RED] Write failing test: the wrapper accepts `SF_ACCEPTANCE_TARGET=verify`, runs `acceptance/test_verify_real.py` and appends to `specs/006-verification-results/acceptance-runs.md`, keeps the opt-in and typed `yes` rules, and the unknown-target message lists `verify` — `tests/unit/test_acceptance_wrapper.py::test_verify_target_selects_test_and_runs_file` (FR-018)
- [ ] T113 [GREEN] Add the `verify` target — `scripts/acceptance_claude_local.py` (FR-018) (pairs: T112)
- [ ] T114 [RED] Write failing test: `acceptance/test_verify_real.py` defines `test_real_verify_delivered_and_partial` and is not in the default collection — `tests/contract/test_acceptance_excluded.py::test_verify_acceptance_exists_and_is_excluded` (FR-018)
- [ ] T115 [GREEN] Implement the real-CLI test with `claude-haiku-5-5`: order 1 is told to write one file and a report and meets its predicate, order 2 is given a predicate it cannot meet; each is observed to `finished`, verified, its stored checks compared with `git` on the kept checkout, then torn down; assert no throwaway directory is left under the verification root and no session remains, then run the teardown helper; fail when the CLI is missing or logged out; dispatches without a prompt per order, justified against constitution II in the plan — `acceptance/test_verify_real.py` (FR-018) (pairs: T114)
- [ ] T116 [SKIP-TDD: Taskfile wiring and an empty result file; the logic is tested by T112-T113] Add `task acceptance:verify` and create the runs file with its header — `Taskfile.yml`, `specs/006-verification-results/acceptance-runs.md`
- [ ] T117 [SKIP-TDD: Taskfile and ignore-list wiring for a timing measurement, no product behaviour] Add `verification:time` (as `observation:time`, with its own baseline and run arguments that ignore the 006 test files and deselect their node ids; three full runs; fail on a skip, a failure or 60 s or more added) writing `specs/006-verification-results/timings.md`, and list that file in `.gitignore` as 003's to 005's are — `Taskfile.yml`, `.gitignore`
- [ ] T118 [RED] Write failing test: `006/SC-001` to `006/SC-009` are mapped to the artifacts `plan.md` names and every listed node id is collected, `acceptance-runs.md` exists with its header only (the pass line comes with the paid-run attest task) and `timings.md` is not required, as for 004 and 005, because it is git-ignored — `tests/contract/test_sc_coverage.py::test_every_006_success_criterion_has_named_tests` (SC-001 to SC-009)
- [ ] T119 [GREEN] Add `SC_COVERAGE_006` — `tests/contract/test_sc_coverage.py` (SC-001) (pairs: T118)
- [ ] T120 [VERIFY: check] Three timed runs pass with 0 skipped and 006 adds under 60 s (SC-008)
      check: `task verification:time`
- [ ] T121 [VERIFY: attest] One real paid acceptance run passes (SC-007, FR-018)
      attest: Angel runs `SF_ACCEPTANCE=1 task acceptance:verify`, types `yes`, and the checked-in `acceptance-runs.md` gains one `pass` line with token usage, one `delivered` and one `partial` order matching `git`, and 0 sessions, checkouts and throwaway directories left.
- [ ] T122 [VERIFY: attest] The quickstart works as written (US4; FR-012, FR-014)
      attest: Angel follows `specs/006-verification-results/quickstart.md`, including verifying an order by hand and the teardown, and notes any step that fails; the file is corrected in the same PR.
- [ ] T123 [VERIFY: check] The 004 and 005 timing gates still pass (SC-008)
      check: `task observation:time`
- [ ] T124 [VERIFY: check] PR 5 suite is green with 0 skipped (FR-017, SC-008)
      check: `uv run pytest -q`

---

## Dependencies

- PR 1 < PR 2 < PR 3 < PR 4 < PR 5 (each depends on the one below). PR 2 needs only PR 1's `VERIFY_IN_PROGRESS`; PR 3 needs PR 2's port types; PR 4 needs all three.
- T003 precedes T004-T005; T035-T036 precede T037-T062 (the skeleton the later pairs replace stub by stub).
- Inside each `###` slice, a `[RED]` precedes its `[GREEN]`; slices of a PR run top to bottom.
- Parallel opportunity: none that matters; each slice writes one or two source files and the unit cadence runs them in order.

## Implementation Strategy

MVP is PR 1 to PR 4: a finished run can be verified, the verdict is stored with its evidence, and a verified order can be torn down. PR 5 adds the paid real-CLI proof and the success-criterion map. Merging PR 1 migrates a live store, so freeze `data-model.md` first and restart any older gateway.
