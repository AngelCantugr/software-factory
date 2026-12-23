# Feature Specification: Verification and Result Storage

**Feature Branch**: `006-verification-results`

**Created**: 2026-12-10

**Status**: Draft

**Input**: User description: "Verification station: evaluate a finished run's sealed deliverable
predicate against its collected outputs, store the per-check results, and move the order from
`running` to `delivered` or `partial`. This is what is left of the factory-database exploration's
'Runs / handles / poll state' and 'Verification results' domains after 002, 004 and 005." Source:
`docs/explorations/2026-12-01-initial-exploration/` (04 "The deliverable predicate", 07 "Success
measures", 08 spike S3), `specs/001-order-core/` (sealed predicate, FR-011 table),
`specs/002-factory-database/` (store), `specs/005-claude-local-observation/` (`run_finished`,
outputs), constitution principle III.

## Clarifications

### Session 2026-12-10

- Q: What is left of the exploration's "Runs / handles / poll state" domain? → A: Nothing to store. 002 holds the handle and launch time (`responses`) and the launch attempt (`attempts`); 005 chose a stateless poll and derives "run finished", "released" and "owes teardown" from events, so there is no cursor or poll row to keep. The domain is closed by this finding. The remaining gap is Verification, which was the "later feature" every earlier spec points to.
- Q: Is this a storage feature or a verification feature? → A (proposed, accepted by Angel's go-ahead on 2026-12-10): both, in one slice. Result rows without something that evaluates the predicate would have no writer, and an evaluator without stored results would leave the "truthful status" measure unanswerable.
- Q: What does a `pr: required` predicate do before any delivery feature exists? → A (proposed, accepted by Angel 2026-12-10): the `pr` check is recorded `not_evaluated` and, for `required`, the order ends `partial` naming it. No order is ever `delivered` on a check the factory could not make. An `optional` PR is recorded `skipped` and does not count against delivery. Angel may reverse this at the plan stage; it changes one row of FR-004.
- Q: Where do verify commands run, and what do they inherit? → A (proposed, accepted by Angel 2026-12-10): in a throwaway checkout of the judged commit, with an environment limited to `PATH`, `HOME` and `USER`, a time bound per command and no shell. The sealed `verify[].cmd` was approved with the request, so it is the only thing that runs.

## User Scenarios & Testing *(mandatory)*

The primary user is Angel. After specs 004 and 005 a real session can run, finish and be collected,
but every finished order stays `running` and nothing says whether the work is what he ordered
(005, "A finished order stays `running` until Verification ships"). A second user is the order core,
which must decide `delivered` itself and never from a runner's word (constitution III). A third is
the later gateway, delivery and metrics features, which read the stored results.

Nothing here runs on its own: the core gains a **verify** operation for one order. Tests and the
acceptance task call it now; the gateway calls it after observation reports `finished` later.

### User Story 1 - A finished run is judged against its sealed predicate (Priority: P1)

Angel's order ran, 005 recorded `run_finished`, and the work sits on `factory/<order-id>`. He (or
the core) verifies the order once. Every part of the sealed predicate is checked, each gets a stored
result, and the order becomes `delivered` if all counted checks passed, `partial` otherwise.

**Why this priority**: Without it nothing reaches `delivered`, the factory's core promise ("done is
decided by the core") is unbuilt, and the exploration's truthful-status measure has no data.

**Independent Test**: With the stand-in runner and a temporary git repository, verify three finished
orders: one meeting its predicate, one with a failing verify command, one with too few commits.
Check each order's status, its stored checks and its events.

**Acceptance Scenarios**:

1. **Given** a `running` order with `run_finished` whose branch holds 2 commits past `base_sha`
   (minimum 1), a verify command exiting 0 (expected `"0"`), every listed task id checked in
   `tasks.md` at the branch head, an existing report file and `pr: optional` (predicate: 1 verify
   entry, task ids `T1` and `T2`), **When** it is verified, **Then** it is `delivered`, one
   verification and 8 check rows are stored (`branch`, `commits`, `verify` 0, `task` T1, `task` T2,
   `report`, `pr` as `skipped` with reason `pr_optional`, and `scope` as `pass`), and one `delivered` event exists. (amended: contracts A-002)
2. **Given** the same order whose verify command exits 1, **When** verified, **Then** it is
   `partial`, the verify check is `fail` with exit code 1, every other check is still evaluated and
   stored, and both the verify return value and the FR-012 read list the `verify` check as `fail`
   `wrong_exit_code` with exit code 1.
3. **Given** a branch with 0 commits past base and minimum 1, **When** verified, **Then** the
   commits check is `fail` (found 0, needed 1), no verify command is run, and the order is
   `partial`.
4. **Given** two orders with identical predicates except `branch`, one whose branch holds a
   failing-test-only commit and one a failing-test-plus-fix commit (spike S3), **When** each is
   verified, **Then** the first is `partial` and the second `delivered`.

---

### User Story 2 - The results survive and can be queried (Priority: P1)

Each verification and its checks are stored with the status change in one atomic commit, are never
edited afterwards, and can be asked about across orders.

**Why this priority**: The success measures (delivery rate, "0 orders `delivered` whose predicate
fails") are queries over these rows. A status without its evidence cannot be audited.

**Independent Test**: Verify orders as in Story 1, reopen the store, and ask the new questions of
FR-013; then attempt to update and delete a result row.

**Acceptance Scenarios**:

1. **Given** a verified order, **When** the store is closed and reopened (including after a process
   kill between the checks finishing and the call returning), **Then** either the order is
   `running` with no verification stored, or it is `delivered`/`partial` with its full verification
   and every check, never one without the other.
2. **Given** a stored verification, **When** anything tries to update or delete it or one of its
   checks, **Then** it is refused with `STORE_IMMUTABLE`.
3. **Given** three verified orders (two `delivered`, one `partial`), **When** asked for orders per
   outcome and for failed checks by kind, **Then** the counts are exact and need no file reads.
4. **Given** a store at schema version 1 holding orders in every status, **When** it is opened by
   this version, **Then** it moves to version 2 with every existing row unchanged, and a store at
   version 2 opened by the previous version is refused with `STORE_SCHEMA_UNSUPPORTED`.

---

### User Story 3 - Verification is safe to repeat, race and retry (Priority: P2)

A second call, two concurrent calls, a missing checkout or a failing check command never produce a
second result, a wrong status or a stuck order.

**Why this priority**: The gateway will call verify on an interval; the operation must be
idempotent and must refuse to guess when it cannot look.

**Independent Test**: Verify the same order twice, from two threads, and with the checkout removed
or the runner's `collect` failing.

**Acceptance Scenarios**:

1. **Given** a `delivered` or `partial` order with a verification, **When** verify is called again,
   **Then** it returns the stored result, runs no command, calls no runner and adds no event.
2. **Given** two concurrent verify calls for one order, **When** both finish, **Then** exactly one
   verification, one set of checks and one status event exist; the loser gets either the stored
   result (if it read after the commit) or `VERIFY_IN_PROGRESS`, and runs no command.
3. **Given** outputs that cannot be collected or a checkout that is absent, **When** verify is
   called, **Then** it fails with `OUTPUTS_UNAVAILABLE`, nothing is stored, the order stays
   `running`, and a later call retries. A teardown of this order before it is verified is refused
   (FR-014), so an unverified finished order cannot lose its checkout and stay `running` forever.
4. **Given** a sealed request whose stored body no longer matches `request_hash`, **When** verify is
   called, **Then** it fails with `HASH_MISMATCH`, nothing is stored (the claim is removed), no
   `collect` call is made and no command runs.
5. **Given** a verification already running for the order, **When** a second caller verifies it,
   **Then** the second fails with `VERIFY_IN_PROGRESS`, makes 0 `collect` calls, runs no command, and
   the first completes normally. A claim whose holder is gone is taken over (FR-009).

---

### User Story 4 - Verification can be shown working on a real run (Priority: P3)

On demand, Angel runs one paid, confirmation-gated acceptance task, like 004's and 005's, that
verifies one real order from dispatch to `delivered` and one deliberately short of its predicate to
`partial`.

**Why this priority**: The default suite uses fakes; only a real checkout proves the git and command
parts. It is on demand because it spends money.

**Independent Test**: Run the acceptance task; it appends its result to
`specs/006-verification-results/acceptance-runs.md`.

**Acceptance Scenarios**:

1. **Given** the opt-in and the typed confirmation, **When** the task runs, **Then** one order ends
   `delivered`, one ends `partial`, and each stored result matches what the checkout holds.

---

### Edge Cases

- A verify command that hangs: it is stopped at the per-command limit (FR-006), its check is `fail`
  with `timed_out`, and the other checks still run.
- A command that cannot start (missing executable): the check is `fail` with `not_started`; this is
  not `OUTPUTS_UNAVAILABLE`.
- A predicate with an empty `verify` list or an empty `tasks` list: those checks do not exist, so
  nothing is stored for them and they cannot fail; the order is judged on the rest. `branch`, `commits`, `report` and `pr` always
  exist, so an order is never delivered on nothing.
- `expect` is compared to the command's exit code as the string form of the integer (`"0"` in 001's
  fixtures). An `expect` that is not an integer string was already refused at seal as `INVALID_FIELD`
  where 001 checked it; if one reaches verification, that check is `fail` with `invalid_predicate`.
- A task id the file does not mention is `fail` (`task_absent`); a mentioned but unchecked id is
  `fail` (`task_unchecked`). `tasks.md` absent at the head commit fails every task check
  (`task_file_absent`).
- The report path is relative to the checkout root; a path that escapes it, an absolute path or a
  symlink at it is `fail` (`unsafe_path`), and the file is never followed or read for content.
- The run kept working after `run_finished` (a hand-started second session): collect commits
  whatever is in the checkout at the time of verification; the stored `head_sha` says which commit
  was judged.
- A repository with no `base_sha` ancestor relation to the branch (history rewritten): the commits
  check is `fail` (`base_not_ancestor`), never a negative or inflated count.
- Verification runs in a kept checkout and does not remove it; teardown stays a separate call
  (FR-014).
- `min_commits_past_base` is 0: allowed; the `commits` check passes with any count, and the
  `verify` commands then run. The sealed value is the author's choice (spike S3 uses 1).
- `tasks.md` (or a task file named by an id) that is a symlink or a directory at the head commit is
  `fail` `unsafe_path`, never followed.
- A checkout gone for good (removed by hand) makes every verify fail `OUTPUTS_UNAVAILABLE`; the way
  out is cancel (005 FR-012). Verify never moves the order on its own.
- A hang, flaky command or a machine asleep past the total bound makes a good order `partial`
  permanently, since re-verification is out of scope. The recovery in this iteration is to deliver
  by hand from the kept branch, or to place a new order.
- Single operator, single machine, macOS or Linux, local repository, as in 004 and 005.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: The core MUST provide a verify operation (actor `core` or `operator`; `model` gets
  `INVALID_ACTOR`) for one order. Refusals, in this order: `INVALID_ACTOR`, `ORDER_NOT_FOUND`,
  then `INVALID_TRANSITION` for an order that is not `running` with `run_finished` recorded and no
  verification stored, then `VERIFY_IN_PROGRESS` (FR-009; the claim is taken here, before any
  runner call), then `HASH_MISMATCH` when the stored request no longer matches its hash (`collect`
  is not called and no commit is made), then `OUTPUTS_UNAVAILABLE` when the outputs cannot be had.
  Taking the claim is atomic with re-checking that the order is still `running` with no stored
  verification. A claim taken is removed again by any refusal after it, and on the FR-008 path where
  the order moved, so a refusal stores nothing. An
  order that already has a verification returns it unchanged (Story 3, scenario 1) and is checked
  for actor and existence only.
- **FR-002**: Verify MUST evaluate the predicate sealed in the request (never a value from the
  runner or the caller) against the outputs from `collect` (005 FR-011), at the commit the branch
  points to immediately after `collect` returns, and MUST record that commit as `head_sha` (NULL when the branch does not resolve). It MUST NOT merge,
  push, tag, or change the branch.
- **FR-003**: Every check MUST end as exactly one of `pass`, `fail`, `skipped` or `not_evaluated`,
  with a fixed reason code for each outcome except `pass`, whose reason is null (no free text, no runner or command output). A
  failing check MUST NOT stop later checks, except where FR-004 says a check is skipped for a
  stated cause. An error inside one check is that check's `fail`, never an exception out of verify.
- **FR-004**: The checks, one row each, in this order:

  | Check (`kind`) | One row per | `pass` when | Otherwise |
  |---|---|---|---|
  | `branch` | predicate | the collected branch equals the predicate's `branch` and it resolves to a commit | `fail` `branch_mismatch` or `branch_missing`; every later check except `pr` is `not_evaluated` `branch_failed` |
  | `commits` | predicate | the count of commits reachable from the head and not from `base_sha` is at least `min_commits_past_base` | `fail` `too_few_commits` (found and needed counts stored) or `base_not_ancestor` |
  | `verify` | `verify[]` entry, in list order | the command's exit code equals `expect` | `fail` `wrong_exit_code` (the code stored), `timed_out`, `not_started`, `invalid_predicate`; `not_evaluated` `commits_failed` when `commits` failed |
  | `task` | id in `tasks` | the id appears checked (`[x]` or `[X]`) in `tasks.md` at the head commit | `fail` `task_absent`, `task_unchecked`, `task_file_absent` |
  | `report` | predicate | `report_path` names a regular, non-empty file at the head commit | `fail` `report_missing`, `report_empty`, `unsafe_path` |
  | `pr` | predicate | never `pass` in this feature | `optional`: `skipped` `pr_optional`; `required`: `not_evaluated` `no_git_host` |
  | `scope` | offending path, stored after `pr` (and after 007's `settings`), at most 100; one row when none offends or it cannot judge | every path that differs between `base_sha` and the head is neither protected nor a removed test file (008 FR-003 to FR-007), or `allow_paths` covers it (008 FR-008) | `fail` `protected_path_changed` or `test_removed` (the total offending stored as `found`), `invalid_predicate` or `check_error`; `not_evaluated` `branch_failed`, or `commits_failed` when `base_sha` is not an ancestor of the head | (amended: contracts A-001)

  Any predicate part that is missing or malformed (a missing `branch`; `min_commits_past_base`
  missing, negative or not an integer; `pr` outside `required` and `optional`; an empty or
  missing `report_path`; an empty `cmd` or an `expect` that is not an integer string; an empty or
  duplicate task id; a non-list `verify` or `tasks`) makes its own check `fail` `invalid_predicate`
  and never an exception; the order ends `partial`. A non-list `verify` or `tasks` stores exactly
  one row of that kind with `ref` null; a duplicate task id stores one row per occurrence, each
  `fail` `invalid_predicate`; a command string that cannot be split into arguments (an unbalanced
  quote) is the same. When `branch` failed, or, for a `verify` row, when `commits` failed, that row
  is instead `not_evaluated` with that check's reason; `task` and `report` rows are still evaluated
  after a `commits` failure, so valid evidence is kept. An unexpected error inside a check (a git read failing for a reason
  other than a missing file) is that check's `fail` `check_error`, valid for every kind. Each such
  case is a test.

  Task ids are `T012` (the file `tasks.md` at the checkout root) or `<relative path>:T012` (that file
  at the head commit; an absolute path or one with `..` is `unsafe_path`). A task is checked when a
  line of that file matches `^\s*- \[[xX]\] ` followed by the id as a whole token (the id not
  adjoined by a letter, digit, `-` or `_`); an id on several lines is checked only if every line
  is checked.

  The order is `delivered` when no check is `fail` or `not_evaluated`, else `partial`. `skipped`
  does not count against delivery; `not_evaluated` does.
- **FR-005**: The `verify` checks MUST run only after the `branch` and `commits` checks pass: a run
  with no work is not given the chance to pass a command that proves nothing (spike S3). Commands
  MUST run in a throwaway, factory-owned detached checkout of exactly `head_sha`, created for this
  verification and removed afterwards, never in the order's kept checkout and never beside another
  verification of the same order. Each command runs with the working directory at that checkout's
  root, the sealed `cmd` as the only command, no shell, and an environment limited to `PATH`,
  `HOME` and `USER` (verification's own allowlist, not a runner's; `PATH` entries must be absolute).
  A failure to create the throwaway checkout is a factory-side fault, not a verdict: verify fails with
  `OUTPUTS_UNAVAILABLE`, stores nothing, and a later call retries. A retry therefore adds no commit
  to the order's branch (a test asserts it).
- **FR-005a** (boundary): The core orchestrates and decides; git reads and command execution sit
  behind a port at the external boundary (constitution IV), faked in the default suite for the
  decision logic and exercised on real temporary repositories in the adapter tests.
- **FR-006**: Each verify command MUST be bounded to 600 seconds, and verification as a whole to
  3600 seconds, counted from taking the claim to the commit (collect, checkout creation, commands).
  On a command timeout the command, with every process it started, is stopped and its check is
  `fail` `timed_out`. When the whole bound is reached, the running command is stopped the same way
  and commands left are `fail` `timed_out` without being started; the commit then follows at once,
  so a live verification is never older than the 4000-second claim limit of FR-009 (a test injects
  a clock past the bound with a command running).
- **FR-007**: No command output, environment value or path outside the checkout MUST be stored,
  returned, logged or raised. Only an exit code, a duration in milliseconds, and the fixed reason
  codes are kept (constitution V). The result handed to a caller is built from fixed fields and ids.
- **FR-008**: The verification and all its check rows, the order's status change and one event
  (`delivered` or `partial`, actor `core` or `operator` as called, `reason` null, identified by the
  order id, since there is one verification per order) MUST be written in one atomic commit with the order's version check. An order that
  moved since verify read it (cancelled) writes nothing; that call returns the order's
  current status and no result, and no second verification can later be stored for an order that is
  no longer `running`.
- **FR-009**: Verify MUST hold no store lock or transaction across a command or a runner call, and
  MUST give way to whatever committed first, as 005 does. At most one verification per order is in
  flight: a caller records a claim (holder and time) before running any command; a second caller
  while a claim is live fails with `VERIFY_IN_PROGRESS` and runs nothing. A claim is dead, and may
  be taken over, once its holder process is gone, or once a live holder is older than 4000 seconds
  and its recorded command group has been stopped; the claim records that group, and nothing else is
  ever signalled. Age alone never frees a claim whose holder and commands are still running. Callers end with one
  verification (a unique key on the order id), one set of checks and one status event.
- **FR-010**: The store MUST gain three tables and schema version 2 (002's version header):
  `verifications` (`order_id` unique, `request_hash`, `head_sha` (NULL when the branch did not resolve), `outcome` in `delivered`,
  `partial`, `started_at`, `finished_at`) and `verification_checks` (`order_id`, `seq`, `kind`,
  `ref` (the verify index, task id or null), `outcome`, `reason`, `exit_code` or null,
  `duration_ms` or null, `found` and `needed` integers or null). `verify_claims` (`order_id` unique, a per-call `token`, `holder_pid`, `holder_started_at`,
  `claimed_at`, and `command_pgid` and `command_started_at` while a command runs) holds the
  FR-009 claim: it is the only mutable table, exempt from `STORE_IMMUTABLE`, and its row is removed
  by the verification commit or by any later refusal. A holder is "gone" when no process has that pid
  and start time. A verification and its checks MUST
  never be updated or deleted (`STORE_IMMUTABLE`), and a check MUST NOT exist without its
  verification.
- **FR-011**: Opening a version 1 store MUST migrate it to version 2 in one transaction, changing no
  existing row, and MUST refuse with `STORE_SCHEMA_UNSUPPORTED` a store above version 2. A
  migration that cannot complete MUST leave the store at version 1 and unchanged.
- **FR-012**: A read operation (actors `core`, `operator` and `model`; `INVALID_ACTOR` for any other value, `ORDER_NOT_FOUND` for an
  unknown id) MUST return an order's verification: outcome, `head_sha`,
  and its checks in order, with the fixed fields of FR-004 only; an order with no
  verification returns an empty result, not a refusal. Order status and
  list results stay as they are.
- **FR-013**: The store's question set (002 FR-012) MUST gain, each answered from the tables with no
  file read: orders per verification outcome; failed or not-evaluated checks counted by `kind` and
  `reason`; `delivered` orders that have no verification or a verification with any `fail` or
  `not_evaluated` check (expected to be empty); verifications whose stored `request_hash` differs
  from the order's request hash (expected to be empty).
- **FR-014**: The teardown operation (005 FR-014) MUST also accept a `delivered` or `partial` order
  that still has its handle and no `released` event, so a verified order's checkout can be removed,
  and MUST refuse with `INVALID_TRANSITION` a `running` order with no verification stored, which
  005 FR-014 allowed once the run was recorded finished (amends 005 FR-014). Verify itself never
  releases.
- **FR-015**: `delivered` and `partial` are reachable only through verify. No other operation, and no
  runner value, may produce either status (constitution III). The lifecycle transitions (001 FR-011) are
  unchanged; the two rows gain their first caller, and the store refuses any update to `delivered` or
  `partial` that has no matching verification row.
- **FR-016**: One refusal code is added, `VERIFY_IN_PROGRESS`. Verification otherwise refuses with `INVALID_ACTOR`,
  `ORDER_NOT_FOUND`, `INVALID_TRANSITION`, `HASH_MISMATCH` and `OUTPUTS_UNAVAILABLE`. The check
  reasons of FR-004 are values of the `reason` column, never refusal codes.
- **FR-017**: The default test suite (`uv run pytest -q`) MUST cover FR-001 to FR-016, including FR-005a (the decision tests run on the fake port and
  spawn no subprocess), with the
  stand-in runner, a faked verification port, real temporary git repositories for the adapter, an
  injected clock and injectable command limits (production values stay 600 and 3600 seconds),
  starting no real session. Each
  Story 1 scenario, the S3 replay, a crash between checks and commit, the concurrency case and the
  version 1 migration are tests.
- **FR-018**: An acceptance task following 004's FR-013 and FR-014 (explicit opt-in, interactive
  confirmation naming the model and saying the run is paid, excluded from default collection, fails
  when the CLI is missing or logged out, its own cleanup) MUST run Story 4 and append the result to
  `specs/006-verification-results/acceptance-runs.md`. As in 004 and 005, it dispatches without a
  prompt per order, and the plan justifies that against constitution II.

### Key Entities *(include if feature involves data)*

- **Verification**: one per order, immutable. Order id, the request hash it judged, the head commit,
  the outcome (`delivered` or `partial`), start and finish times.
- **Check result**: one row of a verification. Kind, reference, outcome, fixed reason, and the
  numbers that explain it (exit code, duration, found, needed).
- **Deliverable predicate**: sealed in the request since 001; this feature is its first evaluator.
- **Outputs**: branch and checkout from 005's `collect`; the only input from the run.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: In the default suite, 0 orders reach `delivered` with any check `fail` or
  `not_evaluated`, across the Story 1 scenarios, the S3 replay and a seeded randomized sweep of at least
  200 generated predicate and repository combinations.
- **SC-002**: For every verified order in the suite, the stored checks equal the predicate's parts:
  the count of rows equals 1 (branch) + 1 (commits) + the verify entries (or 1 if `verify` is not a list) + the task ids (or 1 if `tasks` is not a
  list) + 1 (report) + 1 (pr) + 1 (`settings`, only when the collected outputs report it; 007) + the `scope` rows (1, or 1 per offending path up to 100) (amended: contracts A-003), with `skipped` and `not_evaluated` rows present rather than omitted.
- **SC-003**: After a simulated kill at every write point of the verify commit, 100% of reopened
  stores hold either no verification and a `running` order, or a verification, all its checks and a
  `delivered` or `partial` order, with at most one dead claim for a `running` order, which the next
  verify takes over.
- **SC-004**: Two concurrent verify calls, repeated 50 times, never produce more than 1 verification
  or more than 1 status event for the order, and the loser gets the stored result or
  `VERIFY_IN_PROGRESS`, never a second set of commands.
- **SC-005**: A verify command that never exits is stopped, and verify returns, within its limit
  plus 30 seconds (the suite injects a 2-second limit); no command output text appears in any stored row, result, event or
  log across the suite (asserted by writing a unique marker string in command output).
- **SC-006**: A version 1 store with 1,000 orders migrates in under 5 seconds with every existing
  row byte-equal after migration.
- **SC-007**: One acceptance run ends with 1 `delivered` and 1 `partial` order whose stored checks
  match `git` on the checkout, and appends 1 line to the runs file.
- **SC-008**: The suite has 0 skipped or xfail tests, and its run time grows by under 60 seconds on
  the reference machine.
- **SC-009**: Each new store question returns its answer from the tables alone, and the
  "delivered without passing verification" question is empty after every suite scenario.

## Assumptions

- Spec 005's `run_finished` event is the only trigger: verify never polls and never decides that a
  run ended. A run that failed or timed out is already `failed` and is not verified.
- Verification executes code the runner wrote (test files, build scripts) as Angel's user, which a
  `claude@local` session in `acceptEdits` could not itself run. This is an accepted risk for local
  orders (constitution V); the mitigations are the throwaway checkout, the three-variable
  environment and the time bounds, and sandboxed verification waits for the placements feature. The
  plan justifies it against principle V.
- Verify commands are the sealed, seal-time-scanned `verify[].cmd` strings approved with the order
  (constitution I and II); running them is part of the approved order, not a new dispatch. A command
  is split into arguments as a list with no shell, so shell syntax in `cmd` is not interpreted; a
  predicate that needs a shell sets `cmd` to an explicit shell invocation, which the author owns.
- Commands may write files; they do so in the throwaway checkout, which is removed. The stored
  result is for `head_sha`.
- A PR cannot be checked until a git host port exists (a later delivery feature), so a `required` PR
  makes the order `partial` for now, as clarified above. This is conservative, not final.
- Per-command and total limits (600 s and 3600 s) are fixed in this feature; sealing them per order
  is a later change if a real order needs it.
- Command output is not kept. To see why a check failed, Angel reruns the command in the kept
  checkout; storing bounded output is out of scope and would need its own secret-handling rules.
- Out of scope: delivery (push, pull request, merge, landing), `landed` and `closed`, resuming a
  `partial` order as a child order, re-verifying after a hand fix, a judge or review loop, the
  insights inbox, metrics and eval dashboards beyond the four store questions, other runners and
  placements (verification through a sandbox or the git host), a scheduler or daemon, notifications,
  and storing command output.
