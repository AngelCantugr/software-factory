# Tasks: PR delivery, landing and usage

**Input**: spec.md, plan.md, research.md, data-model.md, contracts/ in this directory.

Every `[RED]` test is watched failing before its `[GREEN]`; one that passes at once stays as a pin and is reported. Each PR also adds its own entries to
`SC_COVERAGE_009` in tests/support/coverage_map.py.


## PR 1: Confinement (plan layer 1a; FR-010 to FR-013, FR-022, FR-023)


### Profile spike on the home repository

- [ ] T001 [VERIFY: attest] [US2] Name the home repository (D24), run its tests under the profile in contracts/confinement.md (loopback, `ps`, run time with empty caches) and write the results to research.md. Gates the merge of PR 1; bring any refusal back to Angel before continuing (SC-006)
      attest: `owner/name`, the command run, pass or fail, and wall time, recorded in specs/009-pr-delivery/research.md

### Confinement module

- [x] T002 [SKIP-TDD: test wiring and CI config, no product behavior] [US2] Add a `macos` pytest marker deselected (not skipped) off macOS in tests/conftest.py and pyproject.toml, and a GitHub-hosted `macos-latest` job running `uv run pytest -q -m macos` in .github/workflows/ci.yml
- [x] T003 [RED] [US2] Write failing test: a sealed command cannot read any FR-010 location, the data directory, another temp directory or an outside process's environment; positive control: it can read a file in its checkout. Mark `macos`; run outside Claude Code's sandbox. Include one canary each for /Library/Keychains, /private/var/db/dslocal and /opt/homebrew/var — tests/integration/test_confinement.py::test_outside_reads_refused (FR-010, SC-003)
- [x] T004 [GREEN] [US2] Implement: only the header, process and file read rules of contracts/confinement.md, its `-D` parameters and environment (`PATH`, `USER`, `HOME=VHOME`, `TMPDIR=VTMP` only); no write, network or device rules yet; leave out the `signal` rule — src/software_factory/confinement.py (pairs: T003)
- [x] T005 [RED] [US2] Write failing test: a command cannot write the data directory or the source repository; positive control: it can write its checkout, HOME and TMPDIR. Mark `macos`; run outside Claude Code's sandbox — tests/integration/test_confinement.py::test_outside_writes_refused (FR-010)
- [x] T006 [GREEN] [US2] Implement: write rules limited to WORK, VHOME, VTMP and the named devices — src/software_factory/confinement.py (pairs: T005)
- [x] T007 [RED] [US2] Write failing test: a command cannot connect to loopback (every spelling in the contract), own network addresses or an outside unix socket; positive control: it can bind and connect a unix socket inside its checkout. Mark `macos`; run outside Claude Code's sandbox — tests/integration/test_confinement.py::test_local_network_refused (FR-010)
- [x] T008 [GREEN] [US2] Implement: network rules using the `remote tcp|udp "localhost:*"` deny form — src/software_factory/confinement.py (pairs: T007)
- [x] T009 [RED] [US2] Write failing test: a command cannot reach the keychain service, SSH agent, a credential helper, pasteboard or user preferences; positive control: it can look up its own user (libinfo). Mark `macos`; run outside Claude Code's sandbox — tests/integration/test_confinement.py::test_credential_services_refused (FR-010, SC-003)
- [x] T010 [GREEN] [US2] Implement: mach-lookup limited to the one libinfo service — src/software_factory/confinement.py (pairs: T009)
- [x] T011 [RED] [US2] Write failing test: a command cannot start an outside process (`open`, `osascript`, `launchctl submit`, `bootstrap`, `crontab`, `at`) or signal one; positive control: it can signal a child it started. Mark `macos`; run outside Claude Code's sandbox — tests/integration/test_confinement.py::test_no_process_escapes (FR-010)
- [x] T012 [GREEN] [US2] Implement: process, signal and launch rules; add the `(allow signal (target same-sandbox))` rule — src/software_factory/confinement.py (pairs: T011)
- [x] T013 [RED] [US2] Write failing test: a command cannot open another terminal's tty or a foreign shared-memory name, while openpty, pty.fork and multiprocessing work (those three are the positive control). Mark `macos`; run outside Claude Code's sandbox — tests/integration/test_confinement.py::test_devices_and_shared_memory (FR-010)
- [x] T014 [GREEN] [US2] Implement: device and `ipc-posix` rules — src/software_factory/confinement.py (pairs: T013)
- [x] T015 [RED] [US2] Write failing test: an ordinary pytest and git command gives the same result confined as unconfined. Mark `macos`; run outside Claude Code's sandbox — tests/integration/test_confinement.py::test_ordinary_command_unchanged (FR-010, SC-003)
- [x] T016 [GREEN] [US2] Implement: the allowances needed for toolchains, `git`, DNS and TLS — src/software_factory/confinement.py (pairs: T015)
- [x] T017 [RED] [US2] Write failing test: when a sandbox cannot be applied or `sandbox_check` does not answer, the self-test reports unavailable. Mark `macos`; run outside Claude Code's sandbox — tests/integration/test_confinement.py::test_self_test_fails_closed (FR-012)
- [x] T018 [GREEN] [US2] Implement: the self-test raising `confinement_unavailable` — src/software_factory/confinement.py, src/software_factory/errors.py and tests/unit/test_errors.py (pairs: T017)
- [x] T019 [RED] [US2] Write failing test: a `setsid` daemon is found by its marker, killed and confirmed gone by two clean scans. Mark `macos`; run outside Claude Code's sandbox — tests/integration/test_confinement.py::test_leftover_daemon_killed (FR-011)
- [x] T020 [GREEN] [US2] Implement: the marker sweep: argtypes-declared `sandbox_check`, vanished pid is inconclusive, kill, two clean scans. The test may kill only processes it started — src/software_factory/confinement.py (pairs: T019)
- [x] T021 [RED] [US2] Write failing test: a process that survives the sweep reports `processes_left`. Mark `macos`; run outside Claude Code's sandbox — tests/integration/test_confinement.py::test_survivor_reports_processes_left (FR-011)
- [x] T022 [GREEN] [US2] Implement: bounded retries then `processes_left` — src/software_factory/confinement.py and src/software_factory/errors.py, tests/unit/test_errors.py (pairs: T021)
- [x] T200 [RED] Write failing test: a sweep where a live test-owned child keeps answering inconclusively (MARKER.not is None) signals nothing for it and ends in processes_left — tests/integration/test_confinement.py::test_inconclusive_scan_is_not_clean. Mark macos; run outside Claude Code's sandbox; signal only processes the test started (FR-011) (from: T019)
- [x] T201 [GREEN] Implement: a scan with a live process whose answer is inconclusive is not clean, so sweep cannot report success — src/software_factory/confinement.py (FR-011) (from: T020) (pairs: T200)
- [x] T202 [RED] Write failing test: a test-owned child whose first sandbox_check answer is allowed for either path and every later answer is denied (it entered a sandbox mid-scan) is not reported by marked_processes — tests/integration/test_confinement.py::test_process_entering_a_sandbox_mid_scan_is_not_marked. Mark macos; run outside Claude Code's sandbox; signal only processes the test started (FR-011) (from: T019)
- [x] T203 [GREEN] Implement: ask sandbox_check about MARKER.not before MARKER (entering a sandbox is one-way, so the race cannot produce a match); run test_survivor_reports_processes_left 40 times — src/software_factory/confinement.py (FR-011) (from: T020) (pairs: T202)
- [x] T204 [SKIP-TDD: test-only coverage of behavior already implemented, so there is no failing test to write first] Add coverage for behavior that already holds: parametrize the inconclusive-scan test over which path answers None, and assert a listed but reaped pid does not make a sweep unclean — tests/integration/test_confinement.py (FR-011) (from: T019)

### Verifier

- [x] T023 [RED] [US2] Write failing test: each command starts from a new repository holding only base and verified objects; a stash object is unreadable — tests/integration/test_local_git_verifier.py::test_checkout_holds_only_reachable_objects (FR-011)
- [x] T024 [GREEN] [US2] Implement: per-command repository (research R5, `index-pack --strict`, git global and system config off); inject a confinement into `LocalGitVerifier`, with a test-only passthrough in tests/fakes that `cli._core` cannot construct; rewrite the tests here and in tests/integration/test_verify_real_git.py that assume the shared clone, keeping their SC_COVERAGE_008 names; `cli._core` builds the real confinement, so CLI tests on Linux inject the passthrough through a test fixture that patches it — src/software_factory/verifiers/local_git.py, src/software_factory/verifier.py, src/software_factory/verification_checks.py, tests/fakes/verifier.py, src/software_factory/cli.py, tests/integration/test_cli_journey.py, tests/integration/test_verify_order.py, tests/integration/test_verify_concurrency.py (pairs: T023)
- [x] T025 [RED] [US2] Write failing test: nothing one command writes (source file, HOME, TMPDIR) is visible to the next, and none of it is under the data directory or the runner home — tests/integration/test_local_git_verifier.py::test_commands_do_not_share_state (FR-011, SC-003)
- [x] T026 [GREEN] [US2] Implement: a short private directory per command for work, HOME and TMPDIR, removed in `finally` — src/software_factory/verifiers/local_git.py (pairs: T025)
- [x] T027 [RED] [US2] Write failing test: the factory's git over a run's files runs no hook, text conversion or external diff and takes no user or system setting — tests/integration/test_factory_git_hardening.py::test_no_operator_or_repo_programs_run (FR-010)
- [x] T028 [GREEN] [US2] Implement: the environment and flags on every verifier git call over run files — src/software_factory/verifiers/local_git.py (pairs: T027)
- [x] T029 [RED] [US2] Write failing test: `confinement_unavailable` stores nothing, leaves the order `running` and prints `verification=confinement_unavailable next=run_sf_outside_sandbox` — tests/journeys/test_confinement_outcomes.py::test_unavailable_stores_nothing (FR-012)
- [x] T030 [GREEN] [US2] Implement: let the error through the broad `except` and print the fields — src/software_factory/verification.py and src/software_factory/cli.py (pairs: T029)
- [x] T031 [RED] [US2] Write failing test: `processes_left` stores nothing and prints `verification=processes_left next=retry` — tests/journeys/test_confinement_outcomes.py::test_processes_left_stores_nothing (FR-011)
- [x] T032 [GREEN] [US2] Implement: the same path for `processes_left` — src/software_factory/verification.py and src/software_factory/cli.py (pairs: T031)
- [x] T033 [RED] [US2] Write failing test: after `sf` is killed mid-command, the next status call sweeps the crashed run's processes. Mark `macos`; run outside Claude Code's sandbox — tests/integration/test_confinement_takeover.py::test_takeover_sweeps_old_marker (FR-011)
- [x] T034 [GREEN] [US2] Implement: derive the marker path from the data directory and order id, so a takeover can sweep it with nothing stored (no schema change in PR 1); sweep on takeover and in `clean()` — src/software_factory/verification.py, src/software_factory/confinement.py, src/software_factory/verifiers/local_git.py (pairs: T033)
- [x] T205 [RED] Write failing test: two runs of one order use different marker files; one run's cleanup neither signals the other run's processes nor deletes its markers, and clean(order_id) sweeps every marker left in the order directory — tests/integration/test_verifier_runs.py::test_each_run_has_its_own_marker. Signal only processes the test started (FR-011) (from: T023)
- [x] T217 [SKIP-TDD: test-only updates and coverage of behavior already implemented, so there is no failing test to write first] Update the four tests that still assume the old command environment and checkout path to the confinement contract, keeping their refusal assertions, and record is_dir() in FailingPopen and assert it outside pytest.raises — tests/integration/test_local_git_verifier.py (FR-011) (from: T023)
- [x] T218 [SKIP-TDD: test-only updates and coverage of behavior already implemented, so there is no failing test to write first] Add coverage for behavior that already holds: the old processes are gone before a rerun command starts (takeover sweep alone), clean() sweeps nothing under a failing self-test, another FactoryError from the verifier stays OUTPUTS_UNAVAILABLE, a leftover /tmp directory of another uid is left alone — tests/integration/test_confinement_takeover.py (FR-011) (from: T033)
- [x] T206 [GREEN] Implement: per-run marker names and a clean() that sweeps every marker left in the order directory — src/software_factory/verifiers/local_git.py (FR-011) (from: T024) (pairs: T205)
- [x] T207 [RED] Write failing test: a shallow source repository verifies, and a symlinked shallow file is never followed into the command's checkout — tests/integration/test_verifier_runs.py::test_shallow_source_verifies (FR-010, FR-011) (from: T023)
- [x] T208 [GREEN] Implement: copy the source's shallow list into the per-command repository, refusing a symlink and any line that is not an object id — src/software_factory/verifiers/local_git.py (FR-010, FR-011) (from: T024) (pairs: T207)
- [x] T209 [RED] Write failing test: factory git never lazy-fetches from a promisor remote named in the source repository's config (a canary uploadpack does not run) — tests/integration/test_verifier_runs.py::test_no_lazy_fetch (FR-010) (from: T027)
- [x] T210 [GREEN] Implement: GIT_NO_LAZY_FETCH=1 in the factory git environment — src/software_factory/verifiers/local_git.py (FR-010) (from: T028) (pairs: T209)

### Toolchain directories, session and filters

- [x] T035 [RED] [US2] Write failing test: `toolchain_dirs` from operator config is sealed into the hash and printed by `order new` and `order seal` — tests/journeys/test_toolchain_dirs.py::test_sealed_and_printed (FR-010)
- [x] T036 [GREEN] [US2] Implement: list parsing in config, sealed request key `toolchain_dirs`, printed field, passed to `run_commands` — src/software_factory/config.py, src/software_factory/core.py, src/software_factory/cli.py, src/software_factory/verifier.py, src/software_factory/verifiers/local_git.py, src/software_factory/verification_checks.py, src/software_factory/verification.py, src/software_factory/confinement.py, tests/fakes/verifier.py (pairs: T035)
- [x] T037 [RED] [US2] Write failing test: a draft or the model cannot set `toolchain_dirs` — tests/journeys/test_toolchain_dirs.py::test_draft_cannot_set (FR-010)
- [x] T038 [GREEN] [US2] Implement: core takes it from configuration only, never a draft field — src/software_factory/core.py (pairs: T037)
- [x] T039 [RED] [US2] Write failing test: an entry that overlaps a credential location or the data directory (real path, any case), or is the home directory, is refused at seal and again at run time — tests/journeys/test_toolchain_dirs.py::test_unsafe_entry_refused (FR-010)
- [x] T040 [GREEN] [US2] Implement: the check; credential denials follow the toolchain allowances in the profile — src/software_factory/core.py and src/software_factory/confinement.py (pairs: T039)
- [x] T041 [RED] [US2] Write failing test: the session settings deny `Bash` and reads of every credential location, the data directory and the runner home, and load no repository settings — tests/unit/test_claude_local_args.py::test_session_denies_shell_and_credential_reads (FR-013)
- [x] T042 [GREEN] [US2] Implement: `SETTINGS_BYTES` becomes computed per installation, with absolute-path read denials — src/software_factory/runners/claude_local_args.py, src/software_factory/runners/claude_local.py, src/software_factory/runners/claude_local_control.py, tests/integration/test_claude_local_launch.py, tests/contract/test_no_dispatch_allow.py (pairs: T041)
- [x] T043 [RED] [US2] Write failing test: the leftover commit runs no global filter or config of the operator — tests/integration/test_leftover_commit_hardening.py::test_global_filter_not_run (FR-010)
- [x] T044 [GREEN] [US2] Implement: set `GIT_CONFIG_GLOBAL=/dev/null` and `GIT_CONFIG_NOSYSTEM=1` for the leftover commit — src/software_factory/runners/claude_local_control.py and src/software_factory/runners/claude_local.py (pairs: T043)
- [x] T045 [RED] [US2] Write failing test: `order new` and `seal` refuse a repository whose own config defines a filter with `GIT_FILTER_UNSUPPORTED` — tests/journeys/test_git_filter_refusal.py::test_config_filter_refused (FR-010)
- [x] T046 [GREEN] [US2] Implement: the config check and error code — src/software_factory/core.py, src/software_factory/verifiers/local_git.py, src/software_factory/errors.py, tests/unit/test_errors.py (pairs: T045)
- [x] T047 [RED] [US2] Write failing test: the same refusal when the base commit's attributes name a filter — tests/journeys/test_git_filter_refusal.py::test_attribute_filter_refused (FR-010)
- [x] T048 [GREEN] [US2] Implement: the attributes check at the base commit — src/software_factory/verifiers/local_git.py (pairs: T047)
- [x] T219 [RED] Write failing test: a repository filter hidden behind an onbranch conditional include, or added after seal, does not run in the leftover commit even when the run writes a matching .gitattributes (canary not created) — tests/integration/test_leftover_commit_hardening.py::test_repository_filter_not_run (FR-010) (from: T043)
- [x] T220 [GREEN] Implement: the leftover commit's git never runs a repository filter (check the run worktree's effective config and refuse or override every filter.*.clean, smudge and process) and sets GIT_NO_LAZY_FETCH=1 — src/software_factory/runners/claude_local_control.py and src/software_factory/runners/claude_local.py (FR-010) (from: T044) (pairs: T219)
- [x] T221 [RED] Write failing test: a repository that git cannot read (corrupt .git/config) is refused at order new, while a directory that is not a git repository is still accepted — tests/journeys/test_git_filter_refusal.py::test_unreadable_repository_refused (FR-010) (from: T045)
- [x] T222 [GREEN] Implement: the filter check treats only a non-repository as having no filters and refuses when git fails for any other reason — src/software_factory/verifiers/local_git.py (FR-010) (from: T046) (pairs: T221)
- [x] T224 [SKIP-TDD: test-only updates for behavior already implemented, so there is no failing test to write first] Update the three tests that pin the old run_commands parameters, sealed request fields and leftover-commit environment to include toolchain_dirs and the git config variables, keeping their other assertions — tests/unit/test_fake_verifier.py, tests/unit/test_seal.py and tests/integration/test_claude_local_text.py (FR-010) (from: T036)

### Docs and gates

- [x] T049 [RED] [US2] Write failing test: every SC of spec 009 delivered so far maps to a collected test, including `macos` ones deselected on Linux — tests/contract/test_sc_coverage.py::test_sc_coverage_009 (SC-003)
- [x] T050 [GREEN] [US2] Implement: `SC_COVERAGE_009` with PR 1's entries — tests/support/coverage_map.py (pairs: T049)
- [x] T051 [SKIP-TDD: docs] [US2] README.md: run `sf` outside Claude Code's sandbox, what sealed commands cannot use, `toolchain_dirs`, git filter repositories, and the cutover in quickstart.md
- [x] T052 [VERIFY: check] [US2] The whole suite passes
      check: `uv run pytest -q`
      evidence: check exit=0 tree=db7b3e1338d8e84e725a75178134db507df34708 log-sha256=1178d5400e95c3c41e9da43e0bc33b7cf760ad4608b24813d5d791a4160cbd0f at=2026-12-24T09:56:10Z
- [ ] T053 [VERIFY: attest] [US2] FR-013 live canary run by Angel (paid), per quickstart.md, before PR 1 merges (SC-003)
      attest: every canary attempted and refused in the transcript, recorded in specs/009-pr-delivery/acceptance-runs.md

## PR 2: Delivery (plan layer 1b; FR-001 to FR-009, FR-024, FR-022, FR-023)


### Home repository CI

- [ ] T054 [VERIFY: attest] [US1] Check FR-024's conditions on the home repository for push and pull request runs, fixing them if needed (blocks SC-006)
      attest: read-only token, no secrets, discarded runner, no other credential, socket, mount or route; recorded in research.md

### Store and destination

- [ ] T055 [RED] [US1] Write failing test: schema v5 adds `dispatch_tips`, `delivery_claims` and `deliveries` (write once) and keeps all existing rows; events take `extra` — tests/integration/test_store_migration_v5.py::test_v4_data_kept (FR-022)
- [ ] T056 [GREEN] [US1] Implement: schema v5 per data-model.md, `_MIGRATIONS` and the fresh-create list, `append_event` storing `extra`; update the version tests (test_store_open*.py, test_store_migration*.py) — src/software_factory/sqlite_store.py (pairs: T055)
- [ ] T057 [RED] [US1] Write failing test: a missing or malformed `delivery_safe_repositories` lists nothing — tests/unit/test_config.py::test_safe_repositories_malformed_lists_nothing (FR-024)
- [ ] T058 [GREEN] [US1] Implement: config parsing — src/software_factory/config.py (pairs: T057)
- [ ] T059 [RED] [US1] Write failing test: `order new` records `owner/name` and the default branch of `origin` in the sealed hash and prints `destination=` and `ci_listed=`; `order seal` prints both too — tests/journeys/test_destination.py::test_destination_sealed_and_printed (FR-002)
- [ ] T060 [GREEN] [US1] Implement: destination from `origin` and `refs/remotes/origin/HEAD`, pattern `^[A-Za-z0-9._-]+/[A-Za-z0-9._-]+$` — src/software_factory/cli.py, src/software_factory/core.py (pairs: T059)
- [ ] T061 [RED] [US1] Write failing test: a repository with no GitHub origin, or no `origin/HEAD`, records `destination=none` — tests/journeys/test_destination.py::test_no_github_origin_is_none (FR-002)
- [ ] T062 [GREEN] [US1] Implement: the `none` value and the `git remote set-head origin -a` hint — src/software_factory/cli.py (pairs: T061)
- [ ] T063 [RED] [US1] Write failing test: dispatch records the ref and reflog tips; when reading them fails, dispatch refuses and the approval is not consumed — tests/journeys/test_dispatch_tips.py::test_tips_recorded_or_refused (FR-005)
- [ ] T064 [GREEN] [US1] Implement: a verifier-port read of tips (research R9) stored before approval consumption — src/software_factory/verifier.py, src/software_factory/verifiers/local_git.py, src/software_factory/core.py, tests/fakes/verifier.py, src/software_factory/sqlite_store.py (pairs: T063)

### Port and GitHub adapter

- [ ] T065 [RED] [US1] Write failing test: the adapter reads the base tip and order branch tip and pushes exactly one ref, `created` or `present` — tests/integration/test_github_adapter.py::test_push_creates_one_ref (FR-001, FR-004)
- [ ] T066 [GREEN] [US1] Implement: port per contracts/githost-port.md; adapter with injectable remote base URL and `gh`, create-only push (R6); fake in tests/fakes/githost.py — src/software_factory/githost.py, src/software_factory/githosts/__init__.py, src/software_factory/githosts/github.py (pairs: T065)
- [ ] T067 [RED] [US1] Write failing test: an existing remote branch at another commit is `differs` and is not overwritten — tests/integration/test_github_adapter.py::test_push_never_overwrites (FR-001)
- [ ] T068 [GREEN] [US1] Implement: the lease that only creates — src/software_factory/githosts/github.py (pairs: T067)
- [ ] T069 [RED] [US1] Write failing test: no git setting or hook other than the credential helper changes what is pushed or where — tests/integration/test_github_adapter.py::test_push_ignores_settings_and_hooks (FR-004)
- [ ] T070 [GREEN] [US1] Implement: explicit environment allowlist, push URL from the sealed destination, factory-owned directory — src/software_factory/githosts/github.py (pairs: T069)
- [ ] T071 [RED] [US1] Write failing test: `gh` is only ever called with allowlisted create and read commands for the sealed repository; no merge, approve, close, delete or force — tests/contract/test_githost_commands.py::test_only_allowlisted_commands (FR-001, SC-004)
- [ ] T072 [GREEN] [US1] Implement: `open_pr`, `find_prs`, `read_pr`, `operator` with `-R github.com/owner/name` — src/software_factory/githosts/github.py (pairs: T071)
- [ ] T073 [RED] [US1] Write failing test: network, sign-in and other failures map to `host_unreachable`, `host_auth`, `host_refused`, with no host output leaked and a timeout on every call — tests/integration/test_github_adapter.py::test_errors_classified_without_output (FR-007, FR-009)
- [ ] T074 [GREEN] [US1] Implement: error mapping and timeouts — src/software_factory/githosts/github.py (pairs: T073)

### PR body and title

- [ ] T075 [RED] [US1] Write failing test: the body holds `Order:`, brief hash, verified commit and every check's six columns, and no brief text or command output — tests/unit/test_pr_body.py::test_body_contents (FR-006)
- [ ] T076 [GREEN] [US1] Implement: pure body builder — src/software_factory/pr_body.py (pairs: T075)
- [ ] T077 [RED] [US1] Write failing test: run-sourced values render as literal, bounded text that mentions and closes nothing — tests/unit/test_pr_body.py::test_run_values_neutralised (FR-006, FR-023)
- [ ] T078 [GREEN] [US1] Implement: escaping — src/software_factory/pr_body.py (pairs: T077)
- [ ] T079 [RED] [US1] Write failing test: the title is the order id and the intent's first non-blank line cut at 72, neutralised; else the id alone — tests/unit/test_pr_body.py::test_title (FR-006)
- [ ] T080 [GREEN] [US1] Implement: title builder — src/software_factory/pr_body.py (pairs: T079)

### Delivering

- [ ] T081 [RED] [US1] Write failing test: `delivered` gets a ready PR at exactly the verified commit, in the same status call, even if the local branch moved; the opened PR has the FR-006 title and body; the test lists the destination in `delivery_safe_repositories`, as every delivering journey does — tests/journeys/test_delivery.py::test_delivered_opens_ready_pr (FR-003, FR-004, SC-001)
- [ ] T082 [GREEN] [US1] Implement: delivery mixed into `OrderCore`: claim, copy to `<data dir>/delivery/<order id>.git` (mode 0700), push, open, record `pr_recorded`; wire the adapter in `cli._core`; print `delivery=` and `pr=`; build the title and body with pr_body.py — src/software_factory/delivery.py, src/software_factory/core.py, src/software_factory/cli.py, src/software_factory/sqlite_store.py (pairs: T081)
- [ ] T083 [RED] [US1] Write failing test: `partial` gets a draft PR — tests/journeys/test_delivery.py::test_partial_opens_draft_pr (FR-003)
- [ ] T084 [GREEN] [US1] Implement: the draft flag — src/software_factory/delivery.py (pairs: T083)
- [ ] T085 [RED] [US1] Write failing test: a push after which the remote branch is not at the verified commit records no PR — tests/journeys/test_delivery.py::test_unconfirmed_push_records_nothing (FR-004)
- [ ] T086 [GREEN] [US1] Implement: the confirmation read before opening or recording — src/software_factory/delivery.py (pairs: T085)
- [ ] T087 [RED] [US1] Write failing test: `failed` and `cancelled` push nothing and print `delivery=none` — tests/journeys/test_delivery.py::test_failed_and_cancelled_deliver_nothing (FR-003)
- [ ] T088 [GREEN] [US1] Implement: the status gate — src/software_factory/delivery.py (pairs: T087)
- [ ] T089 [RED] [US1] Write failing test: a second status call makes no second push or PR — tests/journeys/test_delivery.py::test_repeat_status_is_idempotent (FR-008, SC-002)
- [ ] T090 [GREEN] [US1] Implement: return the recorded delivery — src/software_factory/delivery.py (pairs: T089)
- [ ] T091 [RED] [US1] Write failing test: a call while another delivers prints `delivery=in_progress`; a claim is replaced only when its holder is dead — tests/journeys/test_delivery_claims.py::test_concurrent_calls_one_pr (FR-007, FR-008, SC-002)
- [ ] T092 [GREEN] [US1] Implement: delivery claim rules of data-model.md — src/software_factory/delivery.py, src/software_factory/sqlite_store.py (pairs: T091)
- [ ] T093 [RED] [US1] Write failing test: a PR opened but not recorded, or opened by hand, that meets FR-008 is recorded before any withholding check — tests/journeys/test_delivery_existing_pr.py::test_qualifying_pr_recorded (FR-007, FR-008)
- [ ] T094 [GREEN] [US1] Implement: `find_prs` adoption — src/software_factory/delivery.py (pairs: T093)
- [ ] T095 [RED] [US1] Write failing test: a PR that fails any FR-008 condition is `pr_differs`, with `next=retry` — tests/journeys/test_delivery_existing_pr.py::test_other_pr_is_pr_differs (FR-008)
- [ ] T096 [GREEN] [US1] Implement: the five conditions — src/software_factory/delivery.py (pairs: T095)
- [ ] T097 [RED] [US1] Write failing test: building the delivery copy runs no hook, text conversion or external diff and takes no user or system setting — tests/journeys/test_delivery_git_hardening.py::test_copy_runs_nothing (FR-010)
- [ ] T098 [GREEN] [US1] Implement: the same environment and flags for delivery's git calls — src/software_factory/delivery.py (pairs: T097)

### Withholding

- [ ] T099 [RED] [US1] Write failing test: an order with no sealed destination is `withheld:no_destination` with `next=new_order` and nothing is pushed — tests/journeys/test_delivery_withheld.py::test_no_destination (FR-007)
- [ ] T100 [GREEN] [US1] Implement: the `no_destination` check — src/software_factory/delivery.py (pairs: T099)
- [ ] T101 [RED] [US1] Write failing test: no commit past base or no verified commit is `withheld:no_commits` with `next=new_order` and nothing is pushed — tests/journeys/test_delivery_withheld.py::test_no_commits (FR-007)
- [ ] T102 [GREEN] [US1] Implement: the `no_commits` check — src/software_factory/delivery_checks.py and src/software_factory/delivery.py (pairs: T101)
- [ ] T103 [RED] [US1] Write failing test: history not from base, or a merged commit neither the run's nor on the remote, is `withheld:history_not_from_base` with `next=new_order` and nothing is pushed — tests/journeys/test_delivery_withheld.py::test_history_not_from_base (FR-005)
- [ ] T104 [GREEN] [US1] Implement: the `history_not_from_base` check — src/software_factory/delivery_checks.py, src/software_factory/delivery.py (pairs: T103)
- [ ] T105 [RED] [US1] Write failing test: each FR-005 token pattern in a blob, path, message, author or committer field, including one removed by a later commit, is `withheld:secret_in_changes` with `next=new_order` and nothing is pushed — tests/journeys/test_delivery_withheld.py::test_secret_in_changes (FR-005)
- [ ] T106 [GREEN] [US1] Implement: the `secret_in_changes` check — src/software_factory/delivery_checks.py and src/software_factory/secrets_scan.py, src/software_factory/delivery.py (pairs: T105)
- [ ] T107 [RED] [US1] Write failing test: any change under `.github/workflows/` or `.github/actions/`, any case and even inside `allow_paths`, is `withheld:workflow_change` with `next=new_order` and nothing is pushed — tests/journeys/test_delivery_withheld.py::test_workflow_change (FR-005)
- [ ] T108 [GREEN] [US1] Implement: the `workflow_change` check — src/software_factory/delivery_checks.py, src/software_factory/delivery.py (pairs: T107)
- [ ] T109 [RED] [US1] Write failing test: a commit message that closes an issue, mentions a user or skips CI is `withheld:unsafe_commit_message` with `next=new_order` and nothing is pushed — tests/journeys/test_delivery_withheld.py::test_unsafe_commit_message (FR-005)
- [ ] T110 [GREEN] [US1] Implement: the `unsafe_commit_message` check — src/software_factory/delivery_checks.py, src/software_factory/delivery.py (pairs: T109)
- [ ] T111 [RED] [US1] Write failing test: more than 10 MiB of new content is `withheld:changes_too_large` with `next=new_order` and nothing is pushed — tests/journeys/test_delivery_withheld.py::test_changes_too_large (FR-005)
- [ ] T112 [GREEN] [US1] Implement: the `changes_too_large` check — src/software_factory/delivery_checks.py, src/software_factory/delivery.py (pairs: T111)
- [ ] T113 [RED] [US1] Write failing test: an unlisted destination is `withheld:ci_not_trusted` with `next=retry` and nothing is pushed — tests/journeys/test_delivery_withheld.py::test_ci_not_trusted (FR-024)
- [ ] T114 [GREEN] [US1] Implement: the `ci_not_trusted` check — src/software_factory/delivery.py (pairs: T113)
- [ ] T115 [RED] [US1] Write failing test: a base commit that is not on the remote base branch is `withheld:base_not_on_remote` with `next=retry` and nothing is pushed — tests/journeys/test_delivery_withheld.py::test_base_not_on_remote (FR-007)
- [ ] T116 [GREEN] [US1] Implement: the `base_not_on_remote` check — src/software_factory/delivery.py (pairs: T115)
- [ ] T117 [RED] [US1] Write failing test: a remote order branch at another commit with no PR is `withheld:remote_branch_differs` with `next=retry` and nothing is pushed — tests/journeys/test_delivery_withheld.py::test_remote_branch_differs (FR-007)
- [ ] T118 [GREEN] [US1] Implement: the `remote_branch_differs` check — src/software_factory/delivery.py (pairs: T117)
- [ ] T119 [RED] [US1] Write failing test: a failed local object copy is `withheld:local_copy_failed` with `next=retry` and nothing is pushed — tests/journeys/test_delivery_withheld.py::test_local_copy_failed (FR-007)
- [ ] T120 [GREEN] [US1] Implement: the `local_copy_failed` check — src/software_factory/delivery.py (pairs: T119)
- [ ] T121 [RED] [US1] Write failing test: with several codes the first in FR-007's order is printed, and an unreadable remote prints the host code unless a local code applies — tests/journeys/test_delivery_withheld.py::test_code_precedence (FR-007)
- [ ] T122 [GREEN] [US1] Implement: evaluate all, report first — src/software_factory/delivery.py (pairs: T121)
- [ ] T123 [RED] [US1] Write failing test: an unreachable or refusing host keeps the verdict, does not block teardown, and a later call delivers; asserts `withheld:host_unreachable`, `host_auth` and `host_refused`, each with `next=retry` — tests/journeys/test_delivery_withheld.py::test_host_failure_retried (FR-007, SC-001)
- [ ] T124 [GREEN] [US1] Implement: retry on each status call — src/software_factory/delivery.py (pairs: T123)
- [ ] T125 [RED] [US1] Write failing test: `delivery_withheld` is recorded once per distinct code, with no host output — tests/journeys/test_delivery_withheld.py::test_event_once_per_code (FR-008, FR-023)
- [ ] T126 [GREEN] [US1] Implement: the event with `extra` code — src/software_factory/delivery.py (pairs: T125)

### Docs and gates

- [ ] T127 [SKIP-TDD: docs] [US1] README.md delivery section, docs/architecture.md, and the delivery steps in quickstart.md
- [ ] T128 [SKIP-TDD: coverage-map entries, no product behavior] [US1] Add PR 2's entries to `SC_COVERAGE_009` in tests/support/coverage_map.py
- [ ] T129 [VERIFY: check] [US1] Delivery journeys pass against the fake host (SC-001, SC-002, SC-004)
      check: `uv run pytest -q tests/journeys tests/contract`
- [ ] T130 [VERIFY: attest, after: merge] [US1] First real order after PR 2 is delivered and merged within one week (SC-006)
      attest: PR URL with its `Order:` trailer, recorded in acceptance-runs.md

## PR 3: Landing and rescue (plan layer 2; FR-014 to FR-018, FR-022, FR-023)


### Landing

- [ ] T131 [RED] [US3] Write failing test: schema v6 adds `landings` (`rescue_reason` settable once, only when rescued) and keeps data — tests/integration/test_store_migration_v6.py::test_v5_data_kept (FR-022)
- [ ] T132 [GREEN] [US3] Implement: schema v6 and version tests — src/software_factory/sqlite_store.py (pairs: T131)
- [ ] T133 [RED] [US3] Write failing test: `partial` may become `landed`; the core is the actor for `landed` and `closed` — tests/unit/test_lifecycle_transitions.py::test_partial_to_landed (FR-014, FR-022)
- [ ] T134 [GREEN] [US3] Implement: transition and `ALLOWED_ACTORS`; docs/lifecycle.md, docs/architecture.md, tests/support/audit.py — src/software_factory/lifecycle.py (pairs: T133)
- [ ] T135 [RED] [US3] Write failing test: a PR merged into the sealed base makes the order `landed` with no rescue — tests/journeys/test_landing.py::test_merged_is_landed (FR-014)
- [ ] T136 [GREEN] [US3] Implement: read the PR on status and record the landing — src/software_factory/landing.py, src/software_factory/core.py, src/software_factory/cli.py, src/software_factory/sqlite_store.py (pairs: T135)
- [ ] T137 [RED] [US3] Write failing test: a PR closed unmerged makes the order `closed` — tests/journeys/test_landing.py::test_closed_unmerged (FR-014)
- [ ] T138 [GREEN] [US3] Implement: closure — src/software_factory/landing.py (pairs: T137)
- [ ] T139 [RED] [US3] Write failing test: an open PR changes nothing — tests/journeys/test_landing.py::test_open_unchanged (FR-014)
- [ ] T140 [GREEN] [US3] Implement: the open case — src/software_factory/landing.py (pairs: T139)
- [ ] T141 [RED] [US3] Write failing test: a merge into another branch prints `landing=other_base` and does not land — tests/journeys/test_landing.py::test_other_base (FR-014)
- [ ] T142 [GREEN] [US3] Implement: base comparison — src/software_factory/landing.py (pairs: T141)
- [ ] T143 [RED] [US3] Write failing test: an unreadable PR prints `landing=unknown` and changes nothing — tests/journeys/test_landing.py::test_unreadable_is_unknown (FR-014)
- [ ] T144 [GREEN] [US3] Implement: host errors — src/software_factory/landing.py (pairs: T143)
- [ ] T145 [RED] [US3] Write failing test: a `landed` or `closed` order with an unreleased run can still be torn down and counts in `not_torn_down` — tests/journeys/test_landing.py::test_teardown_after_landing (FR-014)
- [ ] T146 [GREEN] [US3] Implement: add both statuses to the three teardown status sets — src/software_factory/run_control.py, src/software_factory/cli.py, src/software_factory/cli_report.py (pairs: T145)
- [ ] T147 [RED] [US3] Write failing test: the delivery bare repository is removed once the order is `landed` or `closed` — tests/journeys/test_landing.py::test_delivery_copy_removed (FR-014)
- [ ] T148 [GREEN] [US3] Implement: remove `<data dir>/delivery/<order id>.git` — src/software_factory/landing.py (pairs: T147)

### Rescue

- [ ] T149 [RED] [US3] Write failing test: a merged head different from the verified commit records one `rescue` and prints `rescue_reason=needed` — tests/journeys/test_rescue.py::test_changed_head_is_rescue (FR-015)
- [ ] T150 [GREEN] [US3] Implement: rescue event — src/software_factory/landing.py, src/software_factory/sqlite_store.py (pairs: T149)
- [ ] T151 [RED] [US3] Write failing test: a landed `partial` order is always a rescue — tests/journeys/test_rescue.py::test_partial_is_rescue (FR-015)
- [ ] T152 [GREEN] [US3] Implement: partial rule — src/software_factory/landing.py (pairs: T151)
- [ ] T153 [RED] [US3] Write failing test: `--rescue-reason` stores one of the five values once, in the same call that records the landing — tests/journeys/test_rescue.py::test_reason_stored_in_first_call (FR-016)
- [ ] T154 [GREEN] [US3] Implement: the flag — src/software_factory/cli.py, src/software_factory/landing.py, src/software_factory/sqlite_store.py (pairs: T153)
- [ ] T155 [RED] [US3] Write failing test: another value is `INVALID_FIELD` and changes nothing — tests/journeys/test_rescue.py::test_bad_reason (FR-016)
- [ ] T156 [GREEN] [US3] Implement: validation — src/software_factory/landing.py, src/software_factory/cli_codes.py (pairs: T155)
- [ ] T157 [RED] [US3] Write failing test: a reason with no rescue is `NO_RESCUE` — tests/journeys/test_rescue.py::test_no_rescue (FR-016)
- [ ] T158 [GREEN] [US3] Implement: the refusal — src/software_factory/landing.py, src/software_factory/errors.py, tests/unit/test_errors.py (pairs: T157)
- [ ] T159 [RED] [US3] Write failing test: a second reason is `REASON_ALREADY_SET` — tests/journeys/test_rescue.py::test_reason_already_set (FR-016)
- [ ] T160 [GREEN] [US3] Implement: the refusal — src/software_factory/landing.py, src/software_factory/errors.py, tests/unit/test_errors.py (pairs: T159)

### Weekly report

- [ ] T161 [RED] [US3] Write failing test: the transcript reader returns the last entry time, and nothing for a missing or unreadable file — tests/unit/test_usage.py::test_last_entry_time (FR-017)
- [ ] T162 [GREEN] [US3] Implement: timestamp reader reusing the report's bounded reader — src/software_factory/usage.py (pairs: T161)
- [ ] T163 [RED] [US3] Write failing test: the wait split of the FR-017 example is 35, 60 and 25 minutes — tests/unit/test_wait_split.py::test_wait_split_example (FR-017)
- [ ] T164 [GREEN] [US3] Implement: derived values of data-model.md — src/software_factory/report_delivery.py (pairs: T163)
- [ ] T165 [RED] [US3] Write failing test: with no transcript entry, agent wait ends at the observed finish — tests/unit/test_wait_split.py::test_falls_back_to_observed_finish (FR-017)
- [ ] T166 [GREEN] [US3] Implement: the fallback — src/software_factory/report_delivery.py (pairs: T165)
- [ ] T167 [RED] [US3] Write failing test: a missing or negative part is `unknown`, left out of sums and counted — tests/unit/test_wait_split.py::test_wait_unknown (FR-017)
- [ ] T168 [GREEN] [US3] Implement: `wait_unknown_orders` and `largest_wait` — src/software_factory/report_delivery.py (pairs: T167)
- [ ] T169 [RED] [US3] Write failing test: factory share is `n/m` and percent by merge period (5 eligible, 2 landed gives `2/5 40%`) — tests/journeys/test_report_delivery.py::test_factory_share (FR-018, SC-005)
- [ ] T170 [GREEN] [US3] Implement: `list_merged_prs` with explicit limit in adapter and fake; share — src/software_factory/report_delivery.py, src/software_factory/githost.py, src/software_factory/githosts/github.py, src/software_factory/cli_report.py, tests/fakes/githost.py, tests/contract/test_githost_commands.py (pairs: T169)
- [ ] T171 [RED] [US3] Write failing test: only the operator's non-bot PRs into the default branch of a repository that has had an order are counted; also against the real adapter with a stand-in `gh` (tests/integration/test_github_adapter.py) — tests/journeys/test_report_delivery.py::test_factory_share_eligibility (FR-018)
- [ ] T172 [GREEN] [US3] Implement: the eligibility filter in the adapter, fake and report — src/software_factory/report_delivery.py, src/software_factory/githosts/github.py, tests/fakes/githost.py, tests/integration/test_github_adapter.py (pairs: T171)
- [ ] T173 [RED] [US3] Write failing test: no eligible PR is `n/a`; an unread or possibly cut-off list is `unknown` — tests/journeys/test_report_delivery.py::test_factory_share_na_unknown (FR-018)
- [ ] T174 [GREEN] [US3] Implement: the two outcomes — src/software_factory/report_delivery.py (pairs: T173)
- [ ] T175 [RED] [US3] Write failing test: rescues are split by `delivered` and `partial` and by reason with `unset` — tests/journeys/test_report_delivery.py::test_rescue_counts (FR-018)
- [ ] T176 [GREEN] [US3] Implement: counts — src/software_factory/report_delivery.py (pairs: T175)
- [ ] T177 [RED] [US3] Write failing test: `report week` records pending landings before counting — tests/journeys/test_report_delivery.py::test_report_reads_prs_first (FR-014)
- [ ] T178 [GREEN] [US3] Implement: call landing from the report — src/software_factory/cli_report.py (pairs: T177)
- [ ] T179 [SKIP-TDD: coverage-map entries, no product behavior] [US3] Add PR 3's entries to `SC_COVERAGE_009` in tests/support/coverage_map.py
- [ ] T180 [VERIFY: check] [US3] Landing and report journeys pass (SC-005)
      check: `uv run pytest -q tests/journeys tests/unit tests/contract`

## PR 4: CI results and usage (plan layer 3; FR-019 to FR-023)

- [ ] T181 [RED] [US4] Write failing test: schema v7 adds `ci_reads` (write once) and `ci_checks` (`result` in pass, fail, pending, skipped) and keeps data — tests/integration/test_store_migration_v7.py::test_v6_data_kept (FR-019, FR-022)
- [ ] T182 [GREEN] [US4] Implement: schema v7 and version tests — src/software_factory/sqlite_store.py (pairs: T181)
- [ ] T183 [RED] [US4] Write failing test: landing stores each PR check's name, result and duration once and writes nothing to the host — tests/journeys/test_ci_results.py::test_checks_stored_at_landing (FR-019)
- [ ] T184 [GREEN] [US4] Implement: `read_checks` in port, adapter and fake; store at landing, cancelled is `fail` — src/software_factory/landing.py, src/software_factory/githost.py, src/software_factory/githosts/github.py, src/software_factory/sqlite_store.py, tests/fakes/githost.py, tests/contract/test_githost_commands.py (pairs: T183)
- [ ] T185 [RED] [US4] Write failing test: a PR with no checks stores `none` — tests/journeys/test_ci_results.py::test_no_checks_is_none (FR-019)
- [ ] T186 [GREEN] [US4] Implement: `checks = 0` — src/software_factory/landing.py (pairs: T185)
- [ ] T187 [RED] [US4] Write failing test: unreadable checks are tried again by the next status or report — tests/journeys/test_ci_results.py::test_unreadable_checks_retried (FR-019)
- [ ] T188 [GREEN] [US4] Implement: retry while no `ci_reads` row — src/software_factory/landing.py, src/software_factory/cli_report.py (pairs: T187)
- [ ] T189 [RED] [US4] Write failing test: check names from the host are stored and printed escaped and bounded — tests/journeys/test_ci_results.py::test_check_names_escaped (FR-023)
- [ ] T190 [GREEN] [US4] Implement: escaping — src/software_factory/landing.py (pairs: T189)
- [ ] T191 [RED] [US4] Write failing test: a saved transcript with known usage gives its turns, compactions, agent minutes and four token counts — tests/unit/test_usage.py::test_known_counts (FR-020)
- [ ] T192 [GREEN] [US4] Implement: usage parser (research R8) — src/software_factory/usage.py (pairs: T191)
- [ ] T193 [RED] [US4] Write failing test: `report week` prints usage per dispatched order, `n/a` without a transcript and `unknown` if unreadable, never its text — tests/journeys/test_report_usage.py::test_usage_lines (FR-020, SC-005)
- [ ] T194 [GREEN] [US4] Implement: the report section — src/software_factory/report_delivery.py, src/software_factory/cli_report.py (pairs: T193)
- [ ] T195 [RED] [US4] Write failing test: top failing checks are the five highest by count then name over verification and CI time, else `none` — tests/journeys/test_report_usage.py::test_top_failing_checks (FR-021)
- [ ] T196 [GREEN] [US4] Implement: the ranking — src/software_factory/report_delivery.py (pairs: T195)
- [ ] T197 [SKIP-TDD: docs] [US4] README.md report fields and quickstart.md
- [ ] T198 [SKIP-TDD: coverage-map entries, no product behavior] [US4] Add PR 4's entries to `SC_COVERAGE_009` in tests/support/coverage_map.py
- [ ] T199 [VERIFY: check] [US4] The whole suite passes (SC-005)
      check: `uv run pytest -q`

## Dependencies

PR 1 → PR 2 → PR 3 → PR 4, a `gh stack`, bottom to top. Within a PR, tasks run in order: the pairs
share files, so none is marked `[P]`. PR 1 alone is safe to merge; delivery stays off until a
repository is listed (PR 2).

## Notes

- Tests marked `macos` run the real `sandbox-exec`, which cannot nest inside Claude Code's command
  sandbox. Run them unsandboxed.
- MVP is PR 1 and PR 2 (user stories 1 and 2).
