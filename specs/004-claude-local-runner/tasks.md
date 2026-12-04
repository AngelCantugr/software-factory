# Tasks: Claude Local Runner (`claude@local`)

**Input**: `specs/004-claude-local-runner/` (spec.md, plan.md, research.md, data-model.md, contracts/claude-local-runner.md, s4-findings.md)

**Profile**: spec-kit-tdd, gh-stack, unit cadence. Four stacked PRs, bottom to top. Each layer is green and mergeable on its own (AGENTS.md).

**Tests**: `uv run pytest -q` after each layer; 0 skipped, 0 expected-to-fail. The stand-in `claude` (`tests/fakes/claude_stub.py`) records argv and environment; nothing in the default suite starts a real session.

**S4 state**: rounds 1-4 are recorded in `s4-findings.md`. The launch path is unblocked. Two rows stay open (`--bg` cap enforcement, spend source) and gate only the cap claim and the acceptance gate: T002 must be attested before T058 (PR 4).

**Conventions**: paths are repository-relative. `RunnerError` is raised with no arguments, outside any `except`, with no `__cause__`/`__context__` text. The allowlist is exactly `PATH`, `HOME`, `USER`. Handle = the CLI's short `id`; lookup is by `name == factory/<order_id>` and `realpath(cwd)`.

---

## PR 1: Spike record, process and argument layer (`004-claude-local-runner-1-spike-args`)

**Goal**: the verified S4 record, the bounded subprocess helper, argument validation, the environment allowlist, and the stand-in executable. Nothing launches yet.

- [ ] T001 [VERIFY: attest] S4 record complete for the launch path (FR-001, SC-006)
      attest: Angel confirms `specs/004-claude-local-runner/s4-findings.md` rows 1-35 are final, and that every `[unverified]` row left is either the two named in T002 or not relied on by `plan.md`'s decision rules.
- [ ] T002 [VERIFY: attest] Spike T001b: does `--bg` enforce `--max-budget-usd`, and where is a `--bg` session's spend read (FR-001, FR-013, SC-005)
      attest: paste the output of one tiny-cap run (`--max-budget-usd 0.0001`) and of a transcript grep for a dollar field (`costUSD`, `total_cost`) into `s4-findings.md` as rows 36+; if the cap is not enforced, `spec.md` FR-007 and `plan.md` are amended with `/lineage:amend` before T058 starts. Blocks PR 4 only.
- [ ] T003 [SKIP-TDD: empty package marker, no behaviour] Create `src/software_factory/runners/__init__.py` (empty).

### Bounded subprocess

- [ ] T004 [RED] Write failing test: a timeout and a non-zero exit each raise a bare `RunnerError` with `args == ()`, no `__cause__`, no `__context__`, and no runner text anywhere in `repr(exc)` — `tests/unit/test_claude_local_proc.py::test_failure_raises_bare_runner_error` (FR-009, FR-010)
- [ ] T005 [GREEN] Implement `RunnerError` and `run_bounded(argv, *, timeout, env, cwd=None) -> bytes` (list argv, `shell=False`, stderr to `DEVNULL`, kill on timeout, raise outside `except`) — `src/software_factory/runners/_proc.py` (pairs: T004)
- [ ] T006 [RED] Write failing test: stdout is read through an anonymous temporary file and truncated at 64 KiB; a child printing 1 MiB returns at most 64 KiB; stderr never appears in the return — `tests/unit/test_claude_local_proc.py::test_stdout_bounded_and_stderr_discarded` (FR-009, FR-010)
- [ ] T007 [GREEN] Implement the 64 KiB bound and anonymous stdout capture in `run_bounded` — `src/software_factory/runners/_proc.py` (pairs: T006)
- [ ] T008 [RED] Write failing test: arguments are passed verbatim with no shell, so an argument of `; echo pwned` or `$(id)` reaches the child unchanged — `tests/unit/test_claude_local_proc.py::test_args_are_not_interpreted_by_a_shell` (FR-010)
- [ ] T009 [GREEN] Make `run_bounded` pass argv as a list with `shell=False` and an explicit `env` — `src/software_factory/runners/_proc.py` (pairs: T008)

### Argument validation

- [ ] T010 [RED] Write failing test: a valid sealed `launch_description` parses to a frozen `LaunchArgs` carrying `model`, `brief`, `repo`, `base_sha`, `branch`, `permission_mode`, `max_budget_cents` — `tests/unit/test_claude_local_args.py::test_valid_args_parse` (FR-005, FR-007)
- [ ] T011 [GREEN] Implement `LaunchArgs` and `parse_launch_args(order_id, launch_description)` for the valid case — `src/software_factory/runners/claude_local_args.py` (pairs: T010)
- [ ] T012 [RED] Write failing test (parametrized): `max_budget_cents` absent, `0`, `-1`, `501`, `True`, `1.5`, `"5"` each raise `RunnerError` — `tests/unit/test_claude_local_args.py::test_bad_cap_refused` (FR-007: integer cents, "1 to 500")
- [ ] T013 [GREEN] Enforce the cap rule: an `int` (not `bool`) from 1 to 500 — `src/software_factory/runners/claude_local_args.py` (pairs: T012)
- [ ] T014 [RED] Write failing test (parametrized): `permission_mode` of `bypassPermissions`, `auto`, `manual`, `""`, `None`, or absent raises `RunnerError`; `acceptEdits`, `dontAsk`, `plan` pass — `tests/unit/test_claude_local_args.py::test_permission_mode_allowlist` (FR-007)
- [ ] T015 [GREEN] Enforce the allowed modes `acceptEdits | dontAsk | plan` — `src/software_factory/runners/claude_local_args.py` (pairs: T014)
- [ ] T016 [RED] Write failing test (parametrized): an unknown key in `args`, a non-object `args`, an empty or non-string `brief`, and an empty `model` each raise `RunnerError` — `tests/unit/test_claude_local_args.py::test_shape_refusals` (FR-005; Edge Cases)
- [ ] T017 [GREEN] Enforce exact `args` keys and types — `src/software_factory/runners/claude_local_args.py` (pairs: T016)
- [ ] T018 [RED] Write failing test (parametrized): a relative or missing `repo`, a `base_sha` that is not 40 lowercase hex, a `branch` other than `factory/<order_id>`, and an `order_id` that is not a safe single path component (`..`, `a/b`, empty, leading `-`, NUL) each raise `RunnerError` — `tests/unit/test_claude_local_args.py::test_repo_sha_branch_and_order_id_refused` (FR-004, FR-011)
- [ ] T019 [GREEN] Enforce absolute `repo`, 40-hex `base_sha`, `branch == factory/<order_id>` and the safe `order_id` pattern — `src/software_factory/runners/claude_local_args.py` (pairs: T018)

### Environment allowlist

- [ ] T020 [RED] Write failing test: from a polluted environment (`ANTHROPIC_API_KEY`, `ANTHROPIC_MODEL`, `LOGNAME`, `SHELL`, `TMPDIR`, `AWS_SECRET_ACCESS_KEY`, `PATH`, `HOME`, `USER`) `build_env` keeps exactly `PATH`, `HOME`, `USER` and nothing else, and `ENV_ALLOWLIST == ("PATH", "HOME", "USER")` is the only definition — `tests/unit/test_claude_local_args.py::test_build_env_keeps_only_the_allowlist` (FR-006; S4 row 34)
- [ ] T021 [GREEN] Implement `ENV_ALLOWLIST` and `build_env(environ)` — `src/software_factory/runners/claude_local_args.py` (pairs: T020)

### Stand-in executable

- [ ] T022 [RED] Write failing test: running the stub as `claude --bg ...` in mode `ok` prints `backgrounded · <8 hex> · <name>`, appends one JSON line (argv, selected environment, cwd) to its log, and `agents --json --all --cwd <dir>` lists that session with the keys `pid, id, cwd, kind, startedAt, sessionId, name, status, state` — `tests/unit/test_claude_stub.py::test_ok_mode_records_and_lists` (FR-012)
- [ ] T023 [GREEN] Implement the stand-in `claude` (mode `ok`, durable call log, `agents`, `stop`, `rm` verbs) — `tests/fakes/claude_stub.py` (pairs: T022)
- [ ] T024 [RED] Write failing test: modes `fail` (non-zero exit), `hang`, `canary` (the canary string on stdout, stderr and in the exit text), `dup` (two entries for one name), `badjson` and `delay` (listing empty for the first N calls) each behave as named — `tests/unit/test_claude_stub.py::test_failure_modes` (FR-012; SC-002)
- [ ] T025 [GREEN] Implement the remaining stub modes — `tests/fakes/claude_stub.py` (pairs: T024)

### Layer check

- [ ] T026 [VERIFY: check] PR 1 suite is green with 0 skipped (FR-012, SC-004)
      check: `uv run pytest -q`

---

## PR 2: Launch, worktree and receipt (`004-claude-local-runner-2-launch`)

**Goal**: US2 and US5. An approved order starts exactly one contained, capped session. `lookup` raises `RunnerError()` until PR 3.

### Argument vector

- [ ] T027 [RED] Write failing test: the recorded argv is exactly `<abs claude> --bg --model <model> --permission-mode <mode> --max-budget-usd <dollars> --setting-sources "" --strict-mcp-config -n factory/<order_id> -- <brief>` with `cwd` the order worktree, the brief after `--`, and cents converted to dollars without a float in the sealed value — `tests/integration/test_claude_local_launch.py::test_argv_has_isolation_flags_and_brief_after_separator` (FR-005, FR-006, FR-007)
- [ ] T028 [GREEN] Implement `ClaudeLocalRunner.__init__` and the argv builder for the start call — `src/software_factory/runners/claude_local.py` (pairs: T027)
- [ ] T029 [RED] Write failing test: with `ANTHROPIC_MODEL=other` in the process environment the session still gets the sealed `--model`, and the stub's recorded environment holds only `PATH`, `HOME`, `USER` — `tests/integration/test_claude_local_launch.py::test_sealed_model_beats_environment_and_env_is_allowlisted` (FR-005, FR-006)
- [ ] T030 [GREEN] Start the session with `build_env` and the sealed model only — `src/software_factory/runners/claude_local.py` (pairs: T029)

### Worktree and receipt

- [ ] T031 [RED] Write failing test: after `launch` the worktree `<root>/<order_id>/work` is a checkout at `base_sha` on `factory/<order_id>`, `<root>` and the order directory are mode 0700, and `receipt.json` is mode 0600 holding `{"order_id","handle","base_sha"}` — `tests/integration/test_claude_local_launch.py::test_worktree_and_receipt_layout` (FR-004; data-model)
- [ ] T032 [GREEN] Implement root resolution (`SF_RUNNER_ROOT`, default `~/.software-factory/runners`), `git worktree add` with `-c core.hooksPath=/dev/null`, and the receipt write — `src/software_factory/runners/claude_local.py` (pairs: T031)
- [ ] T033 [RED] Write failing test: the source repository's `git status --porcelain`, `git rev-parse HEAD` and tree snapshot (`tests/support/tree.py`) are unchanged after a launch, and its `git branch --list` equals the prior list plus exactly `factory/<order_id>` — `tests/integration/test_claude_local_launch.py::test_source_repo_untouched` (FR-004, SC-003)
- [ ] T034 [GREEN] Ensure the launch writes only under the root and the repo's git metadata — `src/software_factory/runners/claude_local.py` (pairs: T033)
- [ ] T035 [RED] Write failing test: a symlinked order directory, a symlinked `work` path, and a root that is a symlink are each refused with a bare `RunnerError` and nothing is created or followed — `tests/integration/test_claude_local_launch.py::test_symlinked_paths_refused` (FR-011)
- [ ] T036 [GREEN] Refuse symlinks when creating or reusing a checkout directory — `src/software_factory/runners/claude_local.py` (pairs: T035)

### Exactly one session

- [ ] T037 [RED] Write failing test: `launch` returns the stub's short `id` as the handle and the stub records exactly one start — `tests/integration/test_claude_local_launch.py::test_launch_starts_one_session_and_returns_short_id` (FR-003)
- [ ] T038 [GREEN] Implement the listing parser (`claude agents --json --all`, 1 MiB bound) and `launch` start-and-parse-id — `src/software_factory/runners/claude_local.py` (pairs: T037)
- [ ] T039 [RED] Write failing test: a second `launch` for the same order returns the same handle and the stub records still one start, because a session named `factory/<order_id>` with the order's `realpath(cwd)` is already listed — `tests/integration/test_claude_local_launch.py::test_second_launch_starts_nothing` (FR-003; S4 row 23)
- [ ] T040 [GREEN] Check the listing before starting and return the listed session's `id` — `src/software_factory/runners/claude_local.py` (pairs: T039)
- [ ] T041 [RED] Write failing test: receipt present but no listed session raises `RunnerError` and starts nothing; two listed sessions for the order (`dup`) raises `RunnerError` — `tests/integration/test_claude_local_launch.py::test_receipt_without_session_and_duplicates_refused` (FR-003, FR-008)
- [ ] T042 [GREEN] Refuse a relaunch with a receipt but no listed session, and any duplicate listing — `src/software_factory/runners/claude_local.py` (pairs: T041)
- [ ] T043 [RED] Write failing test: an existing worktree with no receipt at the same SHA and branch is reused and launched; at a different SHA or branch it raises `RunnerError` and touches nothing — `tests/integration/test_claude_local_launch.py::test_existing_checkout_reuse_rules` (Edge Cases)
- [ ] T044 [GREEN] Implement the reuse-or-refuse rule for an existing checkout — `src/software_factory/runners/claude_local.py` (pairs: T043)
- [ ] T045 [RED] Write failing test: two different orders for the same repository launched concurrently each get their own checkout and branch and neither sees the other's — `tests/integration/test_claude_local_launch.py::test_two_orders_same_repo_concurrently` (Edge Cases)
- [ ] T046 [GREEN] Make worktree creation per-order and safe under concurrency — `src/software_factory/runners/claude_local.py` (pairs: T045)

### Refusals leave nothing behind

- [ ] T047 [RED] Write failing test (parametrized over bad cap, bad mode, unknown key, bad repo, bad SHA, wrong branch, unsafe order id): the call raises `RunnerError`, the stub records 0 starts, no checkout or receipt exists, and `git branch --list` is unchanged — `tests/integration/test_claude_local_launch.py::test_refusals_start_nothing_and_leave_no_branch` (FR-007, FR-011)
- [ ] T048 [GREEN] Validate before any side effect in `launch` — `src/software_factory/runners/claude_local.py` (pairs: T047)
- [ ] T049 [RED] Write failing test: a missing or non-executable `claude` raises `RunnerError` and removes what the launch created; a non-zero exit or timeout from `claude --bg` raises `RunnerError` and leaves the checkout in place — `tests/integration/test_claude_local_launch.py::test_cli_failures_clean_up_only_before_any_start` (Edge Cases)
- [ ] T050 [GREEN] Clean up only failures that precede any start of the CLI — `src/software_factory/runners/claude_local.py` (pairs: T049)

### Text never leaks (launch side)

- [ ] T051 [RED] Write failing test (four cases: missing executable, non-zero exit, hang, bad base SHA, each with a canary in the CLI and git output): 0 occurrences of the canary in the exception message and chain, the order store directory and its export — `tests/integration/test_claude_local_text.py::test_launch_failures_never_carry_runner_text` (FR-009, SC-002)
- [ ] T052 [GREEN] Route every launch failure through one argument-less `RunnerError` raised outside `except` — `src/software_factory/runners/claude_local.py` (pairs: T051)

### Core wiring

- [ ] T053 [RED] Write failing test: an `OrderCore` with `runners={RUNNER_ID: ClaudeLocalRunner(root=tmp, claude=<stub>)}` takes an order through approve and dispatch to `running` with the stub's `id` stored as the handle, and one stub start — `tests/integration/test_claude_local_launch.py::test_core_dispatch_records_handle` (FR-002, SC-001)
- [ ] T054 [GREEN] Expose `ClaudeLocalRunner.RUNNER_ID = "claude@local"`, `lookup` raising `RunnerError()` for now, and export the class — `src/software_factory/runners/claude_local.py` (pairs: T053)
- [ ] T055 [VERIFY: check] The core and the `Runner` protocol are unchanged by this feature (FR-002)
      check: `git diff --exit-code origin/main -- src/software_factory/core.py src/software_factory/runner.py`
- [ ] T056 [VERIFY: check] PR 2 suite is green with 0 skipped
      check: `uv run pytest -q`

---

## PR 3: Lookup, crash recovery and text (`004-claude-local-runner-3-lookup-text`)

**Goal**: US3 and US4. A crash between launch and commit finds the session, not a second one; no runner text leaks.

### Lookup

- [ ] T057 [RED] Write failing test: exactly one listed entry whose `name == factory/<order_id>` and `realpath(cwd)` equals the order worktree returns its `id`; entries for other names or other cwds are ignored — `tests/integration/test_claude_local_lookup.py::test_lookup_returns_the_matching_id` (FR-008; S4 rows 20-21)
- [ ] T058 [GREEN] Implement `lookup` over the bounded listing — `src/software_factory/runners/claude_local.py` (pairs: T057)
- [ ] T059 [RED] Write failing test: no receipt or no checkout and no session returns `None` without starting anything; an order id the runner never saw returns `None` — `tests/integration/test_claude_local_lookup.py::test_unknown_order_returns_none` (FR-008; Edge Cases)
- [ ] T060 [GREEN] Return `None` when there is no receipt and no checkout — `src/software_factory/runners/claude_local.py` (pairs: T059)
- [ ] T061 [RED] Write failing test (stub `delay`, injected `sleep`): a receipt with a listing empty for two calls returns the handle on the third try; empty for all three tries returns `None` after exactly 3 listing calls and 2 injected sleeps of 1 s — `tests/integration/test_claude_local_lookup.py::test_slow_listing_is_retried_then_none` (FR-008; plan Risks)
- [ ] T062 [GREEN] Add the bounded retry (3 tries, 1 s, injectable `sleep`) — `src/software_factory/runners/claude_local.py` (pairs: T061)
- [ ] T063 [RED] Write failing test: a finished session (`state: done`) and a session still listed after a simulated reboot both return their `id` — `tests/integration/test_claude_local_lookup.py::test_finished_session_still_found` (FR-008; S4 rows 22, 32)
- [ ] T064 [GREEN] Do not filter by `state` in `lookup` — `src/software_factory/runners/claude_local.py` (pairs: T063)
- [ ] T065 [RED] Write failing test: a tree snapshot of the root, the source repo and the stub's call log shows `lookup` made only listing calls and changed no file — `tests/integration/test_claude_local_lookup.py::test_lookup_never_mutates` (FR-008)
- [ ] T066 [GREEN] Keep `lookup` read-only (no `--bg`, `stop`, `rm`, resume or write) — `src/software_factory/runners/claude_local.py` (pairs: T065)
- [ ] T067 [RED] Write failing test (parametrized: listing timeout, non-zero exit, invalid JSON, two entries for the order): `lookup` raises a bare `RunnerError` — `tests/integration/test_claude_local_lookup.py::test_unreadable_or_ambiguous_listing_is_inconclusive` (FR-008)
- [ ] T068 [GREEN] Map listing failures and duplicates to `RunnerError()` — `src/software_factory/runners/claude_local.py` (pairs: T067)

### Crash and `late_handle`

- [ ] T069 [RED] Write failing test (real process kill with `tests/support/procs_kill.py` and `tests/integration/_crash_helpers.py`, clock injected past the 60 s launch grace): kill between launch and commit, restart, resolve — the order is `running` with the same handle and the stub recorded exactly one start; repeated for 20 orders in fresh stores, 10 of them crashed — `tests/integration/test_claude_local_crash.py::test_crash_between_launch_and_commit_finds_the_session` (FR-003, FR-008, SC-001)
- [ ] T070 [GREEN] Make `launch` and `lookup` agree on name and cwd so a crashed launch is found — `src/software_factory/runners/claude_local.py` (pairs: T069)
- [ ] T071 [RED] Write failing test: a `late_handle` race forged through the store (as 003 FR-008b does) ends with the stored handle equal to the listed `id` and no second start — `tests/integration/test_claude_local_crash.py::test_late_handle_keeps_the_listed_session` (US3 scenario 5)
- [ ] T072 [GREEN] Fix any handle disagreement the forged race exposes — `src/software_factory/runners/claude_local.py` (pairs: T071)
- [ ] T073 [RED] Write failing test: with the stub never started and the listing empty, resolve after the grace ends `failed` with `LAUNCH_NOT_FOUND` for an order whose refused launch raised — `tests/integration/test_claude_local_crash.py::test_refused_launch_ends_failed_after_grace` (FR-007)
- [ ] T074 [GREEN] Ensure a refused launch leaves no receipt that `lookup` could mistake for a session — `src/software_factory/runners/claude_local.py` (pairs: T073)

### Text never leaks (lookup side)

- [ ] T075 [RED] Write failing test (two cases: invalid listing with a canary, two sessions for one order with a canary): 0 occurrences of the canary in the exception message and chain, the store directory and its export — `tests/integration/test_claude_local_text.py::test_lookup_failures_never_carry_runner_text` (FR-009, SC-002)
- [ ] T076 [GREEN] Remove any runner text from the `lookup` failure path — `src/software_factory/runners/claude_local.py` (pairs: T075)

### Timings

- [ ] T077 [SKIP-TDD: Taskfile configuration, no behaviour] Add `runner:time` (three timed full-suite runs, as 003's `journeys:time`) writing `specs/004-claude-local-runner/timings.md` — `Taskfile.yml`
- [ ] T078 [VERIFY: check] Three timed runs each pass with 0 skipped and add under 30 s (SC-004)
      check: `task runner:time`
- [ ] T079 [VERIFY: check] PR 3 suite is green with 0 skipped
      check: `uv run pytest -q`

---

## PR 4: Acceptance on demand (`004-claude-local-runner-4-acceptance`)

**Goal**: US6. One confirmation-gated, opt-in paid run against the real CLI closes #16. Merge waits for T088, which needs Angel and a passing T002.

### Wrapper

- [ ] T080 [RED] Write failing test: without `SF_ACCEPTANCE=1` the wrapper prints why, exits 0, runs no pytest and appends no line — `tests/unit/test_acceptance_wrapper.py::test_no_opt_in_runs_nothing` (FR-013, FR-014)
- [ ] T081 [GREEN] Implement the opt-in check — `scripts/acceptance_claude_local.py` (pairs: T080)
- [ ] T082 [RED] Write failing test: with opt-in but no TTY, or an answer other than `yes`, the wrapper exits 2, runs no pytest, appends no line, and the prompt shown contains the cap (default 100 cents, `SF_ACCEPTANCE_CAP_CENTS` overrides) — `tests/unit/test_acceptance_wrapper.py::test_confirmation_required_and_shows_the_cap` (FR-013)
- [ ] T083 [GREEN] Implement the typed `yes` confirmation showing the cap — `scripts/acceptance_claude_local.py` (pairs: T082)
- [ ] T084 [RED] Write failing test: after `yes`, the wrapper runs pytest on `acceptance/`, appends exactly one line (date, CLI version, recorded spend, duration, `pass` or `fail`) to `specs/004-claude-local-runner/acceptance-runs.md`, exits with pytest's code, and a missing or logged-out CLI exits 1 with a `fail` line — `tests/unit/test_acceptance_wrapper.py::test_run_appends_one_line_and_propagates_exit` (FR-014)
- [ ] T085 [GREEN] Implement the run, spend read from transcript token `usage` (row 36; the cap check is an estimate from a checked-in price constant, failing closed when unreadable), line append and exit codes — `scripts/acceptance_claude_local.py` (pairs: T084)

### Real-CLI test

- [ ] T086 [RED] Write failing test: the default collection (`uv run pytest --collect-only -q`) lists nothing under `acceptance/` while `acceptance/test_claude_local_real.py` exists, and `testpaths` still reads `["tests"]` — `tests/contract/test_acceptance_excluded.py::test_default_collection_excludes_acceptance` (FR-013: excluded, not skipped)
- [ ] T087 [GREEN] Implement the real-CLI acceptance test (create, approve, seal, dispatch, lookup after a simulated crash, `late_handle`, canary, teardown by `stop <short id>` then `rm <short id>` then `git worktree remove` and `git branch -D`, assert 0 sessions remain, fail when the CLI is missing) — `acceptance/test_claude_local_real.py` (pairs: T086)

### Wiring and gate

- [ ] T088 [SKIP-TDD: Taskfile and result-file scaffolding, no behaviour] Add `task acceptance:claude-local` and create `specs/004-claude-local-runner/acceptance-runs.md` with its header — `Taskfile.yml`, `specs/004-claude-local-runner/acceptance-runs.md`
- [ ] T089 [RED] Write failing test: `tests/contract/test_sc_coverage.py` holds `004/SC-001` to `004/SC-006`, each mapped to the artifact `plan.md` names, and every listed node id exists in real collection — `tests/contract/test_sc_coverage.py::test_every_004_success_criterion_has_named_tests`
- [ ] T090 [GREEN] Add the `004/SC-nnn` mapping (SC-004 to `timings.md`, SC-005 to `acceptance-runs.md`, SC-006 to `s4-findings.md`) — `tests/contract/test_sc_coverage.py` (pairs: T089)
- [ ] T091 [VERIFY: check] PR 4 suite is green with 0 skipped
      check: `uv run pytest -q`
- [ ] T092 [VERIFY: attest] One real paid acceptance run passes (SC-005, FR-013, FR-014)
      attest: Angel runs `SF_ACCEPTANCE=1 task acceptance:claude-local`, types `yes`, and the checked-in `acceptance-runs.md` gains one `pass` line with spend not above the cap and 0 sessions left after teardown. Requires T002 attested first.
- [ ] T093 [VERIFY: attest] Follow-up issues exist and #16 closes (FR-015)
      attest: links, in the PR body, to GitHub issues for Codex, pi and Kimi harness runners, the sandbox placement, cloud runners, and validating runner args at seal time; the PR body contains `Closes #16`.
- [ ] T094 [VERIFY: attest] The quickstart works on a clean checkout (US2, US6)
      attest: Angel follows `specs/004-claude-local-runner/quickstart.md` and notes any step that fails; the file is corrected in the same PR.

---

## Dependencies

- PR 1 < PR 2 < PR 3 < PR 4 (each depends on the one below).
- T002 blocks T092 only. T001 is attested before the PR 1 merge.
- Inside each `###` slice, a `[RED]` precedes its `[GREEN]`; slices of a PR run top to bottom.
- Parallel opportunity: none inside a slice (one file per slice); PR 1's `_proc` and stub slices touch different files and could run in parallel, but the unit cadence runs them in order.

## Implementation Strategy

MVP is PR 1 + PR 2: an approved order starts one contained, capped session against the stand-in. PR 3 adds crash recovery and the no-leak proof. PR 4 adds the paid real-CLI proof and closes #16.
