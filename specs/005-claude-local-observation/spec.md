# Feature Specification: Claude Local Observation (`claude@local`)

**Feature Branch**: `005-claude-local-observation`

**Created**: 2026-12-07

**Status**: Draft

**Input**: User description: "Observe and control a running `claude@local` session: poll, cancel and
collect, with an enforced timeout. This is the next step after spec 004 (launch and lookup) and what
lets one runner work end to end before any other runner is added." Source:
`docs/explorations/2026-12-01-initial-exploration/` (05 "The Runner port" and "Local worktree", 07
"First version"), `specs/004-claude-local-runner/` (spec, `s4-findings.md`), `docs/lifecycle.md`.

## Clarifications

### Session 2026-12-07

- Q: How is it proven that a finished run's work can be found and survives teardown? → A: The finished acceptance order's work ends up in a commit that must be on `factory/<order-id>` after collect and after release. (Who makes that commit is the third question below.)
- Q: May a failure reported by the CLI make an order `failed` (constitution III)? → A: Yes. It records the harness's own failure, keeps the branch and checkout, and the plan justifies the deviation.
- Q: No allowed permission mode lets a session commit on its own (the CLI's permission docs: `acceptEdits` does not auto-approve `git commit`, `dontAsk` denies it, `plan` edits nothing; checked 2026-12-07, not yet observed). Who commits? → A (proposed at planning; accepted 2026-12-07 when Angel went on to the tasks stage): the factory. `collect` commits what a finished run left in its checkout to `factory/<order-id>`. Sessions get no new permission. This replaces the first answer above: the acceptance order writes a file, and the factory commits it.
- Q: Must the S7 spike run before the plan is written? → A (proposed at planning; accepted 2026-12-07 when Angel went on to the tasks stage): no. The plan states what it assumes and a rule for each answer; the spike is the first task, runs before any adapter code, and an answer outside the rules amends this spec.

## User Scenarios & Testing *(mandatory)*

The primary user is Angel. After spec 004 he can dispatch an order and a real Claude Code session
starts, but nothing can tell whether it finished, stop it or find its output, so every order stays
`running`. A second user is the order core, which reaches a runner only through the `Runner`
interface. A third is the Verification feature (not yet written), which receives a finished run's
outputs and decides `delivered` or `partial`.

Nothing in this feature runs on its own: the core gains an operation that **observes** one order once.
Tests and the acceptance task call it now; the gateway calls it on an interval later.

### User Story 1 - Prove what the CLI reports and does before building on it (Priority: P1)

A spike (S7) records, as a checked-in file, what the installed Claude Code CLI reports for a session
that finished, failed, was stopped, is waiting for a human, was killed from outside, or survived a
restart; where a session's last-activity time can be read; what `stop` and `rm` do; and what a session
does at a permission prompt nobody answers.

**Why this priority**: Constitution VIII. S4 observed only two session states (`working`, `done`), saw
that a stopped session also reads `done` (row 31), and found no last-activity key in the listing (rows
21 and 24). `claude rm --help` on 2.1.337 now describes removing worktrees, while S4 row 33 (2.1.336)
saw a runner-made worktree left in place.

**Independent Test**: Read `specs/005-claude-local-observation/s7-findings.md`; each claim cites the
command run and the output observed, and each unanswered question is marked `[unverified]`.

**Acceptance Scenarios**:

1. **Given** the installed CLI, **When** the spike drives a session into each of the six situations,
   **Then** the findings state the exact `state` and `status` values listed for each.
2. **Given** a finished spike, **When** adapter work starts, **Then** every CLI behaviour the plan
   relies on has been checked against the findings, and any answer that breaks a requirement below
   amends this spec first. This includes any answer that breaks the factory's own commit (FR-005).

---

### User Story 2 - A finished run is noticed and its outputs are handed over (Priority: P1)

Angel's order has been running. Its session ends. The next observation sees that, records once that
the run finished, and makes the outputs available: the branch `factory/<order-id>` and the checkout.
The order stays `running`, because only Verification may call it `delivered` or `partial`. When the
outputs have been taken, a teardown removes the session and the checkout and keeps the branch.

**Why this priority**: It is the main path. Without it no order ever produces anything the factory can
use.

**Independent Test**: With the stand-in CLI, dispatch an order, switch the stand-in's session to
finished, observe twice: one `run_finished` event, status `running`; the outputs operation returns
branch and checkout. Tear down: no
session listed, no checkout, branch present.

**Acceptance Scenarios**:

1. **Given** a running order whose session is working, **When** it is observed before its deadline,
   **Then** the result is `running` with the session's last-activity time or none, the status is
   unchanged and no event is added.
2. **Given** a running order whose session has finished, **When** it is observed, **Then** one
   `run_finished` event is added, the status stays `running`, and the outputs are
   `factory/<order-id>` and the order's checkout directory.
3. **Given** a run already recorded as finished, **When** the order is observed again, even after its
   time limit, **Then** nothing changes: it is neither failed nor stopped, and no event is added.
4. **Given** a run recorded as finished, **When** teardown is requested, **Then** the session is no
   longer listed, the checkout directory and its git worktree entry are gone, the branch
   `factory/<order-id>` still exists, and one `released` event is added.

---

### User Story 3 - Cancelling an order really stops the work (Priority: P1)

Angel cancels a running order. The order becomes `cancelled`, its session is killed, and its session
record and checkout are removed. Cancelling does not ask the model to stop; it ends the process.

**Why this priority**: Today cancel only writes a word in the store (001 FR-017) while a paid session
with Angel's permissions keeps going.

**Independent Test**: Cancel a running order against the stand-in; the stand-in records one stop of
that session, no session is listed, no checkout remains, the order is `cancelled`.

**Acceptance Scenarios**:

1. **Given** a running order with a working session, **When** it is cancelled, **Then** its status is
   `cancelled`, the session is stopped and removed from the listing, the checkout is gone, the branch
   remains, and `cancelled` and `released` events exist once each.
2. **Given** the stop cannot be confirmed (the CLI errors or hangs), **When** the order is cancelled,
   **Then** it is still `cancelled`, a `stop_unconfirmed` event is added, the caller gets
   `STOP_UNCONFIRMED`, and the next observation of that order tries the stop and teardown again.
3. **Given** a sealed order that was never dispatched, **When** it is cancelled, **Then** it is
   `cancelled` and the runner is not called.
4. **Given** a session another order or Angel started, **When** an order is cancelled, **Then** that
   session is still listed and untouched.

---

### User Story 4 - A run that exceeds its time limit is stopped (Priority: P1)

Every order carries a time limit, sealed with it and covered by its hash. When an observation finds a
run still not finished at or after the limit, the factory fails the order, kills the session and
removes the session record and checkout.

**Why this priority**: The exploration requires an enforced limit, unlike the work plugin, whose
6-hour limit was never enforced. It is also the only way out for a session waiting on a permission
prompt that nobody will answer.

**Independent Test**: With an injected clock, dispatch with a 60-second limit; observe at 59 seconds
(unchanged) and at 60 seconds (`failed`, `RUN_TIMED_OUT`, stand-in records the stop, nothing left).

**Acceptance Scenarios**:

1. **Given** a running order with limit L whose session is working, **When** it is observed L-1
   seconds after dispatch, **Then** it stays `running`; at L seconds or later it becomes `failed` with
   `RUN_TIMED_OUT`, the session is stopped and torn down, and the branch remains.
2. **Given** a session that finished, **When** the first observation happens after the limit, **Then**
   the run is recorded as finished, not timed out.
3. **Given** a draft that names no time limit, **When** it is sealed, **Then** the sealed request holds
   21600 seconds and the request hash covers it.
4. **Given** a draft whose time limit is 0, negative, above 86400, fractional, a string or a boolean,
   **When** it is sealed, **Then** sealing is refused with `INVALID_FIELD` naming the limit.

---

### User Story 5 - Failure and doubt are never reported as success (Priority: P1)

A session that failed makes the order `failed`. A session the factory cannot judge leaves the order
`running`. A listing that cannot be read changes nothing. In every case only fixed codes are stored,
never text from the CLI, git or the operating system.

**Why this priority**: Constitution III and V, and the anti-goal "saying done when it is not".

**Independent Test**: Drive the stand-in into failed, absent, unrecognized-state and unreadable
listing, with a canary string in every output; check statuses, events and that the canary is nowhere.

**Acceptance Scenarios**:

1. **Given** a session the CLI reports as failed, **When** it is observed, **Then** the order is
   `failed` with `RUN_FAILED`, and the checkout is kept until teardown is requested.
2. **Given** a readable listing with no session for the order, or one in a state not in the verified
   set, **When** it is observed before the limit, **Then** the result is `unknown` and the order is
   unchanged.
3. **Given** the listing cannot be read, **When** the order is observed at any time, including after
   the limit, **Then** the order is unchanged, nothing is stopped or removed, and no CLI output is
   stored or returned.

---

### User Story 6 - One acceptance run proves it on the real CLI (Priority: P2)

On demand, Angel runs one paid, confirmation-gated task that shows three real orders: one polled to
finished, one cancelled while running, one stopped by its time limit. Each leaves no session and no
checkout behind.

**Why this priority**: It is the "done when". P2 because the stand-in tests cover each behaviour
cheaply.

**Independent Test**: The task with the opt-in set exits 0; without the opt-in it starts nothing.

**Acceptance Scenarios**:

1. **Given** the opt-in and Angel's confirmation, **When** the task runs with a first order whose brief
   asks it to write one file, **Then** `factory/<order-id>` holds at least 1 commit past the sealed
   base after the outputs are collected, the same tip is there after teardown, the three orders end
   respectively `running` with `run_finished` (then torn down), `cancelled`, and `failed` with
   `RUN_TIMED_OUT`, with 0 sessions and 0 checkouts left, and one line is appended to
   `specs/005-claude-local-observation/acceptance-runs.md`.
2. **Given** no confirmation or no opt-in, **When** the task runs, **Then** no session starts and no
   line is appended.

---

### Edge Cases

- A session stopped by hand (`claude stop`) reads like a finished one (S4 row 31), so it is recorded
  as `run_finished`. That claims only that the run ended; Verification decides what it produced. The
  factory's own stops are never read this way, because it records `cancelled` or `failed` first.
- A session waiting at a permission prompt reads `waiting`, and its order stays `running` until the limit. One (amended: A-004)
  that ended its turn with a question is finished once quiet (FR-003).
- Two sessions claim one order (a hand-started copy): observation reports `unknown`; cancel, timeout
  and teardown stop and remove both, because both live in this order's checkout.
- Cancel and an observation race: whichever commits first decides. An observation that saw `finished`
  after the order was cancelled records nothing but the teardown.
- Cancelling a running order whose run already finished is allowed and discards its checkout.
- A cancelled or timed-out run's uncommitted changes are discarded with the checkout. Commits on
  `factory/<order-id>` survive.
- The order is `launching`: observation is refused with `INVALID_TRANSITION`; resolve settles it first
  (001). A late handle stored on an order that already moved to `failed` is stopped and torn down by
  the next observation of that order.
- Teardown cannot complete (the source repository moved, the CLI refuses to remove the session): the
  factory removes what it safely can, records `teardown_incomplete` and no `released` event, and a
  later call retries.
- The checkout directory was already removed by hand: teardown still removes the session record and
  the stale worktree entry; the outputs report the checkout as absent.
- A session in `acceptEdits` can edit files but cannot run other shell commands, including `git
  commit`: such a command waits for approval until the time limit, and the timed-out run's
  uncommitted work is discarded. Briefs must not ask the session to commit.
- The outputs of a `RUN_FAILED` order are found by hand (`<root>/<order-id>/work` and
  `factory/<order-id>`); the outputs operation answers only finished runs.
- The sealed request no longer matches its hash: an owed teardown still stops the session, skips the
  release and records `teardown_incomplete`; the teardown operation fails with `HASH_MISMATCH`.
- An order sealed before this feature has no sealed limit: 21600 seconds applies. Its hash does not
  cover that value; the plan justifies this against constitution I (only test orders exist today).
- An order that ended `failed` with `LAUNCH_NOT_FOUND` has no handle: its leftover checkout is still
  removed by hand, as 004 states.
- Observing any other order past `running` that owes no teardown returns its status, adds no event and
  calls no runner.
- Unknown order id: `ORDER_NOT_FOUND`. Observation or teardown of a `draft` or `sealed` order:
  `INVALID_TRANSITION`. A wrong or missing actor: `INVALID_ACTOR`.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: A spike MUST run before any adapter code and write
  `specs/005-claude-local-observation/s7-findings.md` answering, with commands and observed values:
  the listed `state` and `status` for a finished, failed, stopped, permission-blocked,
  externally-killed and post-restart session; a source for last-activity time; whether `stop` ends the
  processes the session started; the exit behaviour of `stop` and `rm` on a finished, already-stopped
  and already-removed session; whether `rm` on the installed version touches a runner-made worktree
  with uncommitted changes; and what a `--bg` session does at a permission prompt nobody answers.
  A claim not run is marked `[unverified]`.
- **FR-002**: The `Runner` interface MUST gain `poll`, `cancel`, `collect` and a teardown operation
  (`release`) for a stored handle, implemented for `claude@local`. The core MUST NOT test the runner id
  or kind anywhere. An empty, non-string or malformed handle (for `claude@local`, anything but 8
  lowercase hex characters) MUST raise `RunnerError` with no arguments and run no external command.
- **FR-003**: `poll` MUST return exactly one of `running`, `waiting`, `finished`, `failed` or `unknown`, (amended: A-001, A-003)
  plus the
  last-activity time or none. That time is only ever a timezone-aware UTC time parsed from a structured
  field or a file timestamp; anything that does not parse is none. `finished` and `failed` MUST come only from state values the spike
  verified, except that a `working` or `blocked` session is `finished` when no turn is running (listed
  `status` `idle`, or neither `pid` nor `status` listed) and its transcript and every subagent transcript
  have been unchanged for at least 300 seconds. Any other `blocked` session is `waiting`;
  an absent session, two matching sessions or any other value is `unknown`. A listing that
  cannot be read or parsed MUST raise, which is distinct from `unknown`. `poll` changes nothing.
- **FR-004**: `cancel` MUST run `claude stop` and then `claude rm` for every session of the order, then
  kill every process of Angel's user whose working directory is the order's checkout or inside it,
  except the factory's own process and its ancestors. It returns normally only when the listing shows
  none of the sessions running and a new scan finds no such process; no matching session and no such
  process is success. Calling it again MUST succeed with the same end state. If it cannot confirm both,
  including when processes cannot be scanned or the checkout path holds a symlink (it then signals no
  process), it MUST raise. A process that has moved its working directory outside the checkout is out
  of scope and may keep running.
- **FR-005**: `collect` MUST commit anything uncommitted in the checkout (tracked changes and
  untracked files that are not ignored) to `factory/<order-id>`, then return that branch name and the
  checkout directory, or "checkout absent" without running git. With nothing uncommitted it makes no
  commit. Both returned values MUST be composed by the factory from its own root and the order id,
  never taken from CLI or session output. The commit MUST run no hook and take no git configuration
  from the checkout: the git directory comes from the sealed repository, never from a file in the
  checkout, and signing is off. (Filters Angel's own configuration defines still run; research R4.) A checkout that holds a nested `.git`, or is not on `factory/<order-id>`,
  MUST raise and commit nothing. It MUST NOT merge or push.
- **FR-006**: `release` MUST remove the order's sessions from the CLI listing, then the checkout
  directory and its git worktree entry, including uncommitted changes. It MUST NOT delete the branch,
  MUST refuse while a session of the order is running, and MUST succeed when already done.
- **FR-007**: `cancel` and `release` MUST act only on sessions whose name is `factory/<order-id>` and
  whose working directory is that order's checkout, and only on paths inside the factory-owned root
  (plus the sealed repository's git metadata), without following symlinks.
- **FR-008**: A time limit in whole seconds, `time_limit_seconds` in the launch description, MUST be
  sealed with each order and covered by its request hash. Allowed values are 1 to 86400; any other
  value or type is refused at seal with `INVALID_FIELD`. A draft that names none is sealed with 21600.
- **FR-009**: The core MUST provide an observe operation (actor `core`) for one order. For a `running`
  order whose run is not recorded finished, it MUST apply:

  | Poll says | Before the limit | At or after the limit |
  |---|---|---|
  | `running` | no change | `failed` `RUN_TIMED_OUT`, then cancel and release |
  | `unknown` | no change | `failed` `RUN_TIMED_OUT`, then cancel and release |
  | `finished` | record `run_finished`, stays `running` | same as before the limit |
  | `failed` | `failed` `RUN_FAILED`, checkout kept | same as before the limit |
  | raises | no change | no change |

  Observe MUST return the order's status after the call, a `run` value and the last-activity time or
  none. `run` is what the poll said; `unreadable` when the poll raised (observe itself does not fail);
  `finished`, without polling, for a run already recorded finished; and none when the order is not
  `running`. Outputs come only from the outputs operation (FR-011).

- **FR-010**: The limit MUST be measured from the order's dispatch time and is reached when the
  elapsed time is greater than or equal to it. It is enforced by observation; this feature adds no
  background process, so a limit that passes while nothing observes is enforced at the next
  observation. The factory MUST record the `failed` or `cancelled` status before it stops a session.
- **FR-011**: On first seeing `finished`, the core MUST call `collect` and add one `run_finished`
  event; if `collect` fails, nothing is recorded and a later observation retries. The core MUST offer
  an outputs operation (actor `core` or `operator`) that returns the branch and the checkout, or
  "checkout absent" (also after teardown), for a `running` order whose run is recorded finished, and
  refuses any other order with `INVALID_TRANSITION`. If `collect` fails there, the call fails with
  `OUTPUTS_UNAVAILABLE`. It MUST NOT move any order to `delivered` or
  `partial`.
- **FR-012**: Cancelling a `running` order MUST record `cancelled` (as 001 does) and then call
  `cancel` and `release`. This replaces 001 FR-017's "recorded only". The order stays `cancelled`
  whatever follows. If `cancel` cannot confirm the stop, a `stop_unconfirmed` event is added and the
  call then fails with `STOP_UNCONFIRMED`, so the caller learns at once that the session may still be
  running. If the stop is confirmed but `release` cannot complete, a `teardown_incomplete` event is
  added and the call fails with `TEARDOWN_INCOMPLETE`. Cancel of a `sealed` order calls no runner; other statuses are refused as in 001.
- **FR-013**: A `cancelled` order, or one `failed` with `RUN_TIMED_OUT`, that has a handle and no
  `released` event owes a teardown, and observing it MUST retry `cancel` and `release`. A timeout or
  retry that cannot stop or release adds the same events as FR-012; observe does not fail. The same holds
  for a terminal order holding a late handle. A completed teardown adds one `released` event.
- **FR-014**: A teardown operation (actor `core` or `operator`) MUST release a run recorded finished,
  or a `failed` or `cancelled` order with a handle. It MUST refuse any other order with
  `INVALID_TRANSITION`, including a `running` order whose run is not recorded finished. For a
  `failed` or `cancelled` order it MUST call `cancel` before `release`, so a late-handle or unstopped
  session can be cleared by hand; an unconfirmed stop fails with `STOP_UNCONFIRMED`. A release that
  cannot complete fails with `TEARDOWN_INCOMPLETE`.
- **FR-015**: Each of `run_finished`, the `failed` or `cancelled` transition and `released` MUST be
  recorded at most once per order, including under concurrent calls. An observation that learns
  nothing new adds no event; `stop_unconfirmed` is added at most once per order, and
  `teardown_incomplete` at most once per order. The lifecycle transition table is
  unchanged.
- **FR-016**: The runner MUST keep 004's rules for every new command: no CLI, git or OS text in any
  return value, exception, log or store file (one argument-less error); a bounded timeout, no shell,
  arguments as a list; environment limited to `PATH`, `HOME`, `USER`. No spend cap is passed.
- **FR-017**: The default test suite (`uv run pytest -q`) MUST cover FR-002 to FR-016 with the stand-in
  CLI and an injected clock, starting no real session.
- **FR-018**: An acceptance task following 004's FR-013 and FR-014 (explicit opt-in, interactive
  confirmation naming the model and saying the run is paid, excluded from default collection, fails
  when the CLI is missing or logged out, its own cleanup) MUST run the three orders of User Story 6
  against the real CLI and append to `acceptance-runs.md`: date, CLI version, token usage, duration,
  pass or fail. The finished order MUST prove the commit of User Story 6 survives teardown.

### Key Entities

- **Observation**: one look at one order. Result: `running`, `finished`, `failed` or `unknown`, plus
  last-activity time or none.
- **Time limit**: whole seconds sealed with the order, counted from dispatch.
- **Outputs**: the branch `factory/<order-id>` and the checkout directory (or absent).
- **Run events**: `run_finished`, `stop_unconfirmed`, `teardown_incomplete`, `released`, each carrying
  only fixed fields.
- **Reason codes**: `RUN_TIMED_OUT`, `RUN_FAILED`, `STOP_UNCONFIRMED`, `TEARDOWN_INCOMPLETE` and
  `OUTPUTS_UNAVAILABLE` join the existing enumeration.
- **S7 findings**: the checked-in record of CLI behaviour that the plan cites.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: All 10 cells of the FR-009 table end in exactly the stated status, reason, events and
  stop or no-stop, against the stand-in.
- **SC-002**: After 20 repeated observations or cancels of one order, including concurrent ones, there
  is exactly 1 status transition and 1 `released` event, and 0 stops of any other session.
- **SC-003**: With a canary in every failing output (listing, stop, remove, git, hang, invalid
  listing), 0 occurrences across the store, its export, return values and exception chains.
- **SC-004**: After every completed teardown there are 0 sessions listed for the order, 0 checkout (amended: A-002)
  directories and worktree entries, the branch tip is the same commit as before teardown (including a
  tip past the base), and the source repository's status and HEAD are unchanged. After every `cancel`
  that returns normally there are 0 processes of Angel's user working inside the checkout, other than
  the factory's own and its ancestors.
- **SC-005**: One real-CLI acceptance run passes all three orders with 0 sessions and 0 checkouts left,
  and records its token usage.
- **SC-006**: The default suite passes with 0 skipped and 0 expected-to-fail tests and grows by less
  than 30 seconds on the 4-core reference environment.
- **SC-007**: In a real git repository with a hook and a rewritten `.git` file planted in the
  checkout, `collect` runs neither, and a clean checkout gains 0 commits.

## Assumptions

- The limit is enforced when the order is observed. Until the gateway observes on an interval, only
  tests, the acceptance task or a deliberate call enforce it. A per-order watchdog process is not part
  of this feature.
- The default limit is 21600 seconds (the work plugin's 6 hours) and the maximum 86400. The limit is on
  total run time, not on inactivity; last-activity time is reported but decides nothing.
- Finished and `RUN_FAILED` runs keep their checkout until teardown is asked for, since it may hold the
  only copy of the work. Cancelled and timed-out runs are torn down at once.
- A finished order stays `running` until Verification ships; its `run_finished` event tells them apart.
  Order status and list results do not show it until then.
- `RUN_FAILED` takes `failed` from the harness's own failure report. It claims no success, and the
  branch and checkout are kept; the plan justifies this against constitution III.
- Cancel stays available to the model actor (001 FR-020), so a model's cancel now ends a real session
  and discards uncommitted work. No model-reachable entry point exists yet (001 FR-018).
- `release` extends the exploration's port table. Whether the order id travels with the handle, and how
  the runner learns the sealed repository at teardown, are plan decisions.
- The factory's commits are unsigned, run no repository hooks and are not secret-scanned. Delivery
  must scan every commit past the base before anything is pushed.
- The time limit is wall-clock: a machine that sleeps past it times the run out at the next
  observation. The core owns the `time_limit_seconds` key for every runner.
- Token usage is recorded for acceptance runs only, as in 004. Recording it per order is not part of
  this feature.
- As in 004, the acceptance run dispatches without a prompt per order; the plan justifies it against
  constitution II.
- Single operator, single machine, macOS or Linux, local repository.
- Out of scope: deliverable evaluation and `delivered`/`partial` (Verification), Hindsight recall, the
  insights channel, the gateway and OAuth, routing, other runners and placements (sandbox, cloud,
  Codex, pi, Kimi), a scheduler or daemon, notifications, retries or relaunch, per-flow turn limits
  (issue #30), delivery (push, merge, pull request) and deleting order branches.
