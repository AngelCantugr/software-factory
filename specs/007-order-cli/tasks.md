# Tasks: Order CLI, Runner Hardening and Transcript Capture

**Input**: `specs/007-order-cli/` (spec.md, plan.md, research.md, data-model.md, contracts/cli.md, contracts/runner-hardening.md, contracts/transcripts.md, quickstart.md)

**Profile**: spec-kit-tdd, gh-stack, unit cadence. Six stacked PRs, bottom to top, branches as in plan.md "PR Stack". Each layer is green and mergeable on its own (AGENTS.md).

**Tests**: `uv run pytest -q` after each layer; 0 skipped, 0 expected-to-fail. The fake runner (`tests/fakes/runner.py`), the `FakeVerifier`, the stub `claude` (`tests/fakes/claude_stub.py`), real temporary git repositories, an injected clock and `cli.main(argv, env, stdin, stdout, clock)` for every CLI test. Nothing in the default suite starts a real session or makes a paid call. Every test passes explicit temp directories for the data dir, runner home, artefact root and the password-database home (monkeypatched `pwd.getpwuid`), never `~/.software-factory` or `Path.home()`.

**Conventions**: paths are repository-relative. `src/` and `tests/` must not contain the words `tests/contract/test_store_seam.py` forbids (`reconcile`, `recovered`, `last_commit`, `write_request`, `order.lock`). No runner, transcript or command output, environment value or path is stored in an event, returned in a result, printed or raised (constitution V). Refusal codes are `ReasonCode` values, except the CLI-only codes in `src/software_factory/cli_codes.py` (data-model.md "New refusal codes"). `SETTINGS_CHANGED` is a check `reason`, not a refusal.

**Operations notes** (plan.md design note 8): before merging PR 2, stop every `sf` and gateway process (the first open by new code migrates the store, after its backup); `data-model.md` is frozen before PR 2 merges. Before merging PR 3, drain in-flight orders (they live under the operator `HOME`).

---

## PR 1: Constitution amendment (`007-order-cli-1-amendment`)

**Goal**: constitution v2.0.0 merges before anything adds an entry point (FR-020). Carries the spec, plan, research (with the R3 PASS) and the R3 spike script already on the branch.

- [x] T001 [RED] Write failing test: `.specify/memory/constitution.md` carries version `2.0.0`; principle II states that a dispatch gated by a Claude Code `ask` rule or by a typed confirmation in an interactive terminal is a prompted dispatch; principle VI says "written only through the factory's driving adapters (`sf`, later the gateway)"; Additional Constraints name "the `sf` command and, later, the gateway" as the driving adapters and "Orders are placed by Angel from Claude Code or his own terminal"; the old phrases "sole driving adapter" and "Claude Code only" are absent — `tests/contract/test_constitution_version.py::test_constitution_is_v2_with_fr020_wording` (FR-020)
- [x] T002 [GREEN] Amend the constitution to v2.0.0 (MAJOR) with the FR-020 wording and a sync-impact comment naming II, VI and Additional Constraints; replace spec 001's recorded deviation reference with plan.md's "Remaining deviation from II and VI" and its exit condition — `.specify/memory/constitution.md` (FR-020) (pairs: T001)
- [x] T003 [SKIP-TDD: docs only, no behaviour] Update the "Claude Code only" and "no entry point" lines to name `sf` as a driving adapter beside the future gateway — `docs/architecture.md` (FR-020)
- [x] T004 [SKIP-TDD: spike, already run on the operator Mac (research.md R3 PASS)] Keep `scripts/spike_runner_home.sh` as the documented way to create and sign in the runner home until PR 5, with step 2 on the credentials-file design (no setup-token, "click Cancel, never Reset To Defaults") — `scripts/spike_runner_home.sh`
- [ ] T005 [VERIFY: check] The layer is green with 0 skipped (FR-020)
      check: `uv run pytest -q`

---

## PR 2: Store v3, explicit approval source, new reads (`007-order-cli-2-store`)

**Goal**: schema version 3 (artefacts, rebuilt `verification_checks`, 1→2→3 chain, backup), a closed explicit approval source with no default, and the `sealed_hash` and `list_artefacts` reads. No shipped path records a new source yet.

### Frozen v2 and schema v3

- [x] T006 [SKIP-TDD: pure refactor, no new behaviour; the frozen statements are asserted by T007 and T013] Freeze a separate `_CHECK_KINDS_V2 = "'branch', 'commits', 'verify', 'task', 'report', 'pr'"` and build `_SCHEMA_V2` from it, so changing `_CHECK_KINDS` cannot change the frozen v2 statements (research R8 "Frozen v2") — `src/software_factory/sqlite_store.py`
- [x] T007 [RED] Write failing test: a fresh store has `user_version` 3 and an `artefacts` table with the columns of data-model.md (`order_id` TEXT FK `orders`, `seq` INTEGER, `kind` with `CHECK (kind IN ('transcript'))`, `rel_path` TEXT "no `..`, not absolute, at most 200 bytes", `sha256` "64 lowercase hex", `bytes` "`>= 0`", `saved_at` TEXT), primary key `(order_id, seq)`, unique `(order_id, kind, rel_path)`, an index on `(kind)`; update the hard-coded version, table, index and trigger sets, and rewrite the newer-schema case to build a version 4 file and expect `STORE_SCHEMA_UNSUPPORTED` with no `-wal` or `-shm` file — `tests/unit/test_store_open.py::test_schema_v3_matches_data_model` (FR-019)
- [x] T008 [GREEN] Add `_SCHEMA_V3` (artefacts table, its CHECKs and index) and set `SCHEMA_VERSION = 3`; a fresh file applies V1, V2, V3 — `src/software_factory/sqlite_store.py` (FR-019) (pairs: T007)
- [x] T009 [RED] Write failing test (parametrized over update, delete and an insert reusing `(order_id, seq)`): a stored artefact row cannot be changed, removed or replaced (`STORE_IMMUTABLE`); an insert with `kind` other than `transcript`, an absolute or `..` `rel_path`, a `rel_path` over 200 bytes, a non-hex or upper-case `sha256` or negative `bytes` is refused by the CHECKs — `tests/unit/test_store_immutability.py::test_artefact_rows_are_write_once` (FR-013, FR-019)
- [x] T010 [GREEN] Add the artefacts update/delete/no-replace triggers (the no-replace trigger keys on `(order_id, seq)` only) — `src/software_factory/sqlite_store.py` (FR-019) (pairs: T009)
- [x] T011 [RED] Write failing test: a fresh v3 store accepts a `verification_checks` row with `kind = 'settings'` (`ref` NULL, outcome `pass` with reason NULL, or `fail` with reason `SETTINGS_CHANGED`; `exit_code`, `duration_ms`, `found`, `needed` NULL), the v2 statement list still names exactly the six v2 kinds, and no table holds a foreign key to `verification_checks` — `tests/integration/test_store_migration_v3.py::test_settings_kind_admitted_and_v2_frozen` (FR-012, FR-019)
- [x] T012 [GREEN] Add the `verification_checks` rebuild to `_SCHEMA_V3` in the R8 order: create `verification_checks_new` without triggers, `INSERT ... SELECT` every row, `DROP`, `RENAME`, recreate index and triggers last; `_CHECK_KINDS` gains `'settings'` — `src/software_factory/sqlite_store.py` (FR-019) (pairs: T011)

### Migration chain and backup

- [x] T013 [SKIP-TDD: behaviour landed with T008/T012 in 60d25c8, so the test cannot fail first; it pins that behaviour (Angel, 2026-12-15)] Write test: a store built from the frozen V1+V2 statements at `user_version` 2 holding 1,000 orders in every status with events, approvals, attempts, verifications and check rows opens at version 3 in under 5 s, every old row byte-equal, every 006 trigger present, `PRAGMA foreign_key_check` empty and `PRAGMA integrity_check` `ok`, and `artefacts` empty — `tests/integration/test_store_migration_v3.py::test_v2_migrates_unchanged_in_time` (FR-019)
- [x] T014 [SKIP-TDD: the 2→3 migration landed with T008/T012 in 60d25c8; this task confirms it and updates the old version-2 tests (Angel, 2026-12-15)] Migrate 2→3 inside the one `BEGIN EXCLUSIVE` of `_ensure_ready`, with the foreign-key and integrity checks before `COMMIT`; a v1 store runs 1→2→3 in one transaction; update `tests/integration/test_store_migration.py` so the v1 case lands at 3 and `NEW_TABLES` includes `artefacts`, and `tests/integration/test_store_open_race.py` so a first open lands at 3 — `src/software_factory/sqlite_store.py`, `tests/integration/test_store_migration.py`, `tests/integration/test_store_open_race.py` (FR-019)
- [x] T015 [SKIP-TDD: behaviour landed with T008/T012 in 60d25c8, so the test cannot fail first; it pins that behaviour (Angel, 2026-12-15)] Write test: on both the 1→3 and the 2→3 path, a kill at `migrate:before` leaves the old store unchanged and at `migrate:after` a complete v3 store; two concurrent openers migrate once; reopening a v3 store runs no migration — `tests/integration/test_store_migration_v3.py::test_v3_migration_faults_races_and_idempotence` (FR-019)
- [x] T016 [SKIP-TDD: already true since 60d25c8; confirmed by T015's test (Angel, 2026-12-15)] Keep `migrate:before` and `migrate:after` reachable on both paths and make reopen a no-op — `src/software_factory/sqlite_store.py` (FR-019)
- [x] T017 [RED] Write failing test: an in-place upgrade first writes `<store>.v2.bak` (or `.v1.bak`) with the `sqlite3` backup API, mode 0600, equal in content to the pre-upgrade store; a fresh store and a reopen of a v3 store write no backup — `tests/integration/test_store_migration_v3.py::test_backup_before_in_place_upgrade` (FR-019)
- [x] T018 [GREEN] Write the backup before the migration transaction — `src/software_factory/sqlite_store.py` (FR-019) (pairs: T017)

### Explicit, closed approval source

- [x] T019 [RED] Write failing test: an AST scan of `src/` finds no `dispatch(` call whose `approval` dict lacks an explicit `source` key, and no string literal `"operator_signal"` used as an approval source default in `src/` (today `core.py` ~497 supplies it) — `tests/contract/test_dispatch_source.py::test_src_passes_explicit_source_and_never_operator_signal` (FR-004)
- [x] T020 [GREEN] Remove the core's default source: `dispatch` reads `approval["source"]`; every 001 to 006 caller that builds `{"request_hash": h}` adds `"source": "operator_signal"` itself — the tests, `tests/support/journey.py`, `tests/support/procs_kill.py`, `tests/support/procs_survivor.py`, `tests/support/procs_swarm.py`, `tests/support/defects.py`, `acceptance/test_claude_local_real.py`, `acceptance/test_claude_local_observe_real.py` — `src/software_factory/core.py` (FR-004) (pairs: T019)
- [x] T021 [RED] Write failing test (parametrized): `dispatch` with `source` `operator_prompt`, `operator_terminal` or `operator_signal` records that value as the dispatch event's `approval_source`; a missing `source`, `None`, `""` or any other string is refused `APPROVAL_REQUIRED` with no status change and no launch (fake runner launch count 0) — `tests/contract/test_approval_surface.py::test_dispatch_source_is_explicit_and_closed` (FR-004, SC-002)
- [x] T022 [GREEN] Validate `source` against the frozen set `{operator_prompt, operator_terminal, operator_signal}` before the approval is consumed — `src/software_factory/core.py` (FR-004) (pairs: T021)
- [x] T023 [SKIP-TDD: contract pin over existing code, no new behaviour; the task includes a seeded fixture module that assigns `status` outside `lifecycle.transition` and asserts the scanner reports it] Write `tests/contract/test_status_writes.py::test_status_assigned_only_from_transition`: an AST scan of `src/` finds `status` assigned only from `lifecycle.transition` results — `tests/contract/test_status_writes.py` (FR-002)
- [x] T172 [SKIP-TDD: mechanical caller update with no new behaviour; T019 and T021 already pin the explicit source, and these tests only need to keep passing] Add `"source": "operator_signal"` to every remaining 001 to 006 test that builds a sourceless `{"request_hash": h}` approval, which T020 left outside its file list (found by the T020 implementer); keep each test's intent unchanged (FR-004) (from: T020)
- [x] T173 [RED] Write failing test: tighten `tests/contract/test_status_writes.py::test_status_assigned_only_from_transition` so no `src/` status write is exempt (empty the `KNOWN_EXISTING` pin list T023 added), except the store's read-back in `sqlite_store._load_order`; `create_order` takes its first status from `lifecycle`, not a literal (found by the T023 implementer) (FR-002) (from: T023)
- [x] T174 [GREEN] Route the status writes in `core.create_order`, `_seal_order`, `_commit_launching`, `_commit_resolution` and `_store_handle` through `lifecycle.transition` results (and `lifecycle`'s initial status for create), with no change to any refusal or event (FR-002) (from: T023) (pairs: T173)

### New core reads

- [x] T024 [RED] Write failing test: `sealed_hash("operator", id)` returns the sealed request hash for a `sealed` order and `None` for `draft`, `launching`, `running`, `delivered`, `partial`, `failed` and `cancelled` with no refusal of its own; an unknown id is `ORDER_NOT_FOUND`; actor `core` or `runner` is refused as `list`/`get` refuse a wrong actor today — `tests/unit/test_order_book.py::test_sealed_hash_read` (FR-002, FR-004)
- [x] T025 [GREEN] Add `sealed_hash`, its `ALLOWED_ACTORS` row (`operator` only), and update `tests/unit/test_actors.py` and the SEAM reads in `tests/contract/test_store_seam.py` — `src/software_factory/core.py`, `src/software_factory/lifecycle.py` (FR-002) (pairs: T024)
- [x] T026 [RED] Write failing test: `list_artefacts("operator", id)` returns `(seq, kind, sha256, bytes, saved_at)` tuples in `seq` order for rows seeded through `tests/support/raw_db.py`, an empty tuple for an order with none, never a path; unknown id `ORDER_NOT_FOUND`; actor `core` refused — `tests/unit/test_order_book.py::test_list_artefacts_read` (FR-002)
- [x] T027 [GREEN] Add the store read `read_artefacts` and the core read `list_artefacts` with its `ALLOWED_ACTORS` row; SEAM gains it — `src/software_factory/sqlite_store.py`, `src/software_factory/core.py`, `src/software_factory/lifecycle.py` (FR-002) (pairs: T026)
- [ ] T028 [VERIFY: check] The layer is green with 0 skipped (FR-019)
      check: `uv run pytest -q`

---

## PR 3: Runner home, settings file, launch refusals (`007-order-cli-3-runner-home`)

**Goal**: every `claude@local` session and every sealed verify command runs under a factory-owned runner home; launch refusals end the order `failed` with a typed code; a per-order settings file denies `sf` and `git push` and its change fails a `settings` check.

### Reason codes and configuration

- [x] T029 [RED] Write failing test: the exact `ReasonCode` set equals the PR 2 set plus `RUNNER_HOME_UNSET`, `RUNNER_HOME_UNSAFE`, `RUNNER_AUTH_MISSING` — `tests/unit/test_errors.py::test_reason_codes_include_runner_refusals` (FR-008, FR-010)
- [x] T030 [GREEN] Add the three codes — `src/software_factory/errors.py` (FR-008) (pairs: T029)
- [x] T031 [RED] Write failing test: `cli_codes.CLI_CODES` contains `RUNNER_PROBE_FAILED` and no CLI-only code is a `ReasonCode` value — `tests/unit/test_errors.py::test_cli_only_codes_kept_out_of_reason_code` (FR-004, FR-009)
- [x] T032 [GREEN] Create `cli_codes.py` with `RUNNER_PROBE_FAILED` (the probe and setup return it from PR 3 on) — `src/software_factory/cli_codes.py` (FR-009) (pairs: T031)
- [x] T033 [RED] Write failing test: `config.data_dir(env)` is `$SF_HOME` when set, else `<pw_dir>/.software-factory` with `pw_dir` from `pwd.getpwuid(os.getuid())`; a `HOME` pointing elsewhere changes nothing — `tests/unit/test_config.py::test_data_dir_from_password_database` (FR-004, FR-008)
- [x] T034 [GREEN] Add `data_dir` — `src/software_factory/config.py` (FR-008) (pairs: T033)
- [x] T035 [RED] Write failing test: `config.load(data_dir)` returns `runner_home`, `default_model`, `artefact_root` from `<data dir>/config.json`, each `None` when the file or key is absent; a non-object or unparseable file raises a fixed-code error with no file content in its text — `tests/unit/test_config.py::test_load_missing_file_and_keys` (FR-003, FR-008)
- [x] T036 [GREEN] Add `load` — `src/software_factory/config.py` (FR-008) (pairs: T035)
- [x] T037 [RED] Write failing test: `config.write_missing(data_dir, model=None|name)` writes only absent keys with defaults `runner_home = <data dir>/runner-home` and `artefact_root = <data dir>/artefacts`, sets `default_model` only when a model is given, keeps every existing key and value, writes the file owner-only (0600) through a temp file and rename, and reports whether anything changed — `tests/unit/test_config.py::test_write_missing_keys_only` (FR-009)
- [x] T038 [GREEN] Add `write_missing` — `src/software_factory/config.py` (FR-009) (pairs: T037)

### Runner home checks, probe and setup

- [x] T039 [RED] Write failing test (parametrized over the 11 FR-010 locations `.ssh`, `.config/gh`, `.git-credentials`, `.netrc`, `.aws`, `.config/gcloud`, `.azure`, `.kube`, `.docker/config.json`, `.npmrc`, `.pypirc`, each as a file, a directory and a dangling symlink): `runner_home.check(path)` returns `RUNNER_HOME_UNSAFE` naming the location (checked with `lstat`, a symlink is never followed); a missing or `None` home is `RUNNER_HOME_UNSET`; an empty 0700 home is ok — `tests/unit/test_runner_home.py::test_check_unset_and_unsafe` (FR-008, FR-010)
- [x] T040 [GREEN] Add `check` with the FR-010 list as a constant — `src/software_factory/runner_home.py` (FR-010) (pairs: T039)
- [x] T041 [RED] Write failing test (parametrized): `runner_home.check_credentials(path)` returns `RUNNER_AUTH_MISSING` when `<home>/.claude/.credentials.json` is missing, a symlink, a directory or a regular file with mode other than 0600, and ok for a 0600 regular file; it never changes the mode — `tests/unit/test_runner_home.py::test_credentials_file_check` (FR-009; edge case "credentials file missing, not a regular file or not owner-only")
- [x] T042 [GREEN] Add `check_credentials` — `src/software_factory/runner_home.py` (FR-009) (pairs: T041)
- [x] T043 [RED] Write failing test (stub `claude` scripted per case): `runner_home.probe(home, model, timeout=60)` runs exactly `claude -p --model <model> --setting-sources "" --strict-mcp-config --permission-mode dontAsk 'Reply with exactly the word READY.'` with `HOME=<home>`, cwd the home and the launch environment; exit 0 with `READY` in stdout → ok; stdout or stderr containing `API Error: 401`, `Failed to authenticate` or `Not logged in` (one case each) → `RUNNER_AUTH_MISSING`; other text, a non-zero exit and a timeout (injected short timeout) → `RUNNER_PROBE_FAILED`; the result carries no stub output — `tests/unit/test_runner_home.py::test_probe_matchers` (FR-004, FR-009)
- [x] T044 [GREEN] Add `probe` with the matchers as constants — `src/software_factory/runner_home.py` (FR-009) (pairs: T043)
- [x] T045 [RED] Write failing test: `runner_home.setup(data_dir, model, git_identity)` creates the runner home 0700, calls `config.write_missing`, writes `<home>/.gitconfig` holding only `user.name` and `user.email` from the operator's global git config, and writes `hasCompletedOnboarding: true` and the factory-root trust flag into `<home>/.claude.json`, keeping other keys — `tests/unit/test_runner_home.py::test_setup_creates_home_config_gitconfig_and_first_run_state` (FR-009)
- [x] T046 [GREEN] Add `setup`'s creation steps — `src/software_factory/runner_home.py` (FR-009) (pairs: T045)
- [x] T047 [RED] Write failing test (parametrized over the FR-009 outcomes): credentials file absent → `RUNNER_AUTH_MISSING` with the sign-in step text of contracts/runner-hardening.md "Setup" verbatim, and the stub records no `claude` invocation (setup never starts a login); file present at 0644 → mode set to 0600, then the probe runs; probe ok → `auth=ok`, created → changed `true`, a second run → changed `false`, nothing rewritten; probe auth failure → `RUNNER_AUTH_MISSING`; other probe failure → `RUNNER_PROBE_FAILED`; home holding an FR-010 location → `RUNNER_HOME_UNSAFE` naming it, nothing written into the home — `tests/unit/test_runner_home.py::test_setup_outcomes` (FR-009, SC-003)
- [x] T048 [GREEN] Add `setup`'s credentials, mode repair, probe and outcome steps — `src/software_factory/runner_home.py` (FR-009) (pairs: T047)
- [x] T175 [SKIP-TDD: regression tests only: the behaviour already exists since the setup fix round, so a RED test would pass on its first run; these pin it against the uncaught mutations] Add regression tests to `tests/unit/test_runner_home.py` closing the setup mutation gaps: `setup` refuses a malformed or non-object `<home>/.claude.json` with `INVALID_FIELD` and leaves the file unchanged; the trust flag is written under exactly `realpath(<data dir>/runners)`; with no `--model` and no configured `default_model` the probe argv carries no `--model` (FR-009) (from: T046)

### Launch refusals reach the order record

- [x] T049 [RED] Write failing test (parametrized over the three codes): a fake runner whose `launch` raises `RunnerRefused(code)` ends the order `failed` with `reason = code`, one consumed attempt, no retry; `RunnerRefused("SOMETHING_ELSE")` and a plain `RunnerError` both stay `LAUNCH_OUTCOME_UNKNOWN` as today — `tests/integration/test_launch_refused.py::test_runner_refused_ends_failed_with_its_code` (FR-008, FR-010)
- [x] T050 [GREEN] Add `RunnerRefused(code)` with its frozen code set; the core validates the code and commits `launching -> failed` with it; the fake runner can raise it — `src/software_factory/runner.py`, `src/software_factory/core.py`, `tests/fakes/runner.py` (FR-008) (pairs: T049)
- [x] T051 [RED] Write failing test (parametrized: home missing, home holding `.ssh`, credentials file missing, credentials file 0644): `ClaudeLocalRunner(root, runner_home=..., artefact_root=...)` `launch` raises `RunnerRefused` with `RUNNER_HOME_UNSET`, `RUNNER_HOME_UNSAFE`, `RUNNER_AUTH_MISSING`, `RUNNER_AUTH_MISSING`, before any process: the stub `claude` call log is empty, no `git` subprocess ran, no worktree or order settings file exists; constructing it without `runner_home` or `artefact_root` is a `TypeError` — `tests/integration/test_launch_refused.py::test_claude_local_refuses_before_any_process` (FR-008, FR-009, FR-010)
- [x] T052 [GREEN] Make `runner_home` and `artefact_root` required keyword arguments; `runner_home.check` and `check_credentials` are the first statements of `_launch`, ahead of `_checkout_root`; `launch` re-raises `RunnerRefused` unchanged; update the 21 `ClaudeLocalRunner(` constructions in `tests/integration/test_claude_local_crash.py`, `test_claude_local_launch.py`, `test_claude_local_launch_races.py`, `test_claude_local_lookup.py`, `test_claude_local_text.py`, `test_observation_poll.py`, `test_observation_release.py`, `acceptance/test_claude_local_real.py`, `acceptance/test_claude_local_observe_real.py` with temp homes holding a 0600 credentials file — `src/software_factory/runners/claude_local.py` (FR-008) (pairs: T051)
- [x] T176 [SKIP-TDD: regression test only: the behaviour already exists since the refusal slice, so a RED test would pass on its first run; it pins it against the uncaught return-value mutation] Add a regression test to `tests/integration/test_launch_refused.py` closing the refused-launch mutation gap: for each of the three refusal codes, the value `dispatch` returns for the refused launch reports the order as `failed`, never `launching` (FR-008) (from: T050)

### Launch environment, settings file and trust

- [x] T053 [RED] Write failing test: the `--bg` call's environment is exactly `PATH`, `USER`, `HOME=<runner home>`, `SF_RUNNER_CONTEXT=1` (update the pinned environment at `tests/integration/test_claude_local_launch.py` ~120-133 and `test_claude_local_text.py` ~724-769); its argv adds `--settings <order dir>/settings.json` and keeps `--setting-sources ""`; that file exists, mode 0600, outside the worktree, with exactly the canonical JSON bytes of `{"permissions": {"deny": ["Bash(sf:*)", "Bash(git push:*)"]}}`; `ENV_ALLOWLIST` is unchanged — `tests/integration/test_claude_local_launch.py::test_launch_env_marker_and_settings_file` (FR-008, FR-011)
- [x] T054 [GREEN] Write the settings constant and set the launch environment for the `--bg` call only — `src/software_factory/runners/claude_local.py`, `src/software_factory/runners/claude_local_args.py` (FR-011) (pairs: T053)
- [x] T055 [RED] Write failing test: launch writes `projects[<realpath worktree>].hasTrustDialogAccepted = true` into `<runner home>/.claude.json` under a lock keyed on `realpath(runner_home)`, keeping every other key; two concurrent launches both leave their flag; a flag missing on re-read raises a bare `RunnerError` and no `--bg` runs; `release` removes the entry under the same lock — `tests/integration/test_claude_local_launch_races.py::test_worktree_trust_flag_under_runner_home_lock` (FR-008; research R11)
- [x] T056 [GREEN] Add the runner-home-wide lock and the trust-flag read-modify-write in launch and release — `src/software_factory/runners/claude_local.py`, `src/software_factory/runners/claude_local_control.py` (FR-008) (pairs: T055)
- [x] T057 [RED] Write failing test: `claude agents --json --all`, `claude stop`, `claude rm` and `_last_activity` run with `HOME=<runner home>`; the factory's git calls (worktree, branch reads, the leftovers commit with `-c user.name`/`-c user.email`) keep the operator home — `tests/integration/test_claude_local_lookup.py::test_claude_subprocesses_use_runner_home` (FR-008; research R11)
- [x] T058 [GREEN] Pass the runner home to every claude subprocess — `src/software_factory/runners/claude_local_control.py` (FR-008) (pairs: T057)
- [x] T059 [RED] Write failing test: `cancel` runs `claude stop` only and confirms the stop from the listing; `claude rm` runs only in `release`; update the cancel tests that expected `rm` — `tests/integration/test_observation_release.py::test_cancel_stops_only_and_rm_runs_in_release` (FR-013; research R10)
- [x] T060 [GREEN] Make `cancel` stop-only — `src/software_factory/runners/claude_local_control.py` (FR-013) (pairs: T059)
- [x] T177 [SKIP-TDD: test updates only: the launch and cancel behaviour is already built and reviewed; these tests were outside the slice's RED set and still assumed the old behaviour, plus one regression case for an uncaught mutation] Update the tests the stop-only cancel and runner-home lookups made stale, keeping their intent: the cancel relisting fault cases in `tests/integration/test_claude_local_text.py` switch to their fault after `stop` instead of after `rm`; `tests/integration/test_observation_poll.py::test_last_activity_from_transcript_mtime` plants the transcript under the runner home; and add a regression case to `tests/integration/test_claude_local_launch_races.py` where a non-object `.claude.json` makes launch raise a bare `RunnerError` with no `--bg` and the file unchanged (FR-008, FR-013) (from: T060)
- [x] T178 [SKIP-TDD: test fake only: the stub's non-atomic state writes race under the six concurrent launches of the trust-flag test; no product behaviour changes] Make the `claude` stub in `tests/fakes/claude_stub.py` safe under concurrent calls: its session-state file is read and rewritten under an exclusive lock and replaced atomically, so a listing never reads a half-written file and two `--bg` starts never lose a session; this removes the intermittent `RunnerError` from the listing in `test_worktree_trust_flag_under_runner_home_lock` (FR-008) (from: T056)

### Settings check

- [x] T061 [RED] Write failing test (parametrized): `collect` reports `Outputs.settings_unchanged` `True` for the untouched file and `False` when it was edited, replaced by a symlink, made unreadable or deleted after launch — `tests/integration/test_claude_local_text.py::test_collect_reports_settings_unchanged` (FR-011)
- [x] T062 [GREEN] Add `settings_unchanged: bool | None = None` to `Outputs` and compute it at collect against the constant's SHA-256 — `src/software_factory/runner.py`, `src/software_factory/runners/claude_local_control.py`, `tests/fakes/runner.py` (FR-011) (pairs: T061)
- [x] T063 [RED] Write failing test: `evaluate(..., outputs)` appends a `settings` row last: `pass` (reason NULL) for `True`, `fail` with reason `SETTINGS_CHANGED` for `False`, and no row for `None`; through the core with the fake runner and fake verifier, `False` makes an otherwise passing order `partial`, never `delivered` — `tests/unit/test_verification_checks.py::test_settings_row_last_and_failure_makes_partial` (FR-012)
- [x] T064 [GREEN] Add the `outputs` argument and the settings row; `Verification._judge` passes `outputs` — `src/software_factory/verification_checks.py`, `src/software_factory/verification.py` (FR-012) (pairs: T063)
- [x] T179 [SKIP-TDD: test updates only: collect now reports the settings check, as the contract requires; these pins predate the field] Update the tests that compare a real-runner `collect` result to `Outputs(branch, checkout)` in `tests/integration/test_claude_local_text.py` and `tests/integration/test_observation_commit.py` so they expect `settings_unchanged=True` for the untouched settings file, keeping each test's intent (FR-011) (from: T062)

### Verifier environment and acceptance wrapper

- [x] T065 [RED] Write failing test: `LocalGitVerifier(root, runner_home=...)` runs sealed verify commands with `HOME=<runner home>` while its own git reads and the throwaway clone keep the operator home (update the pinned environments at `tests/integration/test_local_git_verifier.py` ~433 and ~684 and the five `LocalGitVerifier(` constructions in `test_local_git_verifier.py`, `test_verify_concurrency.py`, `test_verify_order.py`, `test_verify_real_git.py`, `acceptance/test_claude_local_observe_real.py`) — `tests/integration/test_local_git_verifier.py::test_verify_commands_get_runner_home` (FR-008a)
- [x] T066 [GREEN] Split `_base_environment()` into a command environment and a git environment — `src/software_factory/verifiers/local_git.py` (FR-008a) (pairs: T065)
- [x] T067 [RED] Write failing test: the acceptance wrapper reads `runner_home` and `artefact_root` from `<data dir>/config.json` (data dir from `SF_HOME` or the password database) and exits non-zero printing `RUNNER_HOME_UNSET` with no `claude` call when the key is missing — `tests/unit/test_acceptance_wrapper.py::test_wrapper_reads_runner_home_from_config` (FR-008)
- [x] T068 [GREEN] Read the config in the wrapper and pass the homes to the runner and verifier — `scripts/acceptance_claude_local.py` (FR-008) (pairs: T067)
- [ ] T180 [SKIP-TDD: test and caller updates only: the verifier and wrapper behaviour is built and reviewed; these callers and tests predate the required runner home, plus one regression case for an uncaught mutation] Bring the remaining callers and tests up to the required runner home: pass `runner_home=` to the `LocalGitVerifier(` constructions in `tests/integration/test_verify_concurrency.py`, `tests/integration/test_verify_order.py`, `tests/integration/test_verify_real_git.py` and `acceptance/test_claude_local_observe_real.py`; make both acceptance tests build the runner and verifier from `SF_ACCEPTANCE_RUNNER_HOME` and `SF_ACCEPTANCE_ARTEFACT_ROOT`; give the confirmed runs in `tests/unit/test_acceptance_wrapper.py` a `config.json` under `SF_HOME` and an importable package; and add a case to `tests/integration/test_local_git_verifier.py` that constructing the verifier without `runner_home` is a `TypeError` (FR-008) (from: T066)
- [ ] T069 [VERIFY: check] The layer is green with 0 skipped (FR-008 to FR-012)
      check: `uv run pytest -q`

---

## PR 4: Transcript capture (`007-order-cli-4-transcripts`)

**Goal**: every teardown path saves the session's transcripts into write-once artefacts before `release`, or refuses `TRANSCRIPT_NOT_SAVED` and removes nothing.

### Port, store and audit

- [ ] T070 [RED] Write failing test: the exact `ReasonCode` set gains `TRANSCRIPT_NOT_SAVED` — `tests/unit/test_errors.py::test_reason_codes_include_transcript_not_saved` (FR-014)
- [ ] T071 [GREEN] Add the code — `src/software_factory/errors.py` (FR-014) (pairs: T070)
- [ ] T072 [RED] Write failing test: the fake runner's `save_transcripts(order_id, handle, launch_description)` returns its scripted `Saved`, defaults to `Saved((), ("TRANSCRIPT_ABSENT",))`, can be scripted to raise `RunnerError`, and counts calls in the shared call log beside `cancel` and `release` — `tests/unit/test_fake_runner.py::test_save_transcripts_scripted_and_counted` (FR-013)
- [ ] T073 [GREEN] Add frozen `Saved`, `SavedFile(rel_path, sha256, bytes)`, the `Problem` codes and the required `save_transcripts` method on the `Runner` protocol; implement it in the fake runner and in the inline fake runners of `tests/integration/test_observe.py`, `tests/integration/test_run_concurrency.py` and `tests/unit/test_order_book.py` — `src/software_factory/runner.py`, `tests/fakes/runner.py` (FR-013) (pairs: T072)
- [ ] T074 [RED] Write failing test: `commit_artefacts(order_id, files, problems, version)` writes one artefact row per file with `seq` allocated in the same transaction, one `transcript_saved` event per new row (`extra.seq`, `extra.sha256`, `extra.bytes`), one `usage_missing` event per problem not yet recorded for (order, reason, index) with `extra.ref` `path-1`, `path-2` and never a path, all atomically; a stale version raises `StoreConflict`; the order's status never changes; `tests/support/audit.py`'s `_EVENT_ONLY` gains `usage_missing` and `transcript_saved` so the book audit accepts them — `tests/unit/test_store_commit.py::test_commit_artefacts_rows_and_events` (FR-013, FR-015)
- [ ] T075 [GREEN] Add `commit_artefacts` with `INSERT ... ON CONFLICT(order_id, kind, rel_path) DO NOTHING`; SEAM in `tests/contract/test_store_seam.py` gains it; update `tests/unit/test_book_audit.py` and the journeys for the new event-only types — `src/software_factory/sqlite_store.py`, `tests/support/audit.py` (FR-013) (pairs: T074)
- [ ] T076 [RED] Write failing test: the same files and problems committed again add no row and no event; a file whose `rel_path` already has a row with a different `sha256` refuses with `TRANSCRIPT_NOT_SAVED` and writes nothing — `tests/unit/test_store_commit.py::test_commit_artefacts_idempotent_and_refuses_hash_change` (FR-013, FR-014; US3 scenario 5)
- [ ] T077 [GREEN] Compare the conflicting row's hash inside the transaction — `src/software_factory/sqlite_store.py` (FR-014) (pairs: T076)

### Capture in the core's teardown choke point

- [ ] T078 [RED] Write failing test (parametrized over `teardown_order`, auto-teardown from `observe_order` and `cancel_order` of a running order): the fake runner's call log is `cancel` (when stopping), `save_transcripts`, `release` in that order, with the artefact rows committed between `save_transcripts` and `release`; an already `released` order calls nothing — `tests/integration/test_transcript_capture.py::test_save_before_release_on_every_teardown_path` (FR-013, SC-004; US3 scenario 1)
- [ ] T079 [GREEN] Call `save_transcripts` and `commit_artefacts` inside `RunControl._stop_and_release` after the request-hash check and before `release` — `src/software_factory/run_control.py` (FR-013) (pairs: T078)
- [ ] T080 [RED] Write failing test: `save_transcripts` raising `RunnerError` makes `teardown_order` return `TRANSCRIPT_NOT_SAVED`, calls no `release`, records one `teardown_incomplete` event with that reason (also on the `observe_order` path, which drops the code); after the fake is re-scripted to succeed, a retry saves and releases — `tests/integration/test_transcript_capture.py::test_save_failure_refuses_and_retry_succeeds` (FR-014, SC-004; US3 scenario 2)
- [ ] T081 [GREEN] Refuse and record on capture failure; `_owes_teardown` keeps checking only `released` — `src/software_factory/run_control.py` (FR-014) (pairs: T080)
- [ ] T082 [RED] Write failing test (parametrized): a `Saved` with `rel_path` containing `..`, absolute, outside `transcripts/[A-Za-z0-9._/-]{1,188}`, a `sha256` that is not 64 lowercase hex, negative or non-int `bytes`, or a problem outside `{TRANSCRIPT_UNSAFE, TRANSCRIPT_ABSENT}` is treated as a capture failure (`TRANSCRIPT_NOT_SAVED`, no release, nothing written) — `tests/integration/test_transcript_capture.py::test_invalid_saved_is_a_capture_failure` (FR-016)
- [ ] T083 [GREEN] Validate `Saved` as untrusted, as `Poll` is — `src/software_factory/run_control.py` (FR-016) (pairs: T082)
- [ ] T084 [RED] Write failing test (parametrized): a fake `Saved` with one file and `("TRANSCRIPT_UNSAFE",)`, and `Saved((), ("TRANSCRIPT_ABSENT",))`, each record one `usage_missing` event with that reason (`extra.ref` `path-1` for unsafe, never a path), still call `release`, and leave the order's status unchanged; a later teardown (a file appearing after the save) saves nothing new and does not reopen the order — `tests/integration/test_transcript_capture.py::test_problems_recorded_and_teardown_proceeds` (FR-015, SC-004; US3 scenarios 3 and 4; edge case "a transcript file appears after the save")
- [ ] T085 [GREEN] Pass `Saved.problems` to `commit_artefacts` and proceed to `release` — `src/software_factory/run_control.py` (FR-015) (pairs: T084)
- [ ] T086 [RED] Write failing test: an earlier `teardown_incomplete` with reason `TEARDOWN_INCOMPLETE` does not hide a later `TRANSCRIPT_NOT_SAVED` (both recorded once), and a second `TRANSCRIPT_NOT_SAVED` failure adds no event — `tests/integration/test_cancel_teardown.py::test_teardown_incomplete_dedupes_per_type_and_reason` (FR-014)
- [ ] T087 [GREEN] Dedupe in `_commit_teardown` by (type, reason) — `src/software_factory/run_control.py` (FR-014) (pairs: T086)

### Adapter

- [ ] T088 [RED] Write failing test (stub `claude` writing a main transcript and two subagent transcripts for one session id under the runner home's project directory, R6 layout): `ClaudeLocalRunner.save_transcripts` copies each byte for byte to `<artefact root>/<order id>/transcripts/...` (directories 0700, files 0600) and returns their `rel_path`, SHA-256 and size; another session's files are not copied; a second call keeps the existing same-hash files and returns them again — `tests/integration/test_transcript_capture.py::test_adapter_saves_session_files_byte_for_byte` (FR-013; US3 scenario 1)
- [ ] T089 [GREEN] Implement `save_transcripts`: list with `lstat`, copy with `O_NOFOLLOW` to a temp name hashing while copying, fsync file and directory, link into place without replacing — `src/software_factory/runners/claude_local_control.py` (FR-013) (pairs: T088)
- [ ] T090 [RED] Write failing test (parametrized): a subagent transcript path that is a symlink (its target is never opened), a FIFO or a directory, and an existing target with a different hash, each give one `TRANSCRIPT_UNSAFE` problem (sorted, no path), while the regular files are still saved; a session with no transcript returns `Saved((), ("TRANSCRIPT_ABSENT",))` — `tests/integration/test_transcript_capture.py::test_adapter_unsafe_and_absent` (FR-015; US3 scenarios 3 and 4)
- [ ] T091 [GREEN] Add the unsafe and absent problems — `src/software_factory/runners/claude_local_control.py` (FR-015) (pairs: T090)
- [ ] T092 [RED] Write failing test: an unwritable artefact root raises a bare `RunnerError` and leaves no file at any final name; a crash between copy and link, and between link and `commit_artefacts`, leaves a state from which the next teardown saves exactly once — `tests/integration/test_transcript_capture.py::test_adapter_io_failure_and_crash_points` (FR-014)
- [ ] T093 [GREEN] Wrap I/O failures in `RunnerError` and clean temp names — `src/software_factory/runners/claude_local_control.py` (FR-014) (pairs: T092)
- [ ] T094 [RED] Write failing test: a canary string written into a transcript's content and into a subagent file name appears in no event, result, `teardown_order` return value or exception text on the success, unsafe and I/O-failure paths — `tests/integration/test_transcript_capture.py::test_canary_never_leaks` (FR-016)
- [ ] T095 [GREEN] Give every `RunnerError` raised by `save_transcripts` a fixed message with no path or `OSError` text — `src/software_factory/runners/claude_local_control.py` (FR-016) (pairs: T094)
- [ ] T096 [VERIFY: check] The layer is green with 0 skipped (FR-013 to FR-016)
      check: `uv run pytest -q`

---

## PR 5: The `sf` command (`007-order-cli-5-cli`)

**Goal**: one console script `sf` with nine commands over core operations, the FR-004 dispatch gate, `runner setup` with the user-scope `ask` rule, and `report week`.

### Entry point and packaging

- [ ] T097 [RED] Write failing test: the entry-point scanner allows exactly `{"sf": "software_factory.cli:main"}` in `[project.scripts]` and still reports any other console script, `gui-scripts`, `entry-points`, a `__main__.py` and a server or MCP import — `tests/unit/test_entry_points.py::test_allows_only_the_sf_script` (FR-001)
- [ ] T098 [GREEN] Allow exactly the `sf` script — `src/software_factory/entry_points.py` (FR-001) (pairs: T097)
- [ ] T099 [RED] Write failing test: the repository's `[project.scripts]` is exactly `{"sf": "software_factory.cli:main"}`, with no `gui-scripts`, `entry-points` or `__main__.py`, and `cli.py` imports only `software_factory` modules and the standard library (rename `test_repo_has_no_entry_points`) — `tests/contract/test_no_entry_points.py::test_repo_has_exactly_the_sf_entry_point` (FR-001)
- [ ] T100 [GREEN] Switch the build backend to `uv_build`, set `package = true`, add `[project.scripts] sf = "software_factory.cli:main"`, refresh `uv.lock`, add a `cli.main` that prints usage — `pyproject.toml`, `uv.lock`, `src/software_factory/cli.py` (FR-001) (pairs: T099)

### Parsing, output and exit codes

- [ ] T101 [RED] Write failing test: `cli.main` accepts exactly `order new|seal|dispatch|status|teardown|cancel|list`, `report week` and `runner setup`; an unknown subcommand or a missing argument prints usage, exits 64 and writes nothing to the store — `tests/unit/test_cli_parse.py::test_commands_exact_and_usage_exits_64` (FR-002, FR-007)
- [ ] T102 [GREEN] Build the parser — `src/software_factory/cli.py` (FR-002) (pairs: T101)
- [ ] T103 [RED] Write failing test: a refusal prints its code and exits 2; an unexpected exception exits 1 and prints no traceback or exception text; `--json` prints one JSON object with the same keys as the plain output; output holds only fixed fields — `tests/unit/test_cli_parse.py::test_exit_codes_json_and_no_traceback` (FR-006, FR-007)
- [ ] T104 [GREEN] Add the printer and exit-code mapping; add the remaining CLI-only codes to `cli_codes.py` (`UNSUPPORTED_SOURCE`, `INVALID_SOURCE`, `SOURCE_NOT_FOUND`, `SOURCE_TOO_LARGE`, `RUNNER_CONTEXT`, `PROMPT_REQUIRED`, `PROMPT_RULE_MISSING`, `PROMPT_RULE_CONFLICT`, `USER_SETTINGS_LINKED`, `USER_SETTINGS_CHANGED`) — `src/software_factory/cli.py`, `src/software_factory/cli_codes.py` (FR-006, FR-007) (pairs: T103)
- [ ] T105 [RED] Write failing test (parametrized over `seal`, `dispatch`, `status`, `teardown`, `cancel`): an unknown order id prints `ORDER_NOT_FOUND`, exits 2 and writes nothing — `tests/unit/test_cli_parse.py::test_unknown_order_id_on_every_command` (FR-007; edge case "unknown order id")
- [ ] T106 [GREEN] Map the core's `ORDER_NOT_FOUND` on every order command — `src/software_factory/cli.py` (FR-007) (pairs: T105)

### `order new` and `order seal`

- [ ] T107 [RED] Write failing test: in a temp repo at HEAD `C`, `order new --intent T --brief B --verify V` creates a `draft` with `base_sha = C`, runner `claude@local`, the config's `default_model`, `--model` overriding it, and prints `order_id`, `status=draft`, `base_sha`, `uncommitted_changes=false`; `--from <path>` freezes the file content into the brief; a dirty tree prints `uncommitted_changes=true` — `tests/unit/test_cli_parse.py::test_order_new_creates_draft` (FR-003; US1 scenario 1)
- [ ] T108 [GREEN] Implement `order new` over `create_order`, and the CLI composition root every later command reuses: data dir from `config.data_dir`, store opened under it, core built with the injected clock (the runner is built from `config.json` where a command needs one) — `src/software_factory/cli.py` (FR-003) (pairs: T107)
- [ ] T109 [RED] Write failing test (parametrized, nothing created on a refusal): `--brief` and `--from` together, and neither given, print usage and exit 64; `--runner R` is recorded and the default is `claude@local`; `--time-limit S` is recorded, the default is spec 001's default, and a value above spec 001's maximum or below 1 is refused with the core's code — `tests/unit/test_cli_parse.py::test_order_new_brief_source_runner_and_time_limit` (FR-003)
- [ ] T110 [GREEN] Add the exclusive brief-source group and the `--runner` and `--time-limit` options — `src/software_factory/cli.py` (FR-003) (pairs: T109)
- [ ] T111 [RED] Write failing test (parametrized, nothing created in each): a URL → `UNSUPPORTED_SOURCE`; a path outside the repo and a symlink → `INVALID_SOURCE`; a missing file → `SOURCE_NOT_FOUND`; a file of 256 KiB + 1 byte → `SOURCE_TOO_LARGE` (exactly 256 KiB is accepted) — `tests/unit/test_cli_parse.py::test_order_new_source_refusals` (FR-003; edge cases on the source)
- [ ] T112 [GREEN] Add the source checks — `src/software_factory/cli.py` (FR-003) (pairs: T111)
- [ ] T113 [RED] Write failing test (parametrized, nothing created in each): an empty `--from` file → `MISSING_FIELD` `brief`; no `--intent` → `MISSING_FIELD` `intent`; no `--verify` → `MISSING_FIELD` `verify`; no `--model` and none configured → `MISSING_FIELD` `model`; not a git repository and a repository with no commits → `INVALID_FIELD` `repo` — `tests/unit/test_cli_parse.py::test_order_new_field_refusals` (FR-003; edge cases on fields and repo)
- [ ] T114 [GREEN] Add the field and repository checks — `src/software_factory/cli.py` (FR-003) (pairs: T113)
- [ ] T115 [RED] Write failing test: `order seal ID` prints `order_id`, `status=sealed` and `request_hash`; a `--from` source holding a secret pattern is refused at seal exactly as a typed brief is (spec 001's code) — `tests/unit/test_cli_parse.py::test_order_seal_prints_hash_and_refuses_secrets` (FR-002; US1 scenario 2; edge case "secret pattern")
- [ ] T116 [GREEN] Implement `order seal` over `seal_order` — `src/software_factory/cli.py` (FR-002) (pairs: T115)

### User-scope settings

- [ ] T117 [RED] Write failing test (one case per R5 entry): `user_settings.conflicts(rules)` counts as a conflict `Bash`, `Bash(*)`, `Bash(sf:*)`, `Bash(sf order:*)`, `Bash(sf order dispatch:*)` and each wrapper rule `Bash(uv:*)`, `Bash(uv run:*)`, `Bash(uvx:*)`, `Bash(env:*)`, `Bash(bash:*)`, `Bash(sh:*)`, `Bash(zsh:*)`, `Bash(python:*)`, `Bash(python3:*)`, `Bash(xargs:*)`, `Bash(exec:*)`, `Bash(nohup:*)`, `Bash(timeout:*)`, `Bash(command:*)`, and not `Bash(ls:*)` or `Bash(git status:*)` — `tests/unit/test_user_settings.py::test_conflict_list` (FR-004)
- [ ] T118 [GREEN] Add the conflict constant and matcher — `src/software_factory/user_settings.py` (FR-004) (pairs: T117)
- [ ] T119 [RED] Write failing test: `user_settings.scan(pw_home, repo)` reads the user-scope `settings.json` under the password-database home (never `HOME`) and the repo's `.claude/settings.json` and `.claude/settings.local.json`, and reports whether the `ask` rule is present and whether any scope holds a conflicting `allow` — `tests/unit/test_user_settings.py::test_scan_reads_user_and_repo_scopes` (FR-004)
- [ ] T120 [GREEN] Add `scan` — `src/software_factory/user_settings.py` (FR-004) (pairs: T119)
- [ ] T121 [RED] Write failing test: `user_settings.install_ask_rule(pw_home)` creates the file if absent, otherwise merges `Bash(sf order dispatch:*)` into `permissions.ask` keeping every other key and the file's mode, through a temp file and rename; reports changed `true` then `false`; a symlinked file → `USER_SETTINGS_LINKED`, not replaced; a file changed between read and rename → `USER_SETTINGS_CHANGED`, abandoned; an existing conflicting `allow` → `PROMPT_RULE_CONFLICT`, file unchanged — `tests/unit/test_user_settings.py::test_install_ask_rule_outcomes` (FR-004)
- [ ] T122 [GREEN] Add `install_ask_rule` — `src/software_factory/user_settings.py` (FR-004) (pairs: T121)
- [ ] T123 [RED] Write failing test: `runner setup [--model M]` prints `runner_home`, `default_model`, `user_settings_changed` and `auth`; it exits 0 when created and authenticated and on a re-run with nothing changed; `RUNNER_AUTH_MISSING` prints the sign-in step verbatim (pinned to contracts/runner-hardening.md "Setup"); `RUNNER_PROBE_FAILED`, `RUNNER_HOME_UNSAFE`, `PROMPT_RULE_CONFLICT`, `USER_SETTINGS_LINKED` and `USER_SETTINGS_CHANGED` exit 2 — `tests/unit/test_cli_parse.py::test_runner_setup_fields_and_refusals` (FR-004, FR-009; US1 scenario 11)
- [ ] T124 [GREEN] Implement `runner setup` over `runner_home.setup` and `user_settings.install_ask_rule` — `src/software_factory/cli.py` (FR-009) (pairs: T123)
- [ ] T125 [SKIP-TDD: contract pin over T122 and T054, no new behaviour; the task includes a seeded fixture file with `Bash(uv run:*)` in `allow` and asserts the scan reports it] Write `tests/contract/test_no_dispatch_allow.py::test_no_shipped_or_written_allow`: no settings file in the repository, none written by `runner setup` against a temp home, and the per-order runner settings constant holds no `allow` that R5 counts as a conflict — `tests/contract/test_no_dispatch_allow.py` (FR-004)

### The dispatch gate

- [ ] T126 [RED] Write failing test (table): `SF_RUNNER_CONTEXT` set, a `HOME` other than the password-database home, and an ancestor process whose cwd is under the runner root each refuse `RUNNER_CONTEXT`, exit 2, with 0 status changes, 0 launches and the approval not consumed; an unreadable ancestry is not a marker — `tests/unit/test_cli_dispatch.py::test_runner_markers_refuse` (FR-004, SC-002; US2 scenario 5)
- [ ] T127 [GREEN] Add the marker checks, reusing `claude_local_control`'s `_parent_pid` and `_proc_directories`/`_lsof_directories` — `src/software_factory/cli_dispatch.py` (FR-004) (pairs: T126)
- [ ] T128 [RED] Write failing test (parametrized): no configured runner home → `RUNNER_HOME_UNSET`; a home holding `.ssh` → `RUNNER_HOME_UNSAFE`; the probe answering 401 → `RUNNER_AUTH_MISSING` with the sign-in step; the probe timing out → `RUNNER_PROBE_FAILED`; each exits 2 before any prompt, with no status change and the approval not consumed — `tests/unit/test_cli_dispatch.py::test_runner_home_and_probe_prechecks` (FR-004, FR-009; edge case "login has lapsed")
- [ ] T129 [GREEN] Add the runner-home and probe pre-checks — `src/software_factory/cli_dispatch.py` (FR-004) (pairs: T128)
- [ ] T130 [RED] Write failing test: with `CLAUDECODE=1`, the `ask` rule in user scope and no conflict, the source is `operator_prompt` and nothing is read from stdin; the `ask` rule missing, or a conflicting `allow` in user scope, the repo's `settings.json` or its `settings.local.json`, refuses `PROMPT_RULE_MISSING`, exit 2, nothing recorded — `tests/unit/test_cli_dispatch.py::test_operator_prompt_source_and_rule_checks` (FR-004, SC-002; US1 scenarios 3 and 11)
- [ ] T131 [GREEN] Add the Claude Code path over `user_settings.scan` — `src/software_factory/cli_dispatch.py` (FR-004) (pairs: T130)
- [ ] T132 [RED] Write failing test: with no `CLAUDECODE`, stdin and stdout terminals and the typed text equal to the order id, the source is `operator_terminal` and the prompt shows the order id and the first 12 hex characters of the sealed hash; typed text that differs, and a non-terminal stdin, each refuse `PROMPT_REQUIRED`, exit 2, nothing recorded — `tests/unit/test_cli_dispatch.py::test_operator_terminal_source` (FR-004, SC-002; US1 scenario 6)
- [ ] T133 [GREEN] Add the terminal path — `src/software_factory/cli_dispatch.py` (FR-004) (pairs: T132)
- [ ] T134 [RED] Write failing test: for an order that is not `sealed` (`sealed_hash` is `None`), steps 2 to 4 are skipped and the core's own refusal is printed: a second dispatch is `ALREADY_DISPATCHED` with nothing launched, a `draft` is `NOT_SEALED`, a `cancelled` one `ORDER_CANCELLED`, each with the core's `dispatch_refused` event; the marker check still runs first — `tests/unit/test_cli_dispatch.py::test_non_sealed_order_gets_the_core_refusal` (FR-004; US1 scenario 5)
- [ ] T135 [GREEN] Add step 0 and the `request_hash: None` call — `src/software_factory/cli_dispatch.py` (FR-004) (pairs: T134)
- [ ] T136 [RED] Write failing test: from a temp repo with the fake runner, `order new`, `order seal`, `order dispatch` (Claude Code path) take a brief to `running`, with 3 commands and the one `ask` prompt as the only approval; the dispatch prints `order_id`, `status` and `approval_source=operator_prompt` — `tests/integration/test_cli_journey.py::test_three_commands_one_prompt_to_running` (FR-004, SC-001; US1 scenario 3)
- [ ] T137 [GREEN] Wire `order dispatch` in `cli.py` to `cli_dispatch` and the core, building the runner from `config.json` (`runner_home`, `artefact_root`) with `root` the data dir from `config.data_dir`, never `Path.home()` — `src/software_factory/cli.py` (FR-004) (pairs: T136)

### `order status`, `teardown`, `cancel`, `list`

- [ ] T138 [RED] Write failing test (parametrized by status): `order status` resolves a `launching` order, observes a `running` one, verifies a finished one, tears down a `delivered`, `partial`, `failed` or `cancelled` one not yet released, and prints `order_id`, `status`, `last_event`, `last_event_at`, check counts by outcome once verified, and `teardown=done`; on `draft`, `sealed` and released orders the fake runner records 0 calls — `tests/integration/test_cli_journey.py::test_status_drives_the_core_by_state` (FR-005, SC-004; US1 scenarios 4 and 7)
- [ ] T139 [GREEN] Implement `order status` with actor `core` for `resolve` and `observe_order` — `src/software_factory/cli.py` (FR-005) (pairs: T138)
- [ ] T140 [RED] Write failing test: two `order status` calls on the same `running` order at once (threads, fake runner with a barrier) each exit 0 printing a status it observed, the core's claims let one observation commit, the book audit stays clean and no event is duplicated — `tests/integration/test_cli_journey.py::test_two_status_calls_at_once` (FR-005; edge case "two status commands at once")
- [ ] T141 [GREEN] Map the core's claim conflict (`StoreConflict` or the in-progress code) in `order status` to re-reading and printing the current status — `src/software_factory/cli.py` (FR-005) (pairs: T140)
- [ ] T142 [RED] Write failing test: a teardown refusal prints `teardown=refused:<code>` with the status and exits 2; a `failed` order whose reason is `RUNNER_HOME_UNSET`, `RUNNER_HOME_UNSAFE` or `RUNNER_AUTH_MISSING` prints `next=sf runner setup`; a `failed` order that never got a handle prints `teardown=n/a` and calls no teardown — `tests/integration/test_cli_journey.py::test_status_teardown_refusal_next_and_na` (FR-005; edge case "credentials file missing at launch")
- [ ] T143 [GREEN] Add the refusal, `next` and `n/a` fields — `src/software_factory/cli.py` (FR-005) (pairs: T142)
- [ ] T144 [RED] Write failing test: after a `TRANSCRIPT_NOT_SAVED` refusal, `order teardown ID` with the fake re-scripted to succeed prints `order_id` and the status and exits 0; while it still fails it prints the code and exits 2 — `tests/integration/test_cli_journey.py::test_teardown_command_retries` (FR-005a)
- [ ] T145 [GREEN] Implement `order teardown` over `teardown_order` — `src/software_factory/cli.py` (FR-005a) (pairs: T144)
- [ ] T146 [RED] Write failing test: cancelling a `sealed` and a `running` order prints `order_id` and `cancelled` (the running one stopped, transcripts saved, then released); a `delivered` and a `launching` order are refused `INVALID_TRANSITION`, exit 2, nothing changed, the `launching` one also printing that `order status` settles a launch first; a teardown failure after the cancel commits prints that code with `status=cancelled`, exit 2 — `tests/integration/test_cli_journey.py::test_cancel_outcomes` (FR-005b; US1 scenarios 8 and 10)
- [ ] T147 [GREEN] Implement `order cancel` over `cancel_order` — `src/software_factory/cli.py` (FR-005b) (pairs: T146)
- [ ] T148 [RED] Write failing test: with 3 orders in 2 repos, `order list` prints one line each (`order_id`, `repo`, `status`, `last_event_at` from the order's last event, including an event-only append after `updated_at`), newest first; `--repo` and `--status` filter; an empty store prints nothing and exits 0 — `tests/integration/test_cli_journey.py::test_list_filters_and_empty` (FR-005c; US1 scenario 9)
- [ ] T149 [GREEN] Implement `order list` over `list_orders` and `get_events` — `src/software_factory/cli.py` (FR-005c) (pairs: T148)

### `report week`

- [ ] T150 [RED] Write failing test: over a seeded 5-week event log and an injected clock and local zone, `report week` prints for the current ISO week (Monday 00:00 local to now) and the last full ISO week the counts of orders created, dispatched, `delivered`, `partial`, `failed` and `cancelled`, each equal to a hand count, and the last full week's dispatches against the target 3 — `tests/unit/test_cli_report.py::test_week_counts_match_hand_count` (FR-017, SC-005; US4 scenario 1)
- [ ] T151 [GREEN] Implement the ISO-week counts — `src/software_factory/cli_report.py` (FR-017) (pairs: T150)
- [ ] T152 [RED] Write failing test: a dispatch at exactly Monday 00:00 local counts in the week that starts then, one a microsecond earlier in the week before — `tests/unit/test_cli_report.py::test_monday_midnight_boundary` (FR-017; US4 scenario 2)
- [ ] T153 [GREEN] Make the week start inclusive — `src/software_factory/cli_report.py` (FR-017) (pairs: T152)
- [ ] T154 [RED] Write failing test (parametrized): first dispatch under 4 full weeks ago → `not yet evaluable`; 4 or more full weeks and 0 dispatches in each of the last 4 → `tripped`; otherwise `ok` — `tests/unit/test_cli_report.py::test_kill_rule` (FR-017; US4 scenario 3)
- [ ] T155 [GREEN] Add the kill rule — `src/software_factory/cli_report.py` (FR-017) (pairs: T154)
- [ ] T156 [RED] Write failing test: for orders dispatched in the two weeks, saved transcripts with 2 known denials, with none, and one not readable as a transcript, plus an order with no saved transcript, print `2`, `0`, `unknown` and `n/a`; a line over 1 MiB and a file over 64 MiB make the count `unknown`; no call content is printed — `tests/unit/test_cli_report.py::test_denied_call_counts` (FR-018; US4 scenario 4)
- [ ] T157 [GREEN] Add the bounded denied-call parser over `list_artefacts` and the artefact files — `src/software_factory/cli_report.py` (FR-018) (pairs: T156)
- [ ] T158 [RED] Write failing test: the report prints the number of orders that are `delivered`, `partial`, `failed` or `cancelled` and not yet torn down — `tests/unit/test_cli_report.py::test_not_torn_down_count` (FR-018)
- [ ] T159 [GREEN] Add the count and wire `report week` in `cli.py` — `src/software_factory/cli_report.py`, `src/software_factory/cli.py` (FR-018) (pairs: T158)
- [ ] T160 [VERIFY: check] The layer is green with 0 skipped (FR-001 to FR-007, FR-017, FR-018)
      check: `uv run pytest -q`
- [ ] T161 [VERIFY: check] The installed console script runs and prints usage (FR-001)
      check: `uv run sf --help`

---

## PR 6: Acceptance and measures (`007-order-cli-6-acceptance`)

**Goal**: the paid real-CLI acceptance run through `sf`, the 4-week measure queries, and SC coverage. Merge waits for one real run by Angel in the home repository (D24, not yet named).

- [ ] T162 [RED] Write failing test: the acceptance wrapper has an `sf` target that runs `acceptance/test_sf_real.py` with the config's runner home, and refuses without a configured runner home — `tests/unit/test_acceptance_wrapper.py::test_sf_target` (SC-001, SC-003)
- [ ] T163 [GREEN] Add the `sf` target — `scripts/acceptance_claude_local.py` (SC-001) (pairs: T162)
- [ ] T164 [SKIP-TDD: paid real-CLI test outside `testpaths`, run by Angel in T168] Write the real acceptance test: `sf order new`, `seal`, `dispatch`, `status` until terminal, `report week`, plus a verify-command probe for the FR-010 locations through `HOME` and an absolute-path read of the operator home, and one compound `cd x && sf order dispatch` attempt (R5) — `acceptance/test_sf_real.py`
- [ ] T165 [SKIP-TDD: docs only, no behaviour] Write the read-only SQL for the SC-001 median `created`→dispatch time and the SC-002 dispatch-source count over the first 4 weeks — `specs/007-order-cli/measures.md`
- [ ] T166 [RED] Write failing test: every 007 SC is mapped to an artifact in the SC coverage contract (SC-001 to SC-006) — `tests/contract/test_sc_coverage.py::test_007_success_criteria_are_mapped` (SC-001 to SC-006)
- [ ] T167 [GREEN] Add the 007 rows to the coverage map — `tests/support/coverage_map.py` (SC-001 to SC-006) (pairs: T166)
- [ ] T168 [VERIFY: attest] One paid acceptance run through `sf` in the home repository (SC-001, SC-002, SC-003, SC-004)
      attest: `specs/007-order-cli/acceptance-runs.md` entry with the date, order id, the dispatch event's `approval_source=operator_prompt`, the final status with its `settings` check row, the saved transcript count under `artefacts/<id>/transcripts/`, the probe result (0 of the FR-010 locations found through `HOME`), the absolute-path residual, R1 marker propagation, the R6 subagent layout and the compound-command result
- [ ] T169 [VERIFY: attest, after: merge] The first real order through `sf` in the home repository is dispatched within 7 days of PR 6 merging, the acceptance order not counting (SC-006)
      attest: order id and dispatch time from `sf order list`, appended to `specs/007-order-cli/acceptance-runs.md`
- [ ] T170 [VERIFY: attest, after: merge] After 4 weeks, the SC-001 median `created`→dispatch time is under 2 minutes and 0 dispatch events carry a source other than `operator_prompt` or `operator_terminal` (SC-001, SC-002)
      attest: the `measures.md` query outputs, appended to `specs/007-order-cli/acceptance-runs.md`
- [ ] T171 [VERIFY: check] The quickstart's automated checks pass (SC-005)
      check: `scripts/quickstart_check.sh`

---

## Dependencies

- PR 1 → PR 2 → PR 3 → PR 4 → PR 5 → PR 6, each on the one below (gh stack). PR 1 merges before any layer that adds the entry point (FR-020).
- Inside each PR, every `[GREEN]` follows its `(pairs:)` `[RED]`; slices run top to bottom. Across slices: PR 3's launch slice needs the runner-home slice (`check`, `check_credentials`); PR 4's adapter slice needs `Saved` (T073); PR 5's dispatch gate needs `user_settings.scan` (T120) and PR 3's `probe` (T044).
- Between PR 2 and PR 5 no shipped path records a new approval source: the core requires one and only tests pass it.

## Parallel opportunities

- PR 3: the configuration slice and the runner-home slice touch different files (`config.py`, `runner_home.py`) and can run in parallel; the verifier slice (`local_git.py`) is independent of the launch slice.
- PR 5: the `report week` slice (`cli_report.py`) and the user-scope settings slice (`user_settings.py`) are independent of each other and of the dispatch gate.

## Implementation strategy

MVP is PR 1 to PR 5: after PR 5 Angel can place, dispatch, observe and tear down an order from Claude Code under a hardened runner home, with transcripts kept. PR 6 proves it with one paid run and starts the 4-week measures.
