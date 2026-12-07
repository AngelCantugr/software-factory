# Tasks: Claude Local Runner (`claude@local`)

**Input**: `specs/004-claude-local-runner/` (spec.md, plan.md, research.md, data-model.md, contracts/claude-local-runner.md, s4-findings.md)

**Profile**: spec-kit-tdd, gh-stack, unit cadence. Four stacked PRs, bottom to top. Each layer is green and mergeable on its own (AGENTS.md).

**Tests**: `uv run pytest -q` after each layer; 0 skipped, 0 expected-to-fail. The stand-in `claude` (`tests/fakes/claude_stub.py`) records argv and environment; nothing in the default suite starts a real session.

**S4 state**: rounds 1-4 are recorded in `s4-findings.md` and the launch path is unblocked. `--bg` does not enforce a spend cap (row 37) and, by Angel's ruling of 2026-12-03, orders carry none: there is no `max_budget_cents` and no `--max-budget-usd`. Nothing waits on a spike.

**Conventions**: paths are repository-relative. `RunnerError` is raised with no arguments, outside any `except`, with no `__cause__`/`__context__` text. The allowlist is exactly `PATH`, `HOME`, `USER`. Handle = the CLI's short `id`; lookup is by `name == factory/<order_id>` and `realpath(cwd)`.

---

## PR 1: Spike record, process and argument layer (`004-claude-local-runner-1-spike-args`)

**Goal**: the verified S4 record, the bounded subprocess helper, argument validation, the environment allowlist, and the stand-in executable. Nothing launches yet.

- [x] T001 [VERIFY: attest] S4 record complete for the launch path (FR-001, SC-006)
      attest: Angel confirms `specs/004-claude-local-runner/s4-findings.md` rows 1-37 are final, and that no `[unverified]` row left is relied on by `plan.md`'s decision rules.
      evidence: attest at=2026-12-04T16:57:16Z — Angel, 2026-12-04T16:56:58Z, in the project thread: "confirmed" (answering the card: Confirm T001 and T002 attests so layers 1 and 2 can be submitted?).
- [x] T002 [VERIFY: attest] Spend source and cap question closed in `s4-findings.md` (FR-001, SC-005)
      attest: Angel confirms rows 36-37 (token usage in the transcript; `--bg` does not enforce `--max-budget-usd`) and the 2026-12-03 ruling that orders carry no spend cap are recorded in `s4-findings.md` and `spec.md` (amendments A-001, A-002). Nothing waits on this.
      evidence: attest at=2026-12-04T16:57:17Z — Angel, 2026-12-04T16:56:58Z, in the project thread: "confirmed" (answering the card: Confirm T001 and T002 attests so layers 1 and 2 can be submitted?).
- [x] T003 [SKIP-TDD: empty package marker, no behaviour] Create `src/software_factory/runners/__init__.py` (empty).

### Bounded subprocess

- [x] T004 [RED] Write failing test: a timeout and a non-zero exit each raise a bare `RunnerError` with `args == ()`, no `__cause__`, no `__context__`, and no runner text anywhere in `repr(exc)` — `tests/unit/test_claude_local_proc.py::test_failure_raises_bare_runner_error` (FR-009, FR-010)
- [x] T005 [GREEN] Implement `RunnerError` and a minimal `run_bounded(argv, *, timeout, env, cwd=None) -> bytes` that kills the child on timeout and raises the bare error on timeout or non-zero exit (raise outside `except`) — `src/software_factory/runners/_proc.py` (pairs: T004)
- [x] T006 [RED] Write failing test: stdout is read through an anonymous temporary file; with the default `max_bytes` (64 KiB) a child printing 1 MiB returns at most 64 KiB, with `max_bytes=1 MiB` a 200 KiB child output comes back whole; stderr never appears in the return — `tests/unit/test_claude_local_proc.py::test_stdout_bounded_and_stderr_discarded` (FR-009, FR-010) (amended: A-005)
- [x] T007 [GREEN] Add a per-call `max_bytes` bound (default 64 KiB), anonymous stdout capture and `stderr=DEVNULL` to `run_bounded` — `src/software_factory/runners/_proc.py` (pairs: T006) (amended: A-003)
- [x] T008 [RED] Write failing test: arguments are passed verbatim with no shell, so an argument of `; echo pwned` or `$(id)` reaches the child unchanged — `tests/unit/test_claude_local_proc.py::test_args_are_not_interpreted_by_a_shell` (FR-010)
- [x] T009 [GREEN] Make `run_bounded` pass argv as a list with `shell=False` and an explicit `env`, so metacharacters in an argument are never interpreted — `src/software_factory/runners/_proc.py` (pairs: T008)

### Argument validation

- [x] T010 [RED] Write failing test: a valid sealed `launch_description` parses to a frozen `LaunchArgs` carrying `model`, `brief`, `repo`, `base_sha`, `branch`, `permission_mode` — `tests/unit/test_claude_local_args.py::test_valid_args_parse` (FR-005, FR-007)
- [x] T011 [GREEN] Implement `LaunchArgs` and `parse_launch_args(order_id, launch_description)` for the valid case — `src/software_factory/runners/claude_local_args.py` (pairs: T010)
- [x] T012 [RED] Write failing test (parametrized): `permission_mode` of `bypassPermissions`, `auto`, `manual`, `""`, `None`, or absent raises `RunnerError`; `acceptEdits`, `dontAsk`, `plan` pass — `tests/unit/test_claude_local_args.py::test_permission_mode_allowlist` (FR-007)
- [x] T013 [GREEN] Enforce the allowed modes `acceptEdits | dontAsk | plan` — `src/software_factory/runners/claude_local_args.py` (pairs: T012)
- [x] T014 [RED] Write failing test (parametrized): an unknown key in `args`, a non-object `args`, an empty or non-string `brief`, and an empty `model` each raise `RunnerError` — `tests/unit/test_claude_local_args.py::test_shape_refusals` (FR-005; Edge Cases)
- [x] T015 [GREEN] Enforce exact `args` keys and types — `src/software_factory/runners/claude_local_args.py` (pairs: T014)
- [x] T016 [RED] Write failing test (parametrized): a relative or missing `repo`, a `base_sha` that is not 40 lowercase hex, a `branch` other than `factory/<order_id>`, and an `order_id` that is not a safe single path component (`..`, `a/b`, empty, leading `-`, NUL) each raise `RunnerError` — `tests/unit/test_claude_local_args.py::test_repo_sha_branch_and_order_id_refused` (FR-004, FR-011)
- [x] T017 [GREEN] Enforce absolute `repo`, 40-hex `base_sha`, `branch == factory/<order_id>` and the safe `order_id` pattern — `src/software_factory/runners/claude_local_args.py` (pairs: T016)

### Environment allowlist

- [x] T018 [RED] Write failing test: from a polluted environment (`ANTHROPIC_API_KEY`, `ANTHROPIC_MODEL`, `LOGNAME`, `SHELL`, `TMPDIR`, `AWS_SECRET_ACCESS_KEY`, `PATH`, `HOME`, `USER`) `build_env` keeps exactly `PATH`, `HOME`, `USER` and nothing else, and `ENV_ALLOWLIST == ("PATH", "HOME", "USER")` is the only definition — `tests/unit/test_claude_local_args.py::test_build_env_keeps_only_the_allowlist` (FR-006; S4 row 34)
- [x] T019 [GREEN] Implement `ENV_ALLOWLIST` and `build_env(environ)` — `src/software_factory/runners/claude_local_args.py` (pairs: T018)

### Stand-in executable

- [x] T020 [RED] Write failing test: running the stub as `claude --bg ...` in mode `ok` prints `backgrounded · <8 hex> · <name>`, appends one JSON line (argv, selected environment, cwd) to its log, and `agents --json --all --cwd <dir>` lists that session with the keys `pid, id, cwd, kind, startedAt, sessionId, name, status, state` — `tests/unit/test_claude_stub.py::test_ok_mode_records_and_lists` (FR-012)
- [x] T021 [GREEN] Implement the stand-in `claude` (mode `ok`, durable call log, `--bg` and `agents --json --all --cwd`) — `tests/fakes/claude_stub.py` (pairs: T020)
- [x] T022 [RED] Write failing test: mode `fail` exits non-zero, mode `hang` sleeps past any timeout, and mode `canary` prints the canary string on stdout, stderr and in its exit text — `tests/unit/test_claude_stub.py::test_fail_hang_and_canary_modes` (FR-012; SC-002)
- [x] T023 [GREEN] Implement stub modes `fail`, `hang` and `canary` — `tests/fakes/claude_stub.py` (pairs: T022)
- [x] T024 [RED] Write failing test: mode `dup` lists two entries for one name, `badjson` prints invalid JSON from `agents`, and `delay` lists nothing for the first N listing calls — `tests/unit/test_claude_stub.py::test_listing_modes` (FR-012; SC-002)
- [x] T025 [GREEN] Implement stub listing modes `dup`, `badjson` and `delay` — `tests/fakes/claude_stub.py` (pairs: T024)

### Layer check

- [x] T026 [VERIFY: check] PR 1 suite is green with 0 skipped (FR-012, SC-004)
      check: `uv run pytest -q`
      evidence: check exit=0 tree=03c4354bee5e84366faa288374302d5a13440b57 log-sha256=484e5b5267a004bc277e4a29d09c0c4aa6885597e3655fa14a9855a34038b7c5 at=2026-12-04T06:40:44Z

---

## PR 2: Launch, worktree and receipt (`004-claude-local-runner-2-launch`)

**Goal**: US2 and US5. An approved order starts exactly one contained session. `lookup` raises `RunnerError()` until PR 3.

### Argument vector

- [x] T027 [RED] Write failing test: the recorded argv is exactly `<abs claude> --bg --model <model> --permission-mode <mode> --setting-sources "" --strict-mcp-config -n factory/<order_id> -- <brief>` with `cwd` the order worktree, the brief after `--`, and no `--max-budget-usd` or other budget flag anywhere in it — `tests/integration/test_claude_local_launch.py::test_argv_has_isolation_flags_and_brief_after_separator` (FR-005, FR-006, FR-007) (amended: A-008)
- [x] T028 [GREEN] Implement `ClaudeLocalRunner` (`RUNNER_ID = "claude@local"`, `__init__`) and the argv builder for the start call — `src/software_factory/runners/claude_local.py` (pairs: T027)
- [x] T029 [RED] Write failing test: with `ANTHROPIC_MODEL=other` in the process environment the session still gets the sealed `--model`, and the stub's recorded environment holds only `PATH`, `HOME`, `USER` — `tests/integration/test_claude_local_launch.py::test_sealed_model_beats_environment_and_env_is_allowlisted` (FR-005, FR-006)
- [x] T030 [GREEN] Start the session with `build_env` and the sealed model only — `src/software_factory/runners/claude_local.py` (pairs: T029)

### Worktree and receipt

- [x] T031 [RED] Write failing test: after `launch` the worktree `<root>/<order_id>/work` is a checkout at `base_sha` on `factory/<order_id>`, `<root>` and the order directory are mode 0700, and `receipt.json` is mode 0600 holding `{"order_id","handle","base_sha"}` — `tests/integration/test_claude_local_launch.py::test_worktree_and_receipt_layout` (FR-004; data-model)
- [x] T032 [GREEN] Implement root resolution (`SF_RUNNER_ROOT`, default `~/.software-factory/runners`), `git worktree add` with `-c core.hooksPath=/dev/null`, and the receipt write — `src/software_factory/runners/claude_local.py` (pairs: T031)
- [x] T033 [RED] Write failing test: a symlinked order directory, a symlinked `work` path, and a root that is a symlink are each refused with a bare `RunnerError` and nothing is created or followed — `tests/integration/test_claude_local_launch.py::test_symlinked_paths_refused` (FR-011)
- [x] T034 [GREEN] Refuse symlinks when creating or reusing a checkout directory — `src/software_factory/runners/claude_local.py` (pairs: T033)

### Exactly one session

- [x] T035 [RED] Write failing test: `launch` returns the stub's short `id` as the handle, the stub records exactly one start, and (via one shared helper used by every launching test) the source repository's `git status --porcelain`, `git rev-parse HEAD` and tree snapshot (`tests/support/tree.py`) are unchanged and its `git branch --list` equals the prior list plus exactly `factory/<order_id>` — `tests/integration/test_claude_local_launch.py::test_launch_starts_one_session_and_returns_short_id` (FR-003, FR-004, SC-003)
- [x] T036 [GREEN] Implement the listing parser (`claude agents --json --all`, called with `max_bytes=1 MiB` so a listing above 64 KiB still parses) and `launch` start-and-parse-id — `src/software_factory/runners/claude_local.py` (pairs: T035) (amended: A-004)
- [x] T037 [RED] Write failing test: a second `launch` for the same order returns the same handle and the stub records still one start, because a session named `factory/<order_id>` with the order's `realpath(cwd)` is already listed — `tests/integration/test_claude_local_launch.py::test_second_launch_starts_nothing` (FR-003; S4 row 23)
- [x] T038 [GREEN] Check the listing before starting and return the listed session's `id` — `src/software_factory/runners/claude_local.py` (pairs: T037)
- [x] T039 [RED] Write failing test: receipt present but no listed session raises `RunnerError` and starts nothing; two listed sessions for the order (`dup`) raises `RunnerError` — `tests/integration/test_claude_local_launch.py::test_receipt_without_session_and_duplicates_refused` (FR-003, FR-008)
- [x] T040 [GREEN] Refuse a relaunch with a receipt but no listed session, and any duplicate listing — `src/software_factory/runners/claude_local.py` (pairs: T039)
- [x] T041 [RED] Write failing test: an existing worktree with no receipt at the same SHA and branch is reused and launched — `tests/integration/test_claude_local_launch.py::test_existing_checkout_same_sha_is_reused` (Edge Cases)
- [x] T042 [GREEN] Implement the reuse-or-refuse rule for an existing checkout — `src/software_factory/runners/claude_local.py` (pairs: T041)
- [x] T043 [RED] Write failing test: an existing worktree at a different SHA or on a different branch raises `RunnerError` and touches nothing — `tests/integration/test_claude_local_launch.py::test_existing_checkout_mismatch_refused` (Edge Cases)
- [x] T044 [GREEN] Refuse a mismatched existing checkout — `src/software_factory/runners/claude_local.py` (pairs: T043)
- [x] T045 [RED] Write failing test: two different orders for the same repository launched concurrently each get their own checkout and branch and neither sees the other's — `tests/integration/test_claude_local_launch.py::test_two_orders_same_repo_concurrently` (Edge Cases)
- [x] T046 [GREEN] Make worktree creation per-order and safe under concurrency — `src/software_factory/runners/claude_local.py` (pairs: T045)

### Refusals leave nothing behind

- [x] T047 [RED] Write failing test (parametrized over bad mode, unknown key, relative repo, malformed SHA, wrong branch, unsafe order id): the call raises `RunnerError`, the stub records 0 starts, no checkout or receipt exists, and `git branch --list` is unchanged — `tests/integration/test_claude_local_launch.py::test_refusals_start_nothing_and_leave_no_branch` (FR-007, FR-011)
- [x] T048 [GREEN] Validate before any side effect in `launch` — `src/software_factory/runners/claude_local.py` (pairs: T047)
- [x] T049 [RED] Write failing test: an absolute `repo` that is not a git repository raises `RunnerError`, the stub records 0 starts, no checkout or receipt exists, and the branch list of any other repository is unchanged — `tests/integration/test_claude_local_launch.py::test_non_git_repo_refused` (FR-004; Edge Cases)
- [x] T050 [GREEN] Refuse a `repo` that `git rev-parse --git-dir` does not accept, before any side effect — `src/software_factory/runners/claude_local.py` (pairs: T049)
- [x] T051 [RED] Write failing test: a well-formed 40-hex `base_sha` absent from the repository raises `RunnerError`, `git worktree add` leaves no checkout, the stub records 0 starts, no receipt exists and the branch list is unchanged — `tests/integration/test_claude_local_launch.py::test_absent_base_sha_refused` (FR-004, FR-007; US2 scenario 5) (amended: A-006)
- [x] T052 [GREEN] Check the commit with `git cat-file -e <sha>^{commit}` before creating the worktree and remove nothing else — `src/software_factory/runners/claude_local.py` (pairs: T051)
- [x] T053 [RED] Write failing test: a missing or non-executable `claude` raises `RunnerError` and removes the worktree and branch the launch created — `tests/integration/test_claude_local_launch.py::test_missing_cli_cleans_up` (Edge Cases)
- [x] T054 [GREEN] Clean up only failures that precede any start of the CLI — `src/software_factory/runners/claude_local.py` (pairs: T053)
- [x] T055 [RED] Write failing test: a non-zero exit or a timeout from `claude --bg` raises `RunnerError` and leaves the checkout in place — `tests/integration/test_claude_local_launch.py::test_cli_failure_after_start_keeps_the_checkout` (Edge Cases)
- [x] T056 [GREEN] Keep the checkout when the CLI was invoked and failed — `src/software_factory/runners/claude_local.py` (pairs: T055)

### Text never leaks (launch side)

- [x] T057 [RED] Write failing test (four cases: missing executable, non-zero exit, hang, bad base SHA, each with a canary in the CLI and git output): 0 occurrences of the canary in the exception message and chain, the order store directory and its export — `tests/integration/test_claude_local_text.py::test_launch_failures_never_carry_runner_text` (FR-009, SC-002)
- [x] T058 [GREEN] Route every launch failure through one argument-less `RunnerError` raised outside `except` — `src/software_factory/runners/claude_local.py` (pairs: T057)

### Core wiring

- [x] T059 [RED] Write failing test: an `OrderCore` with `runners={RUNNER_ID: ClaudeLocalRunner(root=tmp, claude=<stub>)}` takes an order through approve and dispatch to `running` with the stub's `id` stored as the handle, and one stub start — `tests/integration/test_claude_local_launch.py::test_core_dispatch_records_handle` (FR-002, SC-001)
- [x] T060 [GREEN] Make `lookup` raise `RunnerError()` until PR 3 and export `ClaudeLocalRunner` from the package — `src/software_factory/runners/claude_local.py`, `src/software_factory/runners/__init__.py` (pairs: T059)
- [x] T061 [VERIFY: check] The core and the `Runner` protocol are unchanged by this feature (FR-002)
      check: `git diff --exit-code origin/main -- src/software_factory/core.py src/software_factory/runner.py`
      evidence: check exit=0 tree=6dd82830cc04b9a676a798752d2d8f08813cf921 log-sha256=96a8eb1b916ec6b0c88d65c1d4de216f4b4bd743b903a89de6e83509f863c63c at=2026-12-04T07:28:36Z
- [x] T062 [VERIFY: check] PR 2 suite is green with 0 skipped (FR-012, SC-004) (amended: A-009)
      check: `uv run pytest -q`
      evidence: check exit=0 tree=eafed5f5921f43fab6a226752d3f1a08c68575b5 log-sha256=d5ae3091f4998a41313eabfe160f308268ced7aa4e0750ae6a29730676b30867 at=2026-12-04T07:35:56Z

---

## PR 3: Lookup, crash recovery and text (`004-claude-local-runner-3-lookup-text`)

**Goal**: US3 and US4. A crash between launch and commit finds the session, not a second one; no runner text leaks.

### Full model id

- [x] T093 [RED] Write failing test (parametrized: the alias `haiku`, `sonnet`, an empty string, `claude`, `claude-` and a model with a space): `parse_launch_args` raises `RunnerError`, and `claude-sonnet-5-5` and `claude-haiku-5-5` still parse — `tests/unit/test_claude_local_args.py::test_model_must_be_a_full_id` (FR-005) (from: T062)
- [x] T094 [GREEN] Refuse a `model` that is not a full id of the form `claude-<name>-<version>` — `src/software_factory/runners/claude_local_args.py` (FR-005) (from: T062) (pairs: T093)

### Lookup

- [x] T063 [RED] Write failing test (real process kill with `tests/support/procs_kill.py` and `tests/integration/_crash_helpers.py`, clock injected past the 60 s launch grace): kill between launch and commit, restart, resolve; the order is `running` with the same handle and the stub recorded exactly one start; repeated for 20 orders in fresh stores, 10 of them crashed. A second test forges a `late_handle` race through the store (as 003 FR-008b does) and ends with the stored handle equal to the listed `id`; a third lists a session with `state: done` and still gets its `id`; a fourth launches with a well-formed 40-hex `base_sha` absent from the repository and, through `OrderCore` with the clock past the launch grace, the order ends `failed` with `LAUNCH_NOT_FOUND` — `tests/integration/test_claude_local_crash.py::test_crash_between_launch_and_commit_finds_the_session` (FR-003, FR-004, FR-008, SC-001; US2 scenario 5, US3) (amended: A-007)
- [x] T064 [GREEN] Implement `lookup` over the bounded listing: exactly one entry whose `name == factory/<order_id>` and `realpath(cwd)` equals the order worktree returns its `id`, other names and cwds are ignored, `state` is not consulted, and it issues only listing calls — `src/software_factory/runners/claude_local.py` (pairs: T063)

- [x] T065 [RED] Write failing test: with no receipt, no checkout and an empty listing `lookup` returns `None` and the stub records only listing calls, nothing else — `tests/integration/test_claude_local_lookup.py::test_unknown_order_returns_none` (FR-008; Edge Cases)
- [x] T066 [GREEN] Return `None` when the listing has no entry and there is neither a receipt nor a checkout — `src/software_factory/runners/claude_local.py` (pairs: T065)
- [x] T067 [RED] Write failing test (stub `delay`, injected `sleep`): a receipt with a listing empty for two calls returns the handle on the third try; empty for all three tries returns `None` after exactly 3 listing calls and 2 injected sleeps of 1 s — `tests/integration/test_claude_local_lookup.py::test_slow_listing_is_retried_then_none` (FR-008; plan Risks)
- [x] T068 [GREEN] Add the bounded retry (3 tries, 1 s, injectable `sleep`) — `src/software_factory/runners/claude_local.py` (pairs: T067)
- [x] T069 [RED] Write failing test (parametrized: listing timeout, non-zero exit, invalid JSON, two entries for the order): `lookup` raises a bare `RunnerError` — `tests/integration/test_claude_local_lookup.py::test_unreadable_or_ambiguous_listing_is_inconclusive` (FR-008)
- [x] T070 [GREEN] Map listing failures and duplicates to `RunnerError()` — `src/software_factory/runners/claude_local.py` (pairs: T069)

### Crash and `late_handle`


### Text never leaks (lookup side)

- [x] T071 [RED] Write failing test (two cases: invalid listing with a canary, two sessions for one order with a canary): 0 occurrences of the canary in the exception message and chain, the store directory and its export — `tests/integration/test_claude_local_text.py::test_lookup_failures_never_carry_runner_text` (FR-009, SC-002)
- [x] T072 [GREEN] Remove any runner text from the `lookup` failure path — `src/software_factory/runners/claude_local.py` (pairs: T071)

### Timings

- [x] T073 [SKIP-TDD: Taskfile wiring only; the timing logic is exercised by T074] Add `runner:time` (three timed full-suite runs, as 003's `journeys:time`) writing `specs/004-claude-local-runner/timings.md` — `Taskfile.yml`
- [x] T074 [VERIFY: check] Three timed runs each pass with 0 skipped and add under 30 s (SC-004)
      check: `task runner:time`
      evidence: check exit=0 tree=7531227de2e93d07dbbdcab8ae65f624fa6b0c6d log-sha256=1fa6fed0626dc643a042b3ba8dc06314a2e557155926f31a6e64cbe1abc44a88 at=2026-12-04T08:03:14Z
- [x] T075 [VERIFY: check] PR 3 suite is green with 0 skipped (FR-012, SC-004) (amended: A-010)
      check: `uv run pytest -q`
      evidence: check exit=0 tree=462d33fa9d7c9195b6d5fb9d409f8b41f274208e log-sha256=01725f45a3b39f6eea38103e35affabdf4ed74527aa62bae537cb6b98f2d4da7 at=2026-12-04T08:04:38Z

---

## PR 4: Acceptance on demand (`004-claude-local-runner-4-acceptance`)

**Goal**: US6. One confirmation-gated, opt-in paid run against the real CLI closes #16. Merge waits for T090, which needs Angel.

### Wrapper

- [x] T076 [RED] Write failing test: without `SF_ACCEPTANCE=1` the wrapper prints why, exits 0, runs no pytest and appends no line — `tests/unit/test_acceptance_wrapper.py::test_no_opt_in_runs_nothing` (FR-013, FR-014)
- [x] T077 [GREEN] Implement the opt-in check — `scripts/acceptance_claude_local.py` (pairs: T076)
- [x] T078 [RED] Write failing test: with opt-in but no TTY, or an answer other than `yes`, the wrapper exits 2, runs no pytest, appends no line, and the prompt shown names the model and says the run is paid — `tests/unit/test_acceptance_wrapper.py::test_confirmation_required_and_shows_the_cap` (FR-013)
- [x] T079 [GREEN] Implement the typed `yes` confirmation naming the model — `scripts/acceptance_claude_local.py` (pairs: T078)
- [x] T080 [RED] Write failing test: after `yes`, the wrapper runs pytest on `acceptance/`, appends exactly one line (date, CLI version, token usage, duration, `pass` or `fail`) to `specs/004-claude-local-runner/acceptance-runs.md`, exits with pytest's code, and a missing or logged-out CLI exits 1 with a `fail` line — `tests/unit/test_acceptance_wrapper.py::test_run_appends_one_line_and_propagates_exit` (FR-014)
- [x] T081 [GREEN] Implement the run, token usage read from the transcript (row 36), failing closed when unreadable, line append and exit codes — `scripts/acceptance_claude_local.py` (pairs: T080)
- [x] T082 [RED] Write failing test (against the stub, which gains `stop` and `rm` verbs addressed by short `id`): teardown stops then removes every session it started, runs `git worktree remove` and `git branch -D`, asserts 0 sessions remain for its order ids, and a failing `stop` makes the teardown raise — `tests/unit/test_acceptance_teardown.py::test_teardown_stops_removes_and_asserts_zero_remain` (FR-013; S4 rows 31-33)
- [x] T083 [GREEN] Add the `stop` and `rm` verbs to the stand-in and implement the teardown helper — `acceptance/teardown.py`, `tests/fakes/claude_stub.py` (pairs: T082)

### Real-CLI test

- [x] T084 [RED] Write failing test: `acceptance/test_claude_local_real.py` exists, defines `test_real_claude_local_launch`, and the default collection (`uv run pytest --collect-only -q`) lists nothing under `acceptance/`, with `testpaths` still `["tests"]` — `tests/contract/test_acceptance_excluded.py::test_acceptance_test_exists_and_is_excluded_from_default_collection` (FR-013: excluded, not skipped)
- [x] T085 [GREEN] Implement the real-CLI acceptance test (create, approve, seal, dispatch, lookup after a simulated crash, `late_handle`, canary, then the teardown helper; fails when the CLI is missing or logged out) — `acceptance/test_claude_local_real.py` (pairs: T084)

### Wiring and gate

- [x] T086 [SKIP-TDD: Taskfile wiring and an empty result file; the logic is tested by T076-T081] Add `task acceptance:claude-local` calling `scripts/acceptance_claude_local.py` and create `specs/004-claude-local-runner/acceptance-runs.md` with its header — `Taskfile.yml`, `specs/004-claude-local-runner/acceptance-runs.md`
- [x] T087 [RED] Write failing test: `tests/contract/test_sc_coverage.py` holds `004/SC-001` to `004/SC-006`, each mapped to the artifact `plan.md` names, and every listed node id exists in real collection — `tests/contract/test_sc_coverage.py::test_every_004_success_criterion_has_named_tests` (004/SC-001..004/SC-006)
- [x] T088 [GREEN] Add the `004/SC-nnn` mapping (SC-004 to `timings.md`, SC-005 to `acceptance-runs.md`, SC-006 to `s4-findings.md`) — `tests/contract/test_sc_coverage.py` (pairs: T087)
- [x] T089 [VERIFY: check] PR 4 suite is green with 0 skipped (FR-012, SC-004) (amended: A-011)
      check: `uv run pytest -q`
      evidence: check exit=0 tree=2425c5f7e0eb4ba8bfe5b94aeecac697795b4ce2 log-sha256=b2a48f9830aa797e6f6653cb8bf2e80717b498e689014560da3180f6c364cb53 at=2026-12-04T08:28:24Z
- [x] T090 [VERIFY: attest] One real paid acceptance run passes (SC-005, FR-013, FR-014)
      attest: Angel runs `SF_ACCEPTANCE=1 task acceptance:claude-local`, types `yes`, and the checked-in `acceptance-runs.md` gains one `pass` line with token usage recorded and 0 sessions left after teardown. 
- [x] T091 [VERIFY: attest] Follow-up issues exist and #16 closes (FR-015)
      attest: links, in the PR body, to GitHub issues for Codex, pi and Kimi harness runners, the sandbox placement, cloud runners, and validating runner args at seal time; the PR body contains `Closes #16`.
- [x] T092 [VERIFY: attest] The quickstart works on a clean checkout (US2, US6; SC-001, SC-005) (amended: A-012)
      attest: Angel follows `specs/004-claude-local-runner/quickstart.md` and notes any step that fails; the file is corrected in the same PR.

---

## Dependencies

- PR 1 < PR 2 < PR 3 < PR 4 (each depends on the one below).
- T001 is attested before the PR 1 merge.
- Inside each `###` slice, a `[RED]` precedes its `[GREEN]`; slices of a PR run top to bottom.
- Parallel opportunity: none inside a slice (one file per slice); PR 1's `_proc` and stub slices touch different files and could run in parallel, but the unit cadence runs them in order.

## Implementation Strategy

MVP is PR 1 + PR 2: an approved order starts one contained session against the stand-in. PR 3 adds crash recovery and the no-leak proof. PR 4 adds the paid real-CLI proof and closes #16.
