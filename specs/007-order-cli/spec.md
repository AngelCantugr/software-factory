# Feature Specification: Order CLI, Runner Hardening and Transcript Capture

**Feature Branch**: `007-order-cli`

**Created**: 2026-12-15

**Status**: Draft

**Input**: User description: "007: CLI driving adapter, runner hardening and transcript capture.
Lift FR-018 to exactly one allowlisted `sf` entry point that Angel drives from Claude Code, with the
dispatch approval kept human through a Claude Code permission `ask` rule; run `claude@local` under a
credential-stripped runner home with factory-owned settings; copy every session transcript before
`release()` deletes it; a count-only weekly report." Source:
`docs/explorations/2026-12-15-council-roadmap/` (section 3, layers 007-1 to 007-3, and the
transcript), decisions D17, D18, D20, D22 and D24 in
`docs/explorations/2026-12-01-initial-exploration/README.md`, `specs/001-order-core/` (FR-018),
`specs/004-claude-local-runner/`, `specs/005-claude-local-observation/`,
`specs/006-verification-results/`.

## Clarifications

### Session 2026-12-15

Answered from the council roadmap, whose recommendations Angel accepted on 2026-12-15.

- Q: Why lift FR-018 before the gateway exists? → A: No order can be placed outside the test suite,
  so the factory cannot be used or measured. A thin command-line tool is a second driving adapter
  over the same core (D17); the gateway, OAuth and the long-running service are deferred, not
  dropped.
- Q: How does the approval stay human when the tool is run from Claude Code? → A: Approval stays
  fused with dispatch. The one dispatching command is gated by a Claude Code permission `ask` rule
  shipped with the repository and never appears in any allow list (D18). Claude Code's
  documentation states that an explicit `ask` rule prompts in every permission mode, including auto
  and bypass, and that headless and `dontAsk` sessions deny it, so a runner session can never
  dispatch. If that behaviour is ever observed to fail, the fallback is to require an interactive
  terminal.
- Q (PO review 2026-12-15): What approval source does a dispatch record, given the rule lives
  outside the factory? → A: The source must match the evidence. `operator_prompt` (the name spec
  001 reserved) is recorded only when the invocation carries Claude Code's session marker and none
  of the factory's runner markers. Without that marker the command requires an interactive terminal
  and Angel typing the order id back (D18's fallback), and records `operator_terminal`; with no
  interactive terminal it refuses with `PROMPT_REQUIRED`. A dispatch from inside a runner session is
  refused. Every recorded dispatch therefore follows a prompt Angel answered (PO review round 2). Indirect paths a session with broad
  shell access could still take (a wrapped shell command, importing the core directly) remain the
  recorded deviation from principle II that spec 001 stated, now with the exit condition moved to
  the gateway feature (FR-020).
- Q (PO review 2026-12-15): When are verified orders torn down, so their transcripts are saved? →
  A: `order status` tears an order down as soon as it reaches `delivered`, `partial`, `failed` or
  `cancelled`, saving transcripts first; `order teardown` retries a teardown that was refused. The
  branch is always kept, so nothing delivery needs is lost.
- Q (plan stage, 2026-12-15): Which `HOME` do verify commands see? → A: the runner home too
  (FR-008a). The plan found that spec 006's verification adapter runs the agent's tests with the
  operator's real `HOME`, which would have left the credential path open in the one place the agent's
  code runs most.
- Q (PO review round 3): Where does the `ask` rule live, given orders are placed from another
  repository (D24)? → A: In Claude Code's user-scope settings, added by `runner setup`; dispatch
  checks it is present before recording `operator_prompt`.
- Q: Why harden the runner now rather than wait for a sandbox? → A: The verify checkout isolates the
  verdict, not the run. Today the runner inherits Angel's real home directory, so any test the agent
  runs can read his GitHub, SSH and cloud credentials. A runner home that holds only Claude's own
  authentication closes that path; the sandbox placement waits for its own trigger (D20).
- Q: Why capture transcripts in this feature when nothing parses them yet? → A: `release()` deletes
  the order's sessions, and the session transcript is the only record of what a run did and cost.
  Deleting it cannot be undone. Capture now, parse later (council round 2).
- Q: What does the weekly report show in this feature? → A: Counts only, from the existing event
  log, plus the number of denied tool calls per order read from the saved transcripts. Wait split,
  rescues, factory share and usage columns arrive with delivery (spec 009) (D22).

## User Scenarios & Testing *(mandatory)*

The primary user is Angel, working in Claude Code in his chosen home repository (D24). Specs 001 to
006 built an order core that can seal, dispatch, run, observe and verify an order, but only a test
or a Python prompt can call it. After this feature Angel can take an order from intent to a
verified result without leaving Claude Code, every dispatch still needs his answer to a prompt, a
run can no longer read his credentials, and nothing a run produced is lost when it is cleaned up.

### User Story 1 - Place and dispatch an order from Claude Code (Priority: P1)

Angel writes a brief (or points at a spec file in the repository), creates and seals an order,
answers one permission prompt to dispatch it, and later checks its status, all from a Claude Code
session in the repository he is working on. The `/order` skill that wraps these commands is out of
scope here (see Out of Scope); Claude Code runs the commands directly.

**Why this priority**: Without a way in, the factory has zero orders, and every success measure and
the kill criterion are untestable.

**Independent Test**: In a temporary repository with the stand-in runner, run the four commands in
sequence and confirm the order goes `draft`, `sealed`, `launching`/`running`, and is reported with
its status; confirm the dispatch command cannot run without a prompt answer.

**Acceptance Scenarios**:

1. **Given** a repository whose HEAD is commit `C` and a brief file, **When** Angel runs the create
   command with an intent, the brief, the runner, the model and one verify command, **Then** a
   `draft` order exists with `base_sha` = `C`, and the command prints its order id and status
   `draft`.
2. **Given** a `draft` order, **When** Angel runs the seal command, **Then** the order is `sealed`
   and the command prints the order id, status `sealed` and the request hash.
3. **Given** a `sealed` order and the shipped permission settings, **When** a Claude Code session
   runs the dispatch command, **Then** Claude Code prompts Angel before the command runs; **When** he
   accepts, **Then** the order leaves `sealed` exactly once and the dispatch event records the
   approval source `operator_prompt`.
4. **Given** a running or finished order, **When** Angel runs the status command, **Then** the
   factory settles a `launching` order, observes a `running` one, verifies a finished one, tears it
   down once it is `delivered`, `partial`, `failed` or `cancelled`, and prints only fixed fields:
   order id, status, last event type and time, and, once verified, the count of checks by outcome.
5. **Given** the same `sealed` order, **When** the dispatch command runs a second time, **Then** it
   is refused with `ALREADY_DISPATCHED` and nothing is launched.
6. **Given** a `sealed` order and no Claude Code session marker, **When** the dispatch command runs
   in an interactive terminal and Angel types the order id back, **Then** the order is dispatched and
   the event records `operator_terminal`; **When** he types anything else, **Then** it refuses with
   `PROMPT_REQUIRED` and nothing changes; **When** standard input is not a terminal, **Then** it
   refuses with `PROMPT_REQUIRED`, exit status 2, and records nothing.
7. **Given** a `draft`, `sealed`, `failed` or `cancelled` order already torn down, **When** the
   status command runs, **Then** it prints the fixed fields only and calls no runner.
8. **Given** a `running` order, **When** Angel runs the cancel command, **Then** the order is
   `cancelled`, its session is stopped and torn down (transcripts saved first), and the command
   prints the order id and `cancelled`; **Given** a `delivered` order, **When** he cancels it,
   **Then** it is refused with `INVALID_TRANSITION`, exit status 2, and nothing changes.
9. **Given** a store with 3 orders in 2 repositories, **When** Angel runs the list command, **Then**
   it prints one line per order (id, repository, status, last event time), newest first; with a
   repository or status filter it prints only matching orders; on an empty store it prints nothing
   and exits 0.
10. **Given** a `launching` order whose launch never resolved, **When** Angel cancels it, **Then** the
   core's lifecycle decides: `launching` is not cancellable (`sealed -> cancelled` and
   `running -> cancelled` are the only cancel edges), so the command refuses with
   `INVALID_TRANSITION` and prints that `order status` settles a launch first.
11. **Given** a second repository with no project settings and a Claude Code session in it, **When**
   the dispatch command runs after `runner setup`, **Then** Claude Code prompts (the user-scope `ask`
   rule applies) and the event records `operator_prompt`; **Given** the user-scope `ask` rule was
   removed, **Then** the command refuses with `PROMPT_RULE_MISSING` and nothing changes.

---

### User Story 2 - A run's credential lookups find nothing and it cannot rewrite its own rules (Priority: P1)

A factory run executes code the agent wrote (tests, builds) on Angel's machine. Tools that look
for credentials through the home directory or the environment (git, `gh`, SSH, cloud command-line
tools, package managers) must find none of his, and the run must not be able to change the
permission settings it was launched with, nor drive the factory itself. A run still executes as
Angel's own user, so a program that opens his files by absolute path can still read them; that
residual is accepted until the sandbox placement's trigger fires (D20) and is recorded by a probe.

**Why this priority**: The first real order runs arbitrary repository code. Shipping the way in
without this would hand every run Angel's credentials on day one.

**Independent Test**: Launch a run whose verify command probes for credential files under its home
directory and whose session edits its settings file; confirm the probe finds none and the edit is
reported.

**Acceptance Scenarios**:

1. **Given** a sealed order, **When** it is launched, **Then** the runner's home directory is the
   factory-owned runner home and not Angel's home directory.
2. **Given** a runner home that contains any credential location in the FR-010 list, **When** an
   order is launched, **Then** the launch is refused before any session starts, the order ends
   `failed` with reason `RUNNER_HOME_UNSAFE`, and no attempt beyond the consumed one is made.
3. **Given** a launched order, **When** the factory-written settings file for that order differs at
   collect time from its hash at launch, **Then** the order's outputs report the settings as
   changed and verification records a failing `settings` check, so the order cannot be `delivered`.
4. **Given** a running session, **When** it attempts any `sf` command (for example
   `sf order cancel <another id>` or `sf order dispatch <id>`), **Then** the attempt is denied by the
   order's settings and no order changes status.
5. **Given** a running session that bypasses the settings (for example a wrapped shell command), **When**
   it runs `sf order dispatch`, **Then** the command itself refuses with `RUNNER_CONTEXT` because
   the factory's runner marker is in its environment, and no order changes status.
6. **Given** a launched order, **When** a probe in its sealed verify command (run by the
   verification adapter) reads `$HOME/.ssh`,
   `$HOME/.config/gh` and the operator's home by absolute path, **Then** the first two find nothing
   and the third result is recorded in the acceptance run as the known residual.

---

### User Story 3 - Every run's transcript is kept before cleanup (Priority: P2)

When an order is torn down, the factory first saves every transcript file of its session(s) into
the order's own directory, and only then removes the session.

**Why this priority**: It is the only irreversible loss in the roadmap. It does not change whether
an order lands, so it follows the two P1 stories, but it must ship before the first real order.

**Independent Test**: With the stand-in runner writing two transcript files for one session, tear
the order down and confirm both files are saved byte for byte with recorded hashes before the
session is removed; then make saving fail and confirm teardown refuses and removes nothing.

**Acceptance Scenarios**:

1. **Given** a finished order whose session wrote transcript files, **When** it is torn down,
   **Then** each file is saved once into the order's artefacts with its SHA-256, and the session is
   removed afterwards.
2. **Given** a save that fails (disk full, permission denied), **When** teardown runs, **Then**
   teardown is refused with `TRANSCRIPT_NOT_SAVED`, the session and checkout are left in place, and
   a retry after the cause is fixed succeeds.
3. **Given** a session that left no transcript, **When** teardown runs, **Then** one `usage_missing`
   event is recorded with reason `TRANSCRIPT_ABSENT` and teardown proceeds.
4. **Given** a session whose main transcript is a regular file but one subagent transcript path is a
   symlink, **When** teardown runs, **Then** the regular file is saved, the symlink is neither
   followed nor copied, one `usage_missing` event with reason `TRANSCRIPT_UNSAFE` is recorded for
   that path, and teardown proceeds.
5. **Given** an order already torn down, **When** teardown runs again, **Then** no artefact is
   written twice and the call succeeds.

---

### User Story 4 - A weekly count tells Angel whether the factory is alive (Priority: P3)

Angel runs one report command and sees how many orders were created, dispatched and finished in
the current ISO week (Monday 00:00 local time until now), whether the last full week met the target
of 3 orders, whether the kill rule is tripped, and how many tool calls were denied per order.

**Why this priority**: It tests the kill criterion and spots a mistuned allow list in week 1, but
it changes nothing about whether an order runs.

**Independent Test**: Seed a store with events across 5 weeks and saved transcripts with known
denials; compare the report to a hand count.

**Acceptance Scenarios**:

1. **Given** a seeded event log, **When** the report runs, **Then** it prints, for the current ISO
   week and the last full ISO week, the count of orders created, dispatched, `delivered`, `partial`,
   `failed` and `cancelled`, each equal to a hand count of the log.
2. **Given** a dispatch at exactly Monday 00:00 local time, **When** the report runs, **Then** that
   dispatch counts in the week that starts at that instant, not the one before.
3. **Given** a first dispatch less than 4 full ISO weeks ago, **When** the report runs, **Then** the
   kill rule prints `not yet evaluable`; **Given** 4 or more full weeks since the first dispatch and
   0 dispatches in each of the last 4 full weeks, **Then** it prints `tripped`; otherwise `ok`.
4. **Given** saved transcripts, one with 2 known denials, one with none, and one that cannot be read
   as a transcript, plus an order with no saved transcript, **When** the report runs, **Then** it
   lists those orders with `2`, `0`, `unknown` and `n/a`.

### Edge Cases

- The create command names a source that is a URL: refused with `UNSUPPORTED_SOURCE`; URLs arrive
  with the sandbox placement.
- The source path is outside the repository, is a symlink, or does not exist: refused with
  `INVALID_SOURCE` or `SOURCE_NOT_FOUND`; nothing is created.
- The source file is empty: `MISSING_FIELD` (`brief`). Larger than 256 KiB: `SOURCE_TOO_LARGE`.
- The source contains a secret pattern: sealing refuses it exactly as it refuses a secret in a
  typed brief (spec 001).
- An unknown order id on any command: `ORDER_NOT_FOUND`, exit status 2, nothing written.
- No verify command given: `order new` refuses with `MISSING_FIELD` naming
  `verify` (D23); a repository without a test command takes only report orders, which are out of
  scope here.
- The repository has no commits, or the working tree is not a git repository: `INVALID_FIELD`
  naming `repo`.
- A command run with an unknown subcommand or a missing argument: usage text, exit status 64,
  nothing written.
- The runner home's credentials file is missing, not a regular file or not owner-only at launch:
  the launch refuses before starting anything, the order ends `failed` with reason
  `RUNNER_AUTH_MISSING`, and `order status` prints `next=sf runner setup`.
- The runner's login has lapsed (the file exists but a real call is refused): `order dispatch` and
  `runner setup` refuse with `RUNNER_AUTH_MISSING`, exit 2, nothing changed, and print the sign-in
  step.
- Two status commands at once on the same order: the core's existing claims settle it; each prints
  the status it observed and neither corrupts the other.
- A transcript file appears after the save but before removal: it is not saved; the next teardown
  attempt is idempotent and does not reopen the order. Accepted loss, recorded in Assumptions.

## Requirements *(mandatory)*

### Functional Requirements

**The command-line driving adapter (layer 007-1)**

- **FR-001**: The repository MUST ship exactly one entry point a model session can reach: a
  console command `sf`. The entry-point contract test MUST change from "none" to "exactly this
  one"; any other console script, `__main__` module, MCP server or network listener MUST still fail
  it. This amends 001 FR-018.
- **FR-002**: `sf` MUST offer these commands and no others: `order new`, `order seal`,
  `order dispatch`, `order status`, `order teardown`, `order cancel`, `order list`, `report week`
  and `runner setup`. Each MUST call only the core's public operations (create, seal, dispatch,
  resolve, observe, verify, teardown, cancel, and the reads get, list, events, sealed hash and
  artefact list), with two named exceptions: `runner setup`
  calls the runner adapter's setup, and `report week` only reads events and saved artefacts. No
  command may hold lifecycle logic or write to the store directly. A contract test MUST assert that an order's status is written
  only through the lifecycle transition function.
- **FR-003**: `order new` MUST take: `--intent "<text>"` (required); exactly one brief source, (amended: A-001, A-002, A-005)
  `--brief "<text>"` or `--from <path>`; `--runner <id>` (default `claude@local`); `--model <name>`
  (default from the factory configuration; none configured and no flag → `MISSING_FIELD` naming
  `model`); one or more `--verify "<command>"` (required, D23); `--report <path>` (required, the
  repository-relative path of the report file the run must leave on its branch); and
  optionally `--time-limit <seconds>` (default and maximum as in spec 001). The repository is the
  current working tree's root and `base_sha` its HEAD commit at creation. `--from` MUST read a
  regular file inside that working tree and freeze its content into the brief at creation, so the
  sealed hash covers the exact text. Refusals, each creating nothing: a URL →
  `UNSUPPORTED_SOURCE`; a path outside the repository or a symlink → `INVALID_SOURCE`; a missing
  file → `SOURCE_NOT_FOUND`; more than 256 KiB → `SOURCE_TOO_LARGE`; empty brief →
  `MISSING_FIELD` naming `brief`; no intent → `MISSING_FIELD` naming `intent`; no verify command →
  `MISSING_FIELD` naming `verify`; no or empty report path → `MISSING_FIELD` naming `report`; not
  a git repository or no commits → `INVALID_FIELD` naming
  `repo`. A working tree with uncommitted changes is not refused, but `order new` MUST print the
  fixed field `uncommitted_changes: true`, because the run's checkout starts at `base_sha` and will
  not see them. The deliverable predicate is the branch, at least one commit past base, the verify
  commands, an empty task list (`tasks: []`) and the `--report` path as `report_path`; `pr` is
  `optional` until spec 009. The launch description MUST carry the `claude@local` launch arguments
  (spec 004 data model `args`): the brief, the repository root and `base_sha` as stored at creation,
  permission mode `dontAsk`, and the branch `factory/<order id>`, filled at seal.
- **FR-004**: `order dispatch` MUST be the only command that dispatches, and the core's dispatch
  MUST remain fused with the approval (constitution II). Because orders are placed from the home
  repository (D24), not this one, the `ask` rule matching `sf order dispatch` MUST live in Claude
  Code's user-scope settings, which apply in every repository: `runner setup` MUST add it there
  (and print that it changed that file), and MUST refuse with `PROMPT_RULE_CONFLICT`, exit 2,
  changing nothing, if that file already holds an `allow` rule matching the command. Before
  recording `operator_prompt`, `order dispatch` MUST check that the user-scope settings hold the
  `ask` rule, and that neither the user-scope settings nor the current repository's project or local
  settings hold an `allow` rule that matches the command or a wrapper or interpreter able to run it
  (for example `uv run`, `env`, `bash`); otherwise it MUST refuse with `PROMPT_RULE_MISSING`, exit 2,
  recording nothing. The same conflict rule applies to `runner setup`'s `PROMPT_RULE_CONFLICT`. The
  user home these files are found under MUST come from the operating system's account record, not
  from `HOME`. A contract test MUST assert that no settings file shipped in the
  repository, written by `runner setup`, or written by the factory for a runner contains an `allow`
  rule matching the command. Every dispatch MUST follow a
  prompt Angel answered, and the recorded approval source MUST say which: `operator_prompt` when the
  process environment carries Claude Code's session marker and none of the factory's runner
  markers; otherwise `operator_terminal`, only after the command, attached to an interactive
  terminal, asked Angel to type the order id and he typed it exactly. Without an interactive
  terminal, or on a mismatch, it MUST refuse with `PROMPT_REQUIRED`, exit status 2, recording
  nothing. Before prompting or consuming the approval it MUST also check the configured runner home exactly
  as a launch would (FR-008, FR-010) and refuse with `RUNNER_HOME_UNSET` or `RUNNER_HOME_UNSAFE`,
  exit 2, with no status change; it MUST also make one real call to Claude under the runner home
  and refuse with `RUNNER_AUTH_MISSING` (not signed in) or `RUNNER_PROBE_FAILED` (no answer for
  another reason, such as no network), exit 2, approval not consumed; the launch-time check stays as
  the backstop. It MUST refuse with
  `RUNNER_CONTEXT`, recording nothing, when a runner marker is present: the marker variable every
  factory launch sets, a `HOME` other than the account's own home, or an ancestor process working
  inside the factory's runner directory. `operator_signal`
  is no longer recorded by any shipped path.
- **FR-005**: `order status` MUST, in one call: settle a `launching` order (resolve), observe a
  `running` one and, while it stays `running`, print as `run` what the run was seen doing (`running`,
  `waiting`, `finished`, `unknown` or `unreadable`), verify one whose run has finished, tear down one that is `delivered`, `partial`,
  `failed` or `cancelled` and not yet released, and print the resulting status. On a `draft` or
  `sealed` order, or one already released, it MUST call no runner. A teardown refusal MUST be
  printed as its refusal code alongside the status, with exit status 2.
- **FR-005a**: `order teardown <id>` MUST run the core's teardown (with transcript capture) and
  print the order id and status, or the refusal code; it exists to retry a refused teardown.
- **FR-005b**: `order cancel <id>` MUST cancel a `sealed` or `running` order through the core
  (which stops and tears down a running session, saving transcripts first) and print the order id
  and `cancelled`; any other status, `launching` included, is refused with `INVALID_TRANSITION`,
  exit status 2, as the lifecycle table has no cancel edge from it.
- **FR-005c**: `order list` MUST print one line per order (id, repository, status, last event time),
  newest first, optionally filtered by `--repo` and `--status`; an empty result prints nothing and
  exits 0.
- **FR-006**: Every command MUST print only fixed fields built from ids and structured data (order (amended: contracts A-006)
  id, status, event type and time, request hash, check counts by outcome, refusal code, and each
  `allow_paths` entry that `order new` and `order seal` print, escaped as 008 FR-012 sets out but
  not cut, and the path of each failing `scope` row that `order status` prints, escaped and cut at
  200 bytes as 008 FR-012 sets out; amended: contracts A-008), never runner, transcript or command output (constitution V). With `--json` the same
  fields MUST be printed as one JSON object.
- **FR-007**: Exit status MUST be 0 on success, 2 on a refusal (with the refusal code printed), 64
  on a usage error and 1 on any other failure, with no traceback or exception text printed.

**Runner hardening (layer 007-2)**

- **FR-008**: `claude@local` MUST launch every session with its home directory set to a
  factory-owned runner home, never the operator's home. The runner home location and the default
  model MUST come from one factory configuration file in the factory's own data directory; a
  missing runner home setting refuses the launch with `RUNNER_HOME_UNSET` before any session
  starts, and the order ends `failed`.
- **FR-008a**: The verification adapter (spec 006) MUST run the sealed verify commands with the same
  factory-owned runner home as `HOME`, not the operator's: a verify command runs code the agent
  wrote, so it is the first place a credential lookup through `HOME` would happen. This amends the
  `local_git` environment recorded in 006 (research R5, "Real `HOME` for commands").
- **FR-009**: The runner home MUST hold Claude's authentication and nothing the factory did not put
  there. `runner setup [--model <name>]` MUST create the runner home (default `<data dir>/runner-home`)
  with owner-only permissions, write missing configuration keys only (`--model` sets the default
  model), write a git configuration there holding only the operator's name and email, and check
  that Claude can authenticate from it with a real call. Claude's login for runs lives in the runner
  home as its own credentials file, created by one interactive sign-in under the runner home that
  `runner setup` prints but never starts itself (on macOS a login cannot be saved to the keychain under
  another home, research R3). Outcomes: created and authenticated → exit 0; already exists and
  authenticates → exit 0, nothing changed; authentication fails → `RUNNER_AUTH_MISSING`, exit 2,
  with the sign-in step to run; no answer for another reason → `RUNNER_PROBE_FAILED`, exit 2; the home contains an FR-010 location → `RUNNER_HOME_UNSAFE`, exit 2,
  naming the location.
- **FR-010**: Before each launch, the runner MUST refuse with `RUNNER_HOME_UNSAFE` if the runner
  home contains any of: `.ssh`, `.config/gh`, `.git-credentials`, `.netrc`, `.aws`,
  `.config/gcloud`, `.azure`, `.kube`, `.docker/config.json`, `.npmrc`, `.pypirc`. The order then
  ends `failed` through the normal launch-failure path.
- **FR-011**: Each launch MUST pass a settings file the factory writes into the order's own (amended: A-006)
  directory (outside the worktree). It MUST allow file edits only inside the
  checkout, deny every `sf` command, `git push` and the tools with which a session starts itself again
  later (`CronCreate`, `Monitor`, `ScheduleWakeup`), and its
  content MUST be a fixed factory constant. Every launch MUST also set the factory's runner marker
  variable in the session environment. At collect, the runner MUST report in its outputs whether the
  file is still present with exactly the constant's SHA-256; a missing file counts as changed.
- **FR-012**: Verification MUST record a `settings` check for every order launched under this
  feature: `pass` when the settings file is unchanged, `fail` with reason `SETTINGS_CHANGED`
  otherwise. A `fail` makes the order `partial`, as for any other failing check (006). This feature
  owns the `settings` check kind; spec 008 references it and does not define it again.

**Transcript capture (layer 007-3)**

- **FR-013**: Before removing a session, teardown MUST save every transcript file Claude wrote for
  the order's session id (the main transcript and any subagent transcripts of the same session)
  into the order's artefacts, once each, with its SHA-256 and byte size recorded as a write-once
  artefact row. Saved files MUST have owner-only permissions.
- **FR-014**: If any save fails, teardown MUST be refused with `TRANSCRIPT_NOT_SAVED`, MUST remove
  nothing, and MUST succeed on retry once the cause is fixed.
- **FR-015**: A transcript path that is a symlink or not a regular file MUST NOT be followed or
  copied; teardown MUST save the safe files and record one `usage_missing` event with reason
  `TRANSCRIPT_UNSAFE` per unsafe path. A session with no transcript at all MUST record one
  `usage_missing` event with reason `TRANSCRIPT_ABSENT`. In both cases teardown proceeds.
- **FR-016**: Saved transcripts are untrusted runner output: no command, event, result or exception
  text may contain their content.

**Weekly report (layer 007-1)**

- **FR-017**: `report week` MUST print, for the current ISO week (Monday 00:00 local time to now)
  and the last full ISO week: orders created, dispatched, `delivered`, `partial`, `failed` and
  `cancelled`; the last full week's dispatches against the target of 3; and the kill rule as
  `not yet evaluable` (fewer than 4 full weeks since the first dispatch), `tripped` (0 dispatches in
  each of the last 4 full weeks) or `ok`. An event at exactly Monday 00:00 belongs to the week that
  starts then.
- **FR-018**: `report week` MUST list each order dispatched in the two weeks with its count of tool
  calls the runner's permission settings denied, read from that order's saved transcripts: a number
  (including `0`) when every saved transcript could be read, `unknown` when any saved transcript
  could not be read as one, and `n/a` when the order has no saved transcript. Only the count is
  printed, never call contents. It MUST also print the number of orders that are `delivered`,
  `partial`, `failed` or `cancelled` and not yet torn down.

**Store**

- **FR-019**: The store MUST move to the next schema version (3, since spec 006 made it 2), adding
  the artefact rows of FR-013 and admitting the `settings` check kind of FR-012, by a migration that
  upgrades a version-2 store in place, is idempotent, and keeps every existing row and immutability
  trigger.

**Governance**

- **FR-020**: A constitution amendment MUST merge as the first layer of this feature's stack, before
  the layer that adds the entry point. It MUST: change Additional Constraints from "the gateway is
  the sole driving adapter in v1" to "the `sf` command and, later, the gateway are the driving
  adapters" and "Orders are placed from Claude Code only" to "Orders are placed by Angel from
  Claude Code or his own terminal"; change principle VI from "written only by the gateway" to "written only through the
  factory's driving adapters (`sf`, later the gateway)"; state in principle II that a dispatch
  command gated by a Claude Code `ask` rule, or by a typed confirmation in an interactive terminal,
  is a prompted dispatch; and bump the version as the
  Governance section requires (MAJOR, since principles II and VI are redefined). The plan MUST
  replace spec 001's recorded deviation from II and VI with the remaining one (a session with broad
  shell access that imports the core directly, or a runner session that defeats every runner marker
  through a wrapped command, or a rule source the check does not read), with the exit condition: the gateway
  feature records `operator_prompt` only from its own prompted tool and keeps the core unreachable
  otherwise.

### Key Entities

- **Command**: one `sf` invocation; maps to exactly one core operation sequence; prints fixed fields.
- **Runner home**: a factory-owned directory used as the session's home; holds only Claude's
  authentication.
- **Order settings file**: the factory-written permission settings for one order, with its launch
  hash.
- **Artefact**: a write-once file saved under an order (here: a transcript), with kind, path,
  SHA-256 and size.
- **Weekly report**: counts derived from the event log and saved transcripts; stores nothing.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: From a Claude Code session, Angel takes a pre-written brief from nothing to a
  `running` order with 3 commands and 1 prompt answer; the median time from an order's `created`
  event to its dispatch event is under 2 minutes over the first 4 weeks (the exploration's overhead
  measure).
- **SC-002**: In the test suite, a dispatch attempted with a runner marker present is refused in
  100% of cases with 0 status changes; over the first 4 weeks, 0 dispatch events carry a runner
  context or a source other than `operator_prompt` or `operator_terminal`, and a dispatch attempted
  without a marker and without an interactive terminal is refused in 100% of test cases.
- **SC-003**: In the acceptance run, a probe executed inside a factory run finds 0 of the FR-010
  credential locations through `HOME` or the environment; its absolute-path read of the operator's
  home is recorded as the known residual.
- **SC-004**: 100% of orders that reached `delivered`, `partial`, `failed` or `cancelled` and were
  seen by `order status` afterwards have a saved transcript or a `usage_missing` event, and 0
  sessions are removed while a regular transcript file of theirs is unsaved.
- **SC-005**: For a seeded 5-week event log, every number in `report week` equals a hand count.
- **SC-006**: The first real order through `sf` in the home repository is dispatched within 7 days
  of this feature merging.

## Assumptions

- Claude Code can authenticate when its home directory is the runner home: **retired by research R3
  (PASS on the operator Mac, 2026-12-15)**. The runner home holds Claude's own credentials file from
  one interactive sign-in under it; a keychain login and a long-lived setup token do not work there
  and are not used.
- Claude Code sets a session marker variable in the environment of the commands it runs, which FR-004
  reads [unverified]; the plan's spike confirms its name and that a runner session launched by the
  factory also carries the factory's own marker. If Claude Code sets no reliable marker, every
  dispatch takes the terminal-confirmation path, in a separate terminal because commands Claude
  Code runs have no interactive input, and `operator_prompt` is not recorded until the gateway
  exists. SC-001 then reads: 2 commands in Claude Code plus 1 typed confirmation in a terminal.
- A permission denial is recognisable in a saved transcript [unverified]; the plan's spike records
  how one appears, and FR-018's `unknown` covers a transcript that does not match.
- Claude Code honours an explicit `ask` rule in every mode and denies it in headless and `dontAsk`
  sessions, as its permissions documentation states (checked 2026-12-15); the acceptance run
  confirms it once on Angel's machine.
- Transcript files for a session live under the runner home in Claude's per-project directory, as
  `_last_activity` in `runners/claude_local_control.py` already assumes; subagent transcripts of the
  same session are written beside it [unverified].
- A transcript written after the save and before removal is an accepted loss.
- The home repository (D24) is named by Angel before the acceptance run; nothing in this feature
  depends on which one it is.

## Out of Scope

- Pushing, opening PRs, `landed`, rescues, wait split and factory share (spec 009).
- Retired: the `scope` check kind for protected paths and deleted tests is built by spec 008. (amended: contracts A-009)
- The advisory Stop hook (spec 010).
- Parsing transcripts for tokens, cost, turns or compactions (spec 009-3 and later).
- The gateway, MCP tools, OAuth and a background watcher (D5 and P1, deferred).
- Sandbox placement and URL sources for `--from` (D20 trigger).
- The `/order` Claude Code skill: it belongs in the thin marketplace plugin (D1) and follows once
  these commands are stable.
- Report and plan orders without verify commands, and repositories without a test command (D23).
