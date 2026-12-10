# Tasks: Claude Local Observation (`claude@local`)

**Input**: `specs/005-claude-local-observation/` (spec.md, plan.md, research.md, data-model.md, contracts/core-operations.md, contracts/runner-observation.md, quickstart.md)

**Profile**: spec-kit-tdd, gh-stack, unit cadence. Five stacked PRs, bottom to top. Each layer is green and mergeable on its own (AGENTS.md).

**Tests**: `uv run pytest -q` after each layer; 0 skipped, 0 expected-to-fail. The stand-in `claude` (`tests/fakes/claude_stub.py`), the fake runner (`tests/fakes/runner.py`) and an injected clock; nothing in the default suite starts a real session.

**S7 state**: not run. T001 runs it before any adapter code. An answer outside the "S7 rules" paragraphs of `research.md` amends the spec, and re-runs the plan review, before PR 2.

**Conventions**: paths are repository-relative. `RunnerError` is raised with no arguments, outside any `except`, with no `__cause__`/`__context__` text. The environment is exactly `PATH`, `HOME`, `USER`. No spend cap is passed. A session of an order is a listing entry with `name == factory/<order_id>`, `realpath(cwd) == realpath(<root>/<order_id>/work)` and an 8-hex `id`. `src/` must not contain the words `tests/contract/test_store_seam.py` forbids (`reconcile`, `recovered`, `last_commit`, `write_request`, `order.lock`). The runner's environment hides `GIT_AUTHOR_*`, so every real-git test of `collect` and `release` writes `user.name` and `user.email` into a temporary `HOME/.gitconfig` and passes that `HOME` to the runner.

---

## PR 1: S7 spike and sealed time limit (`005-claude-local-observation-1-spike-limit`)

**Goal**: the checked-in S7 record, and a time limit sealed and hashed with every order. Nothing observes yet.

- [x] T001 [SKIP-TDD: spike, exploration of the installed CLI, no product code] Run the S7 spike with `claude-haiku-5-5` sessions in a throwaway branch of a trusted repository, remove every session and worktree afterwards, and write `specs/005-claude-local-observation/s7-findings.md` with the command and observed output for each claim: listed `state`, `status` and `pid` for a finished, failed, stopped, permission-blocked, externally killed and post-restart session (including whether a naturally finished one keeps `pid` and `status`); the transcript path and its directory mangling (research R5); whether `stop` ends the processes the session started; exit behaviour of `stop` and `rm` on a finished, already stopped and already removed session; whether `rm` touches a runner-made worktree with uncommitted changes or its branch; whether `agents --json --all --cwd <deleted dir>` still lists the session; what a `--bg` session does at an unanswered permission prompt. A question not run is marked `[unverified]`. (FR-001)
- [x] T002 [VERIFY: attest] S7 record complete and consistent with the plan (FR-001)
      attest: Angel confirms `specs/005-claude-local-observation/s7-findings.md` answers each T001 question or marks it `[unverified]`, and that every answer falls inside the matching "S7 rules" paragraph of `research.md`, or the spec has been amended.
      evidence: attest at=2026-12-08T00:25:00Z — "confirm an apply" (Angel, 2026-12-08T00:22:33Z, replying to the ask to confirm s7-findings.md and approve the cancel change, applied as A-001 and A-002)
- [x] T003 [RED] Write failing test: a draft that names no limit is sealed with `launch_description.time_limit_seconds == 21600`, and the request hash covers it (changing it changes the hash) — `tests/unit/test_time_limit.py::test_default_limit_is_sealed_and_hashed` (FR-008)
- [x] T004 [GREEN] Default `time_limit_seconds` to 21600 in `_seal_order` before the hash is computed, without mutating the stored draft — `src/software_factory/core.py`; also update the expectations that compare a sealed request to its draft in `tests/unit/test_seal.py`, `tests/integration/test_seal_crash.py` and `tests/integration/test_dispatch_launch.py` (FR-008) (pairs: T003)
- [x] T005 [RED] Write failing test (parametrized): `0`, `-1`, `86401`, `1.5`, `"60"`, `True` and `None` are each refused at seal with `INVALID_FIELD` and `field == "launch_description.time_limit_seconds"`, the order stays `draft`; `1` and `86400` seal unchanged — `tests/unit/test_time_limit.py::test_limit_bounds_and_types` (FR-008)
- [x] T006 [GREEN] Refuse anything but an `int` (not `bool`) from 1 to 86400 at seal — `src/software_factory/core.py` (FR-008) (pairs: T005)
- [x] T007 [VERIFY: check] PR 1 suite is green with 0 skipped (FR-017, SC-006)
      check: `uv run pytest -q`
      evidence: check exit=0 tree=c03898f5d4f3ad6dd90c460adc8d2ace10fb9a3c log-sha256=29a5644a77b4ae1a5f90d5492934e87c53ab9c1f683aac1dd10b7db31ee1f832 at=2026-12-07T23:50:51Z

---

## PR 2: Runner operations for `claude@local` (`005-claude-local-observation-2-runner`)

**Goal**: `poll`, `cancel`, `collect` and `release` on the port and in the adapter, including the factory's commit. Nothing in the core calls them yet.

### Port, fake and stand-in

- [x] T008 [SKIP-TDD: pure rename, no new behaviour] Rename the fake's launch-gate method `FakeRunner.release` to `open_launch_gate` and its callers — `tests/fakes/runner.py`, `tests/integration/test_dispatch_concurrency.py`, `tests/integration/test_resolve.py`, `tests/journeys/test_late_handle.py`, `tests/unit/test_fake_runner.py`
- [x] T009 [RED] Write failing test: `FakeRunner` offers `poll`, `cancel`, `collect` and `release`, logs each call durably with a per-method count, and each can be told what to return or raise; `Poll(state, last_activity)` and `Outputs(branch, checkout)` are importable from `software_factory.runner` — `tests/unit/test_fake_runner.py::test_observation_methods_are_logged_and_scriptable` (FR-002)
- [x] T010 [GREEN] Add `Poll`, `Outputs` and the four protocol methods (`poll(order_id, handle)`, `cancel(order_id, handle)`, `collect(order_id, handle, launch_description)`, `release(order_id, handle, launch_description)`) and implement them on the fake — `src/software_factory/runner.py`, `tests/fakes/runner.py` (FR-002) (pairs: T009)
- [x] T011 [RED] Write failing test: the stand-in can set a session's `state` (and keep or drop `pid`/`status`), `stop` marks a session `stopped` and drops `pid`/`status`, and `stop`, `rm` and `agents` can each be made to fail, hang or print a canary independently — `tests/unit/test_claude_stub.py::test_stop_states_and_per_command_failures`, and, if S7 says so, `agents --cwd <deleted dir>` lists nothing (FR-017)
- [x] T012 [GREEN] Extend the stand-in with settable states, a working `stop` and per-command failure, hang and canary modes — `tests/fakes/claude_stub.py` (FR-017) (pairs: T011)

### Handle check and poll

- [x] T013 [RED] Write failing test (parametrized over the four methods and the handles `None`, `""`, `123`, `"ABCDEF12"`, `"abcdef1"`, `"abcdef123"`, `"../abcde"`, and an unsafe order id): a bare `RunnerError` and the stand-in log shows 0 commands — `tests/integration/test_observation_poll.py::test_bad_handle_or_order_id_runs_no_command` (FR-002)
- [x] T014 [GREEN] Add the control mixin with the shared input check, move the constants both modules need into `claude_local_args.py`, and mix it into `ClaudeLocalRunner` (the mixin never imports its host) — `src/software_factory/runners/claude_local_control.py`, `src/software_factory/runners/claude_local_args.py`, `src/software_factory/runners/claude_local.py` (FR-002) (pairs: T013)
- [x] T015 [RED] Write failing test (parametrized): the one session whose `id` is the handle maps `working` and `blocked` to `running`, `done` and `stopped` to `finished`, `failed` to `failed`, and any other or missing `state` to `unknown` (use the S7 values where they differ) — `tests/integration/test_observation_poll.py::test_state_mapping` (FR-003)
- [x] T016 [GREEN] Make the listing helper return entries and implement `poll` with the state table as data in one place — `src/software_factory/runners/claude_local.py`, `src/software_factory/runners/claude_local_control.py`; also add this method's cases to `tests/integration/test_claude_local_text.py::test_observation_failures_never_carry_runner_text` (a canary in every failing output: 0 occurrences in return values, messages, `repr` and chains) and `::test_observation_commands_use_the_allowlist` (exactly `PATH`, `HOME`, `USER`, no shell, no budget flag) (FR-003) (pairs: T015)
- [x] T017 [RED] Write failing test (parametrized): no matching session, two matching sessions, or one match with another `id` give `unknown`; a listing that times out, exits non-zero or is invalid JSON raises a bare `RunnerError`; no case runs `stop`, `rm` or git — `tests/integration/test_observation_poll.py::test_unknown_is_distinct_from_unreadable`; the two-sessions and other-`id` cases are the ones that must fail first (FR-003; Edge Cases)
- [x] T018 [GREEN] Return `unknown` for absent or ambiguous sessions and raise for an unreadable listing — `src/software_factory/runners/claude_local_control.py` (FR-003) (pairs: T017)
- [x] T019 [RED] Write failing test: `last_activity` is the aware UTC `lstat` mtime of `$HOME/.claude/projects/<mangled checkout realpath>/<sessionId>.jsonl` (mangling as S7 records), and `None` when the file is missing, is a symlink or directory, or `sessionId` is not a UUID — `tests/integration/test_observation_poll.py::test_last_activity_from_transcript_mtime` (FR-003)
- [x] T020 [GREEN] Read the transcript timestamp with `lstat` only (if S7 found no stable path, delete T019 and T020 before starting them and assert `last_activity is None` in T015) — `src/software_factory/runners/claude_local_control.py` (FR-003) (pairs: T019)

### Cancel

- [x] T021 [RED] Write failing test: `cancel` runs `stop` then `rm` once each for every session of the order (including two), leaves another order's session and one with the same name in another directory untouched, succeeds with no matching session, and succeeds again when repeated — `tests/integration/test_observation_release.py::test_cancel_stops_only_this_orders_sessions` (FR-004, FR-007; SC-002)
- [x] T022 [GREEN] Implement `cancel` under the order's lock: `stop` then `rm` each matching id with a 30 s injectable `Timeouts.stop`, ignore the exit statuses, list again — `src/software_factory/runners/claude_local_control.py`, `src/software_factory/runners/claude_local.py`; also add this method's cases to `tests/integration/test_claude_local_text.py::test_observation_failures_never_carry_runner_text` (a canary in every failing output: 0 occurrences in return values, messages, `repr` and chains) and `::test_observation_commands_use_the_allowlist` (exactly `PATH`, `HOME`, `USER`, no shell, no budget flag) (FR-004) (pairs: T021)
- [x] T023 [RED] Write failing test (parametrized): `cancel` raises a bare `RunnerError` when `stop` hangs and the session still lists `working`, when the entry lists `stopped` but keeps `pid` or `status`, and when the second listing is unreadable (follow the S7 rule if a stopped session keeps `pid`) — `tests/integration/test_observation_release.py::test_cancel_raises_when_stop_unconfirmed` (FR-004)
- [x] T024 [GREEN] Confirm the stop only when every matching entry is gone or is in a stopped state with no `pid` and no `status` — `src/software_factory/runners/claude_local_control.py` (FR-004) (pairs: T023)
- [x] T098 [RED] Write failing test (real processes, stand-in): `cancel` kills a process whose working directory is the checkout and a detached one (new session) in a subdirectory, even with no listed session; one working outside the checkout, one in a sibling order's checkout and the test process itself (with its cwd moved into the checkout) survive — `tests/integration/test_observation_release.py::test_cancel_kills_processes_in_the_checkout` (FR-004, FR-007; SC-004)
- [x] T099 [GREEN] After `stop` and `rm`, scan the current user's processes (Linux `/proc/<pid>/cwd`, macOS `/usr/sbin/lsof -w -a -u <user> -d cwd -F pn`, run with the environment allowlist and at most 1 MiB read) and `SIGKILL` those working in the checkout, never the factory's own process or an ancestor; a process already gone is not an error — `src/software_factory/runners/claude_local_control.py` (FR-004) (pairs: T098)
- [x] T100 [RED] Write failing test (parametrized): `cancel` raises a bare `RunnerError` when the scan fails, times out or does not parse, when a process is still there on the second scan, and when the root, the order directory or the checkout is a symlink, in which case nothing is signalled; a canary in the scan output reaches no message, `repr` or chain — `tests/integration/test_observation_release.py::test_cancel_raises_when_processes_unconfirmed` (FR-004, FR-007; SC-003)
- [x] T101 [GREEN] Check each path component with `lstat` before signalling, scan again after the kill, and raise on a survivor or an unreadable scan — `src/software_factory/runners/claude_local_control.py` (FR-004) (pairs: T100)
- [x] T025 [RED] Write failing test: with the order lock held elsewhere, `cancel` raises a bare `RunnerError` after the injected bounded wait and runs no command; with the repository lock held elsewhere the same wait applies to `launch` — `tests/integration/test_observation_release.py::test_locks_have_a_bounded_wait` (FR-016)
- [x] T026 [GREEN] Take the order and repository locks with `LOCK_NB` and a bounded, injectable wait — `src/software_factory/runners/claude_local.py` (FR-016) (pairs: T025)

### Collect (the factory's commit)

- [x] T027 [RED] Write failing test (real git): `collect` commits a modified tracked file and an untracked file, not an ignored one, to `factory/<order-id>` with the message `factory/<order-id>: work left by the run`, returns `Outputs("factory/<order-id>", <root>/<order_id>/work)`, and a clean checkout or a second call gains 0 commits; with `pre-commit` and `post-commit` hooks in the source repository, an `fsmonitor` script, `commit.gpgsign=true` with `gpg.program` set to a marker script, and the checkout's `.git` file rewritten to a git directory holding a clean filter and hooks, none of them runs and the commit lands on the branch — `tests/integration/test_observation_commit.py::test_collect_commits_leftover_work_once` and `::test_collect_runs_no_hook_and_ignores_rewritten_gitfile` (FR-005, FR-016; SC-003, SC-007)
- [x] T028 [GREEN] Implement `collect` under the order's lock: find the git directory under `<git-common-dir>/worktrees/*` whose `gitdir` file names the checkout (never read the checkout's `.git` file), then with `--git-dir`/`--work-tree` and `-c core.hooksPath=/dev/null -c core.fsmonitor=false -c commit.gpgsign=false -c diff.ignoreSubmodules=all` run `status --porcelain`, `add -A`, `commit --no-verify`, all through `run_bounded` with `build_env` — `src/software_factory/runners/claude_local_control.py`; also add this method's cases to `tests/integration/test_claude_local_text.py::test_observation_failures_never_carry_runner_text` (a canary in every failing output: 0 occurrences in return values, messages, `repr` and chains) and `::test_observation_commands_use_the_allowlist` (exactly `PATH`, `HOME`, `USER`, no shell, no budget flag) (FR-005, FR-016) (pairs: T027)
- [x] T029 [RED] Write failing test (parametrized): a nested `.git` (file or directory) below the top level, a checkout whose HEAD is another branch or detached, and a failing git command each raise a bare `RunnerError` and commit nothing; nothing is merged or pushed — `tests/integration/test_observation_commit.py::test_collect_refuses_unsafe_checkout` (FR-005)
- [x] T030 [GREEN] Walk for nested `.git` entries without following symlinks and require HEAD `refs/heads/factory/<order-id>` — `src/software_factory/runners/claude_local_control.py` (FR-005) (pairs: T029)
- [x] T031 [RED] Write failing test (parametrized): a removed checkout, or a symlink in its place, returns `checkout=None` and runs no git; a symlink at the root or the order directory, or a launch description `parse_launch_args` rejects, raises; nothing outside the root is read or written — `tests/integration/test_observation_commit.py::test_collect_absent_checkout_and_symlinks` (FR-005, FR-007)
- [x] T032 [GREEN] Check the sealed launch description and each path component with `lstat` before any git command — `src/software_factory/runners/claude_local_control.py` (FR-005, FR-007) (pairs: T031)

### Release

- [x] T033 [RED] Write failing test (real git, stand-in; set the session explicitly to `done`): after `release` there are 0 listed sessions for the order (`rm` run once for each, including two sessions), no checkout and no worktree entry, uncommitted changes are gone, the branch tip is the same commit (past the base), the source repository's status and HEAD are unchanged, `receipt.json` stays, and a second `release` succeeds; a `done` session that still lists `pid` and `status: idle` is released too; with the checkout deleted by hand the session and this order's worktree entry still go, another stale entry and another order's session survive (list without `--cwd` if S7 says so); a session still listed after `rm`, a rewritten `.git` file and a moved source repository each raise a bare `RunnerError` — `tests/integration/test_observation_release.py::test_release_removes_sessions_and_checkout_keeps_branch`, `::test_release_after_checkout_removed_by_hand` and `::test_release_incomplete_raises` (FR-006, FR-007, FR-016; SC-003, SC-004; Edge Cases)
- [x] T034 [GREEN] Implement `release` under the order's lock: `stop`, `rm`, confirm none listed, then `git worktree remove --force` under the repository lock, skipping the git step only when git no longer lists the checkout and the directory is absent; never `prune`, never delete a branch (do not reuse `_remove_worktree`) — `src/software_factory/runners/claude_local_control.py`; also add this method's cases to `tests/integration/test_claude_local_text.py::test_observation_failures_never_carry_runner_text` (a canary in every failing output: 0 occurrences in return values, messages, `repr` and chains) and `::test_observation_commands_use_the_allowlist` (exactly `PATH`, `HOME`, `USER`, no shell, no budget flag) (FR-006) (pairs: T033)
- [x] T035 [RED] Write failing test: `release` of a session whose `state` is `working`, `blocked` or unrecognized raises, runs neither `stop` nor `rm`, and leaves the checkout — `tests/integration/test_observation_release.py::test_release_refuses_while_running` (FR-006)
- [x] T036 [GREEN] Refuse before touching anything unless every matching entry's `state` is `done`, `stopped` or `failed` (`pid` and `status` are checked after `stop`, not here) — `src/software_factory/runners/claude_local_control.py` (FR-006) (pairs: T035)
- [x] T037 [RED] Write failing test (parametrized): a symlink at the root, the order directory or the checkout raises a bare `RunnerError` with 0 `stop`, `rm` and git commands, and nothing outside the order's directory is removed — `tests/integration/test_observation_release.py::test_release_refuses_symlinks` (FR-006, FR-007)
- [x] T038 [GREEN] Check each path component with `lstat` before any command in `release` — `src/software_factory/runners/claude_local_control.py` (FR-007) (pairs: T037)

- [x] T039 [VERIFY: check] PR 2 suite is green with 0 skipped (FR-017, SC-004, SC-007)
      check: `uv run pytest -q`
      evidence: check exit=0 tree=3dc07c936bb6c229636fde0608db53835987259b log-sha256=7971128554d306b415bfcef598b3f0d4f4673be48bea9cfcb2297d133294ff9e at=2026-12-08T06:32:51Z

---

## PR 3: Observe, outputs and timeouts (`005-claude-local-observation-3-observe`)

**Goal**: `observe_order` applies the FR-009 table and retries owed teardowns; `get_outputs` hands over a finished run. `cancel_order` is still record-only.

### Codes, events and refusals

- [x] T040 [RED] Write failing test: the reason-code set gains exactly `RUN_TIMED_OUT`, `RUN_FAILED`, `STOP_UNCONFIRMED`, `TEARDOWN_INCOMPLETE`, `OUTPUTS_UNAVAILABLE` — `tests/unit/test_errors.py::test_reason_codes_exact_and_error_is_structured` (FR-009, FR-011, FR-012)
- [x] T041 [GREEN] Add the five reason codes — `src/software_factory/errors.py` (FR-009) (pairs: T040)
- [x] T042 [SKIP-TDD: pure move, no behaviour change] Move the `_event` builder from `core.py` to a new `events.py` and import it back — `src/software_factory/events.py`, `src/software_factory/core.py`
- [x] T043 [RED] Write failing test: `observe_order` refuses actors `model`, `operator` and a non-string with `INVALID_ACTOR`, an unknown id with `ORDER_NOT_FOUND`, and `draft`, `sealed` and `launching` orders with `INVALID_TRANSITION`, with 0 runner calls and 0 new events — `tests/integration/test_observe.py::test_observe_refusals` (FR-009)
- [x] T044 [GREEN] Add `observe_order` (actor `core`) with its checks in order actor, existence, status, in a new `RunControl` mixin — `src/software_factory/run_control.py`, `src/software_factory/core.py`, `src/software_factory/lifecycle.py`; also add the `observe_order` row to the expected table in `tests/unit/test_actors.py` (FR-009) (pairs: T043)
- [x] T045 [RED] Write failing test: the book audit accepts `run_finished`, `released`, `stop_unconfirmed` and `teardown_incomplete` as events that leave the status unchanged, and rejects one that changes it — `tests/unit/test_book_audit.py::test_run_events_do_not_move_status` (FR-015)
- [x] T046 [GREEN] Teach the audit the four event-only types — `tests/support/audit.py` (FR-015) (pairs: T045)

### The FR-009 table

- [x] T047 [RED] Write failing test (parametrized `running`, `unknown`): before the limit `observe_order` returns `{"status": "running", "run": <state>, "last_activity": <ISO 8601 UTC string or None>}`, adds no event and calls only `poll` — `tests/integration/test_observe.py::test_before_limit_nothing_changes` (FR-009; SC-001)
- [x] T048 [GREEN] Poll outside any lock or transaction and return the observation — `src/software_factory/run_control.py` (FR-009) (pairs: T047)
- [x] T049 [RED] Write failing test (parametrized before and after the limit): a poll that raises, returns a non-`Poll` or an unlisted state gives `run == "unreadable"` with no change and no stop; a naive or non-`datetime` `last_activity` is returned as `None` — `tests/integration/test_observe.py::test_unreadable_poll_changes_nothing`; a canary in the raised exception reaches no store file, export or return value (FR-009; SC-001)
- [x] T050 [GREEN] Treat runner values as untrusted and swallow poll failures — `src/software_factory/run_control.py` (FR-009) (pairs: T049)
- [x] T051 [RED] Write failing test (parametrized before and after the limit): a `finished` poll calls `collect` once, adds one `run_finished`, status stays `running`; the next observation, even past the limit, calls no runner method, adds no event and returns `run == "finished"` — `tests/integration/test_observe.py::test_finished_is_recorded_once` (FR-009, FR-011, FR-015; SC-001)
- [x] T052 [GREEN] On `finished`, collect then write `run_finished` with `store.commit` (version check, status unchanged) — `src/software_factory/run_control.py` (FR-011) (pairs: T051)
- [x] T053 [RED] Write failing test: a `collect` that raises records nothing and leaves the order `running`, and the next observation retries it; a sealed request that fails its hash raises `HASH_MISMATCH` and an unregistered runner `UNKNOWN_RUNNER`, with `collect` not called — `tests/integration/test_observe.py::test_finished_with_failing_collect_or_bad_request`; when `collect` raises, `observe_order` returns `status: running, run: finished` and no canary from it is stored or returned (FR-011; Edge Cases)
- [x] T054 [GREEN] Check the hash and runner before `collect` and record nothing when it fails — `src/software_factory/run_control.py` (FR-011) (pairs: T053)
- [x] T055 [RED] Write failing test (parametrized before and after the limit): a `failed` poll moves the order to `failed` with `RUN_FAILED`, calls neither `cancel` nor `release`, and a later observation returns `run == None` with no runner call — `tests/integration/test_observe.py::test_failed_run_keeps_checkout` (FR-009; SC-001)
- [x] T056 [GREEN] Commit `running -> failed` with `RUN_FAILED` — `src/software_factory/run_control.py` (FR-009) (pairs: T055)
- [x] T057 [RED] Write failing test (parametrized `running`, `unknown`; limit 60 with an injected clock): at 59 s nothing changes; at 60 s the order is `failed` with `RUN_TIMED_OUT`, the status is already committed when `cancel` is called, `cancel` then `release` run once and one `released` is recorded; an order sealed with no limit key uses 21600 — `tests/integration/test_observe.py::test_timeout_records_then_stops` (FR-009, FR-010; SC-001)
- [x] T058 [GREEN] Measure from `approval.at` with `>=`, commit the failure, then run the teardown helper (`cancel`, `release`, then one plain `store.commit` of `released`) outside the retry — `src/software_factory/run_control.py` (FR-010) (pairs: T057)

### Owed teardown and once-only

- [x] T059 [RED] Write failing test (parametrized `cancel` raising, `release` raising): the timed-out order stays `failed`, observe does not raise, one `stop_unconfirmed` (resp. `teardown_incomplete`) is recorded however many times it is observed, `release` is not called after a failed `cancel`, and a later successful observation records one `released` — `tests/integration/test_observe.py::test_failed_teardown_is_recorded_once_and_retried`; a canary in each raised exception reaches no store file, export or return value (FR-013, FR-015)
- [x] T060 [GREEN] Record each failure at most once and never after `released`, and retry the teardown on a later observation of a timed-out order only — `src/software_factory/run_control.py` (FR-013, FR-015) (pairs: T059)
- [x] T061 [RED] Write failing test (parametrized): observing a `cancelled` order with a handle, a `failed` order holding a `late_handle`, and a `closed` order whose history holds `cancelled` runs the teardown and returns `run == None`; a `failed` `RUN_FAILED` order, a cancelled order with no handle and a released order call no runner and add no event — `tests/integration/test_observe.py::test_owed_teardown_comes_from_history`; seed the `cancelled` state with `tests/support/seed.py::seed_commit`, not `core.cancel_order`, which PR 4 changes (FR-013; Edge Cases)
- [x] T062 [GREEN] Derive "owes teardown" from the events (data-model "Derived state") — `src/software_factory/run_control.py` (FR-013) (pairs: T061)
- [x] T063 [RED] Write failing test: an owed teardown (and a timeout) whose sealed request fails its hash still calls `cancel`, skips `release`, records `teardown_incomplete` and returns normally — `tests/integration/test_observe.py::test_hash_mismatch_still_stops`; seed the `cancelled` state with `tests/support/seed.py::seed_commit`, not `core.cancel_order`, which PR 4 changes (FR-013; Edge Cases)
- [x] T064 [GREEN] Cancel before the hash check in the observe teardown path and skip only `release` — `src/software_factory/run_control.py` (FR-013) (pairs: T063)
- [x] T065 [RED] Write failing test: when the order is cancelled between the poll and the write, a `finished`, `failed` or timed-out poll makes no transition and no `run_finished`, and only the owed teardown happens; when another observation recorded `run_finished` first, no second event and no `failed` — `tests/integration/test_observe.py::test_decision_is_rechecked_at_commit`; seed the `cancelled` state with `tests/support/seed.py::seed_commit`, not `core.cancel_order`, which PR 4 changes (FR-010, FR-015; Edge Cases)
- [x] T066 [GREEN] Re-read status and events inside each `_retrying` write and give way to whatever committed first — `src/software_factory/run_control.py` (FR-015) (pairs: T065)

### Outputs

- [x] T067 [RED] Write failing test: `get_outputs` for `core` and `operator` on a run recorded finished returns `{"branch": ..., "checkout": ...}` from `collect`, `checkout` `None` when absent (also after a `released` event), and writes nothing to the store — `tests/integration/test_observe.py::test_outputs_of_a_finished_run` (FR-011)
- [x] T068 [GREEN] Add `get_outputs` and its actor row — `src/software_factory/run_control.py`, `src/software_factory/lifecycle.py` (FR-011) (pairs: T067)
- [x] T069 [RED] Write failing test (parametrized): `get_outputs` refuses `model` with `INVALID_ACTOR`, an unknown id with `ORDER_NOT_FOUND`, a `draft`, a not-yet-finished `running` and a `failed` order with `INVALID_TRANSITION`, a tampered request with `HASH_MISMATCH`, and a raising `collect` with `OUTPUTS_UNAVAILABLE` and no chain — `tests/integration/test_observe.py::test_outputs_refusals`; a canary raised by `collect` reaches no error message or chain (FR-011)
- [x] T070 [GREEN] Add the refusals of `get_outputs` — `src/software_factory/run_control.py`; also add the `get_outputs` row to the expected table in `tests/unit/test_actors.py` (FR-011) (pairs: T069)
- [x] T071 [VERIFY: check] PR 3 suite is green with 0 skipped (FR-017, SC-001, SC-003)
      check: `uv run pytest -q`
      evidence: check exit=0 tree=91657e284b371dcf7bff03d999c2b6f960eaf674 log-sha256=f52450be0086e413c2f8087920ec9270f9961f2f228897cea7b637675b5106b7 at=2026-12-08T19:03:39Z

---

## PR 4: Cancel and teardown (`005-claude-local-observation-4-cancel-teardown`)

**Goal**: cancel really stops the work, and `teardown_order` releases a finished or terminal order.

### Cancel

- [x] T072 [RED] Write failing test: cancelling a `running` order commits `cancelled` before the runner is called, then calls `cancel` and `release` once each and records one `released`, also when the run is already recorded finished (its checkout is discarded); cancelling a `sealed` order calls no runner — `tests/integration/test_cancel_teardown.py::test_cancel_running_stops_and_releases` (FR-012; Edge Cases)
- [x] T073 [GREEN] Have `cancel_order` run the teardown helper after the transition for a `running` order — `src/software_factory/core.py`, `src/software_factory/run_control.py`; also update `tests/unit/test_order_book.py::test_cancel_sealed_and_running` (its runner needs `cancel` and `release`) and the expected events in `tests/journeys/test_book.py` (FR-012) (pairs: T072)
- [x] T074 [RED] Write failing test (parametrized): a raising `cancel` records `stop_unconfirmed` and raises `STOP_UNCONFIRMED`; a raising `release`, or a tampered request, records `teardown_incomplete` and raises `TEARDOWN_INCOMPLETE`; the order stays `cancelled`, the error has no chain, and the next observation finishes the teardown — `tests/integration/test_cancel_teardown.py::test_cancel_reports_a_teardown_that_did_not_finish` (FR-012, FR-015)
- [x] T075 [GREEN] Raise the matching code from `cancel_order`, built outside any `except` — `src/software_factory/run_control.py` (FR-012) (pairs: T074)

### Teardown

- [x] T076 [RED] Write failing test: `teardown_order` on a run recorded finished calls `release` only, records one `released` and returns the status; a second call makes no runner call and no event; a failing `release` records `teardown_incomplete` and raises `TEARDOWN_INCOMPLETE`; `model` gets `INVALID_ACTOR`, an unknown id `ORDER_NOT_FOUND`, and a `draft`, `sealed` or unfinished `running` order `INVALID_TRANSITION` with 0 runner calls — `tests/integration/test_cancel_teardown.py::test_teardown_of_a_finished_run` and `::test_teardown_refusals` (FR-014, FR-015)
- [x] T077 [GREEN] Add `teardown_order` and its actor row for the finished case, with its refusals — `src/software_factory/run_control.py`, `src/software_factory/lifecycle.py`; also add the `teardown_order` row to the expected table in `tests/unit/test_actors.py` (FR-014) (pairs: T076)
- [x] T078 [RED] Write failing test (parametrized `failed`, `cancelled`, late handle): `cancel` then `release`; a failing `cancel` records `stop_unconfirmed` and raises `STOP_UNCONFIRMED` without calling `release`, a failing `release` records `teardown_incomplete` and raises `TEARDOWN_INCOMPLETE`, a tampered request raises `HASH_MISMATCH`, and a `failed` order with no handle is `INVALID_TRANSITION` — `tests/integration/test_cancel_teardown.py::test_teardown_of_a_terminal_order` (FR-014; Edge Cases)
- [x] T079 [GREEN] Handle `failed` and `cancelled` orders with a handle — `src/software_factory/run_control.py` (FR-014) (pairs: T078)

### Concurrency

- [ ] T080 [RED] Write failing test: 20 repeated and concurrent observes and cancels of one order produce exactly 1 status transition and 1 `released` event, and 0 `cancel` or `release` calls for a second running order; a version conflict injected at the `released` write neither repeats the transition or the runner calls nor turns a successful cancel into `INVALID_TRANSITION`, and writes nothing if `released` already exists — `tests/integration/test_run_concurrency.py::test_twenty_concurrent_calls_record_once` and `::test_conflict_while_recording_release` (FR-015; SC-002)
- [ ] T081 [GREEN] Record the teardown outcome in its own `_retrying` step that re-reads the events and writes nothing if `released` exists — `src/software_factory/run_control.py` (FR-015) (pairs: T080)
- [x] T082 [VERIFY: check] PR 4 suite is green with 0 skipped (FR-017, SC-002)
      check: `uv run pytest -q`
      evidence: check exit=0 tree=a954243b49b0a6054c11682b4d6219f72a3b7bbc log-sha256=c37eb52b4ff2ba402e597aef47b927f2a8078fda943fcc11bbfdbfd37d7362b1 at=2026-12-08T21:55:14Z

---

## PR 5: Acceptance and success criteria (`005-claude-local-observation-5-acceptance`)

**Goal**: US6. One confirmation-gated, opt-in paid run shows an order polled to finished, one cancelled and one timed out. Merge waits for T094, which needs Angel.

- [x] T083 [RED] Write failing test: the wrapper runs the pytest target and appends to the runs file named by `SF_ACCEPTANCE_TARGET` (the observe target appends to `specs/005-claude-local-observation/acceptance-runs.md`), defaults to the 004 test file and runs file, and keeps the opt-in and typed `yes` rules for both — `tests/unit/test_acceptance_wrapper.py::test_target_selects_test_and_runs_file`; in the same step update the assertion that pytest runs on `acceptance/` (FR-018)
- [x] T084 [GREEN] Add target selection to the wrapper — `scripts/acceptance_claude_local.py` (FR-018) (pairs: T083)
- [x] T085 [RED] Write failing test: the acceptance teardown helper succeeds when an order's checkout and session were already removed, and still raises when a session remains — `tests/unit/test_acceptance_teardown.py::test_teardown_tolerates_a_released_order` (FR-018)
- [x] T086 [GREEN] Tolerate a missing checkout and session in the helper — `acceptance/teardown.py` (FR-018) (pairs: T085)
- [x] T087 [RED] Write failing test: `acceptance/test_claude_local_observe_real.py` defines `test_real_observe_cancel_timeout` and is not in the default collection — `tests/contract/test_acceptance_excluded.py::test_observe_acceptance_exists_and_is_excluded` (FR-018)
- [x] T088 [GREEN] Implement the real-CLI test with `claude-haiku-5-5`: order 1 is told to write one file and not commit, observed to `finished`, its branch holds at least 1 commit past the base, then torn down with the same tip; order 2 (brief asks `sleep 600`) is cancelled straight after dispatch; order 3 (same brief, 5 s limit) is observed once the limit passes and ends `failed` `RUN_TIMED_OUT`; token usage is read before each stopping call; assert 0 sessions and 0 checkouts, then run the teardown helper; fail when the CLI is missing or logged out (apply the S7 rule of research R9) — `acceptance/test_claude_local_observe_real.py` (FR-018) (pairs: T087)
- [x] T089 [SKIP-TDD: Taskfile wiring and an empty result file; the logic is tested by T083-T084] Add `task acceptance:claude-local-observe` and create the runs file with its header — `Taskfile.yml`, `specs/005-claude-local-observation/acceptance-runs.md`
- [x] T090 [SKIP-TDD: Taskfile and ignore-list wiring for a timing measurement, no product behaviour] Add `observation:time` (as `runner:time`: a baseline that ignores `test_time_limit.py`, `test_observation_*.py`, `test_observe.py`, `test_cancel_teardown.py` and `test_run_concurrency.py` and deselects `test_claude_local_text.py::test_observation_failures_never_carry_runner_text`, `test_claude_local_text.py::test_observation_commands_use_the_allowlist` and `test_claude_stub.py::test_stop_states_and_per_command_failures`; three full runs; fail on a skip, a failure or 30 s or more added) writing `specs/005-claude-local-observation/timings.md`, apply the same ignore and deselect list to every run of `runner:time`, and list the new `timings.md` in `.gitignore` as 003's and 004's are — `Taskfile.yml`, `.gitignore`
- [ ] T091 [VERIFY: check] Three timed runs pass with 0 skipped and 005 adds under 30 s (SC-006)
      check: `task observation:time`
- [x] T092 [RED] Write failing test: `005/SC-001` to `005/SC-007` are mapped to the artifacts `plan.md` names (`test_observe.py`; `test_run_concurrency.py`; `test_claude_local_text.py` and `test_observe.py`; `test_observation_release.py`; `acceptance-runs.md`; `timings.md`; `test_observation_commit.py`) and every listed node id is collected — `tests/contract/test_sc_coverage.py::test_every_005_success_criterion_has_named_tests` (SC-001, SC-002, SC-003, SC-004, SC-005, SC-006, SC-007)
- [x] T093 [GREEN] Add the `005/SC-nnn` mapping — `tests/contract/test_sc_coverage.py` (SC-001) (pairs: T092)
- [ ] T094 [VERIFY: attest] One real paid acceptance run passes all three orders (SC-005, FR-018)
      attest: Angel runs `SF_ACCEPTANCE=1 task acceptance:claude-local-observe`, types `yes`, and the checked-in `acceptance-runs.md` gains one `pass` line with token usage, with 0 sessions and 0 checkouts left.
- [ ] T095 [VERIFY: attest] The quickstart works as written (US6; SC-004)
      attest: Angel follows `specs/005-claude-local-observation/quickstart.md`, including the teardown retry command, and notes any step that fails; the file is corrected in the same PR.
- [ ] T096 [VERIFY: check] The 004 timing gate still passes (SC-006)
      check: `task runner:time`
- [x] T097 [VERIFY: check] PR 5 suite is green with 0 skipped (FR-017, SC-006)
      check: `uv run pytest -q`
      evidence: check exit=0 tree=6f8245cfdc2aff485efc264b28179c20c926c119 log-sha256=4dbe23411f99b5a610ab4f46026ccb8b1968449c8556f2943d41b445c6a66803 at=2026-12-09T04:52:12Z

---

## Dependencies

- PR 1 < PR 2 < PR 3 < PR 4 < PR 5 (each depends on the one below).
- T001 and T002 come before any task of PR 2.
- Inside each `###` slice, a `[RED]` precedes its `[GREEN]`; slices of a PR run top to bottom.
- Parallel opportunity: none that matters; each slice writes one source file and the unit cadence runs them in order.

## Implementation Strategy

MVP is PR 1 to PR 3: a finished run is noticed and its work committed and handed over, and an overdue run is stopped. PR 4 makes cancel real and adds teardown by hand. PR 5 adds the paid real-CLI proof.
