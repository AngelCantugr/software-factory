# Feature Specification: Claude Local Runner (`claude@local`)

**Feature Branch**: `004-claude-local-runner`

**Created**: 2026-12-03

**Status**: Draft

**Input**: User description: "The first real runner adapter for the order core: `claude@local` launches
Claude Code on this machine for a sealed, approved order, stores a handle that can be looked up
again, and never stores or returns runner error text. Includes spike S4 (what `claude --bg` and
`claude -p` expose) and folds in GitHub issue #16 as its acceptance test." Source:
`docs/explorations/2026-12-01-initial-exploration/` (05 runners, 07 first version, 08 risks R6 and R10,
spike S4), `specs/001-order-core/spec.md`, `specs/003-order-workflow-integration/spec.md`, issue #16.

## User Scenarios & Testing *(mandatory)*

The primary user is Angel, who approves an order (until the gateway exists, through tests and the acceptance task,
001 FR-018) and expects a real Claude Code session to start working on it, on his machine, without his
own checkout being touched. Until Observation ships, a real session is stopped by hand with
`claude stop <handle>`; the core's cancel only records the cancellation (001 FR-017). A second user is the
order core, which calls the runner only through the `Runner` interface (`launch`, `lookup`) and must
not change. Until now only a fake runner (`tests/fakes/runner.py`) exists; this feature adds the first
real one and proves the launch path (sealed order, approval, one launch, handle stored, crash
recovery) against it. Observing a run, cancelling it, enforcing a timeout and evaluating its result
are later features (Observation and Verification stations); this feature stops at "started, and
findable again".

### User Story 1 - Prove what the local CLI exposes before building on it (Priority: P1)

Before any adapter code, the spike (S4) records, as a checked-in file, what `claude -p` and
`claude --bg` actually offer: whether a session id can be chosen by the caller, how a started
background session is listed and found again, what permission mode and spend cap can be set, and what
happens on a trivial launch, a second launch with the same id, a launch from a missing directory, and
a stop.

**Why this priority**: Constitution VIII (prove before building) and R3/R6/R10 of the exploration.
Whether `lookup` can be exact (find by a name or id derived from the order id) or only heuristic
decides the design of everything below.

**Independent Test**: Read `specs/004-claude-local-runner/s4-findings.md`; each claim cites the exact
command run and the output keys observed, and each unanswered question is marked `[unverified]`.

**Acceptance Scenarios**:

1. **Given** the installed Claude Code CLI, **When** the spike runs a trivial background session with a
   caller-chosen id, **Then** the findings file states the exact flags used, the id reported back, and
   the keys that `claude agents --json --all` returns for that session.
2. **Given** a session already started under id X, **When** the spike starts another with id X,
   **Then** the findings file records whether the CLI refuses it, reuses it or starts a copy.
3. **Given** the spike, **When** it finishes, **Then** the findings file also answers: where and how
   the CLI reports a session's spend; whether `claude agents --json --all` keeps finished, stopped and
   post-reboot sessions and for how long; and which user, project and repository settings, hooks and
   MCP configuration apply to `-p` and `--bg` sessions and whether they can be excluded. If any answer
   is `[unverified]` or negative, this spec is amended before the plan is written.
4. **Given** the spike's results, **When** PR 2 begins, **Then** the plan cites the findings file for
   every CLI behaviour it relies on, and none is `[unverified]` without a decision rule in the plan.

---

### User Story 2 - An approved order starts exactly one real Claude Code session (Priority: P1)

Angel approves a sealed order whose runner id is `claude@local`. The core consumes the approval and
calls the runner once. The runner prepares an isolated checkout of the order's repository at the
sealed base SHA on the branch `factory/<order-id>`, starts Claude Code there with the sealed brief and
the sealed model, and returns a handle. The core stores the handle and the order is `running`.

**Why this priority**: This is the whole point of the runner: a sealed order becomes real work. Without
it nothing else in the first version has anything to observe.

**Independent Test**: With a throwaway local git repository and a harmless brief, seal and dispatch an
order using the real runner; verify that exactly one session exists for the order id, its working
directory is a checkout at the base SHA on `factory/<order-id>` outside the source repository's own
working tree, and `get_order` shows `running` with the handle.

**Acceptance Scenarios**:

1. **Given** a sealed order with runner id `claude@local`, a 40-hex base SHA present in a local
   repository, and an approval for its hash, **When** dispatch is called, **Then** exactly one Claude
   Code session is started, the order is `running`, and its stored handle equals the session id the
   runner returned.
2. **Given** the order above, **When** the session starts, **Then** its working directory is a git
   checkout whose HEAD is the base SHA with branch `factory/<order-id>` checked out, under a
   directory the factory owns, and the source repository's working tree and current branch are
   byte-for-byte unchanged.
3. **Given** the sealed launch description names model M, **When** the session starts, **Then** it
   runs with model M and with the sealed brief as its prompt, and nothing else from the operator's
   environment (for example a different `ANTHROPIC_MODEL`) changes either.
4. **Given** a second dispatch call for the same order and approval, **When** it is made, **Then** the
   core refuses it (`ALREADY_DISPATCHED`) and no second session exists, as with the fake runner.
5. **Given** a base SHA that does not exist in the repository, **When** dispatch is called, **Then** no
   session is started, the core records `launch_outcome_unknown` (the runner's failure is an unknown
   outcome to the core), and no repository path or git message appears in the order. Once the core's launch grace has passed
   (crash and failure tests advance an injected clock past it, as 003 FR-003 does), resolve gives
   `failed` with `LAUNCH_NOT_FOUND`, the stand-in recorded 0 session starts, and no checkout exists.

---

### User Story 3 - A crash between launch and commit finds the session, not a second one (Priority: P1)

The process dies after the runner started the session but before the core stored the handle. After
restart the operator resolves the order. The runner's `lookup` finds the existing session for that
order id; the order becomes `running` with that handle. If no such session exists, the order becomes
`failed` (`LAUNCH_NOT_FOUND`). `lookup` never starts anything.

**Why this priority**: The no-double-launch guarantee (constitution I and II) is the reason `lookup`
exists; a real runner that cannot be found again would make a crash either lose work or spend twice.

**Independent Test**: Start a real session through the runner, simulate the lost commit (kill the
process between launch and store), restart and advance an injected clock past the core's launch grace (a resolve inside it is inconclusive, 001 FR-010), call resolve; the order is `running` with the same handle
and `claude agents --json --all` still shows exactly one session for the order id.

**Acceptance Scenarios**:

1. **Given** a session started for order O and an order stuck in `launching`, **When** resolve is
   called, **Then** the runner's `lookup(O)` returns the id of that session, the order becomes
   `running` with that handle, and the session count for O is still 1.
2. **Given** an order in `launching` for which no session was ever started, **When** resolve is
   called, **Then** `lookup` returns `None` and the order becomes `failed` with `LAUNCH_NOT_FOUND`.
3. **Given** the session listing is unavailable (the CLI errors, hangs past its timeout or returns
   output that is not valid JSON), **When** resolve is called, **Then** the lookup counts as
   inconclusive: the order stays `launching`, a `resolution_inconclusive` event is recorded, and no
   output of the CLI appears in the order.
4. **Given** two sessions that both claim order O (a copy started by hand), **When** `lookup` runs,
   **Then** it treats the result as inconclusive rather than choosing one; the operator's remedy is to
   stop the extra session by hand, then resolve again.
5. **Given** a `late_handle` commit (the race is forged through the store, as 003 FR-008b does, because
   the core refuses to cancel a `launching` order), **When**
   the runner's handle is stored, **Then** the order keeps its status, the handle is stored, and the
   event records the earlier handle as 001 specifies. The real session is still running; until
   Observation ships the operator stops it by hand (`claude stop <handle>`).

---

### User Story 4 - A runner failure never leaks its own text (Priority: P1)

Whatever goes wrong while launching or looking up (the CLI is not installed, not logged in, the
repository path is wrong, the worktree cannot be created, the session fails at start), the order
records only the core's fixed reason codes. No stderr, stdout, path, token, or exception message from
the runner reaches the order's status, events, responses, logs the model can read, or any return
value.

**Why this priority**: Constitution V (runner output is untrusted) and the issue #16 requirement
"runner error text is never stored or returned". A real CLI produces far more, and far more
sensitive, error text than the fake.

**Independent Test**: Provoke each failure with a canary string planted in the failing component's
error output (for example a fake `claude` executable on the path that prints `CANARY-SECRET` and exits
1); after dispatch, scan the whole store directory, the export, and the returned values for the
canary; it appears nowhere.

**Acceptance Scenarios**:

1. **Given** a `claude` executable that prints `CANARY-SECRET` to stderr and exits 1, **When** dispatch
   is called, **Then** the call raises `LAUNCH_OUTCOME_UNKNOWN` and the string `CANARY-SECRET` appears
   in no file of the store, no event, and no exception message or chain (`__cause__`, `__context__`).
2. **Given** a `claude` executable that is missing from the path, **When** dispatch is called, **Then**
   the result is the same fixed reason code and the missing-executable path is stored nowhere.
3. **Given** a lookup failure with a canary in the output, **When** resolve is called, **Then** the
   order records `resolution_inconclusive` and the canary is nowhere in the store.

---

### User Story 5 - A run is contained, by what was sealed (Priority: P1)

The session starts with a bounded environment and the limits that were sealed: only an allowlist of
environment variables reaches it, its permission mode is the sealed value, and its
working area is a directory the factory owns. A model that is told to do something else in the brief
cannot widen any of these, because they come from the launch description, not from the brief.

**Why this priority**: R6 (local runners run with Angel's full permissions) and
constitution V (environment allowlist is a MUST). It ships in the same pull request layer as User
Story 2: no real session may start without it.

**Independent Test**: Launch through the stand-in executable (FR-012) with a polluted environment and
read back its recorded argv and environment: only allowlisted variables and the sealed mode. The
S4 findings (not a paid run) establish that the real CLI honours the mode.

**Acceptance Scenarios**:

1. **Given** the operator's environment holds `AWS_SECRET_ACCESS_KEY`, `GITHUB_TOKEN` and
   `OPENAI_API_KEY`, **When** the session starts, **Then** its environment contains only the
   allowlisted variables (at least `PATH` and `HOME`, and whatever S4 records the CLI needs to stay
   logged in) and none of the three. Whether `ANTHROPIC_API_KEY` is allowlisted follows S4's finding
   on how the CLI authenticates; the plan states it and a test asserts it both ways.
2. **Given** a launch description that sets a permission mode P, **When** the session starts, **Then**
   it runs with mode P and no spend cap is passed (S4 row 37: `--bg` does not enforce one, and orders
   may run full development cycles); a launch description with a permission mode outside the allowed
   set is refused at launch (the core records an unknown outcome and no session starts; resolve then
   gives `failed` with `LAUNCH_NOT_FOUND`, 0 starts, no checkout).
3. **Given** a launch description that names a permission mode `bypassPermissions`, **When**
   dispatch is called, **Then** it is refused at launch the same way (same end state), since bypass is
   not permitted for `claude@local` in this feature.

---

### User Story 6 - One acceptance test proves the real launch path on demand (Priority: P2)

The acceptance test of issue #16 runs the whole launch path against the real `claude@local` runner on
a real SQLite store (`factory.db`, WAL, `synchronous=FULL`): create, approve, seal and dispatch; one
launch; handle stored; lookup after a simulated crash; `late_handle`; no runner error text stored. It
is run on demand by Angel, not by the default suite, because it takes minutes and costs money. It is
a paid real dispatch performed without a prompt answered for that exact order, so it extends the
deviation from constitution II that 001 FR-018 recorded for a fake runner; the plan MUST justify the
extension (a model with Bash can already run `claude` directly, R5) and the
mitigation below.

**Why this priority**: It is issue #16's "done when", and the only proof that the fake and the real
runner behave the same at the core's boundary. P2 because the story-by-story tests above already cover
each behaviour with a cheap stand-in executable.

**Independent Test**: `task acceptance:claude-local` (name per plan) with the opt-in set runs the test
and exits 0; the same command without the opt-in prints that it did nothing and why, exits 0, and
starts no session; the default `uv run pytest -q` never collects it.

**Acceptance Scenarios**:

1. **Given** the opt-in is set, Angel has answered the task's interactive confirmation (which names the
   model and says the run is paid), and the Claude Code CLI is logged in, **When** the acceptance task
   runs, **Then** it drives the six steps above against the real CLI, passes, and the task wrapper
   (not the test) appends one line to `specs/004-claude-local-runner/acceptance-runs.md` with the
   date, the CLI version, the token usage read from the session transcript, the duration, and pass or fail from the exit
   code.
2. **Given** the opt-in is set but no confirmation is given (no terminal, or answered no), **When** the
   task runs, **Then** no session starts, it exits non-zero, and no line is appended.
3. **Given** the opt-in is not set, **When** `uv run pytest -q` runs, **Then** the acceptance test is
   neither collected nor skipped (no skipped test in the baseline, constitution VII) and no session
   starts.
4. **Given** the run has finished and torn down, **When** the token usage cannot be read from the
   session transcript, **Then** the run fails rather than recording an empty figure.

---

### Edge Cases

- Launch description missing `model`: already refused at seal with `MISSING_FIELD` (001); unchanged.
- Launch description with an unknown key or a value of the wrong type in `args` (for example an
  unknown key or an unknown permission mode): sealing is unaffected (the core
  does not know runner args); launch refuses it as an unknown outcome and starts no session. Moving
  this validation to seal time, so Angel never approves a launch that is certain to be refused, is out
  of scope here and noted for the plan.
- `claude` executable not found, not executable, or not logged in: unknown outcome, fixed reason code;
  nothing started (no half-created worktree is left behind).
- The factory-owned directory for this order already exists (a previous launch for the same order id
  got as far as creating it): the runner reuses it only if it is a checkout at the same base SHA on
  the same branch, otherwise it treats the launch as an unknown outcome and touches nothing.
- Two orders for the same repository at the same time: each gets its own checkout; neither blocks the
  other, and neither sees the other's branch.
- Order id that is not a safe path component or session id: the core generates ids, so this cannot
  occur; if `lookup` or `launch` is handed one anyway, it refuses with an unknown outcome and touches
  nothing on disk.
- `lookup` for an order id with no checkout directory and no session: returns `None` (not an error).
- The machine is rebooted between launch and resolve: the session is gone but its record may remain;
  `lookup` still returns its handle (the order was launched once); whether the session is alive is an
  Observation concern, out of scope here.
- The CLI times out on launch, so the session may or may not have started: the runner leaves the
  checkout in place (deleting it could remove the directory under a live session) and the failure is
  an unknown outcome; only failures certain to precede any start remove what was created. If `lookup` later finds nothing and
  the order ends `failed`, the leftover checkout and branch are removed by hand (cleanup automation
  is out of scope; the plan names the directory).
- Sealed `repo` that is not an absolute local path to a git repository: refused at launch, same end
  state as the bad base SHA.
- Repository is a network path or a submodule-heavy repository: out of scope (see Assumptions).

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: A spike MUST run before any adapter code and MUST write
  `specs/004-claude-local-runner/s4-findings.md` recording, with the exact command and observed output
  keys: how to start a background session with a caller-chosen id; the keys
  `claude agents --json --all` returns; what happens when the same id is started twice; what
  `--max-budget-usd` and `--permission-mode` do in `--print` and `--bg` modes; and how a session is
  stopped. It MUST also answer the three questions of User Story 1 scenario 3 (spend reporting,
  listing retention, settings and hook inheritance). A claim not run is marked `[unverified]`.
- **FR-002**: The system MUST provide a runner registered under the id `claude@local` that implements
  the existing `Runner` interface (`launch(order_id, launch_description) -> handle` and
  `lookup(order_id) -> handle | None`) with no change to the order core's branching: the core MUST NOT
  test the runner id or kind anywhere.
- **FR-003**: `launch` MUST start exactly one Claude Code session for the order and return its session
  id as the handle (a non-empty string). Calling `launch` a second time for an order that already has
  a session MUST NOT start another; it returns the existing session's handle.
- **FR-004**: `launch` MUST prepare, under a directory the factory owns, an isolated git worktree of the
  sealed repository (an absolute local path to a git repository; anything else is refused) at the
  sealed base SHA with the sealed target branch checked out (it MUST equal `factory/<order-id>`; any other value is refused at launch), and MUST run the
  session with that worktree as its working directory. The factory-owned root sits outside the store
  directory, with mode 0700. The source repository's working tree, index and HEAD MUST be unchanged
  afterwards, and its branch list MUST differ only by the added `factory/<order-id>`.
- **FR-005**: The session MUST be started with the sealed brief as its prompt and the sealed model as
  its model. The brief, repository and base SHA reach the runner only inside the sealed launch
  description's `args`, so the request hash covers them and there is no second copy to differ from the
  approved one; they are never taken from the process environment, the operator's settings, or any
  value the runner read from the repository. `Runner` and the core are unchanged. The runner has no other copy to compare against; the only
  `args` it can receive are the sealed ones.
- **FR-006**: The session MUST be started with the CLI's user, project and local settings and MCP
  configuration excluded (exact flags recorded by the spike); if that cannot be achieved the launch is
  refused. This requirement ships in the same pull request layer as FR-003 and FR-004. The session
  MUST start with an environment containing only an allowlisted set of
  variables, defined in one place and listed in the plan; every other variable of the factory's own
  process MUST be absent. The factory runs no supervisor process of its own (the CLI's `--bg` owns the session);
  if the plan adds one, it MUST be launched with `-I -P` (constitution V).
- **FR-007**: The session MUST run with the permission mode taken from the sealed launch description's (amended: A-001)
  `args`. A permission mode of `bypassPermissions`, or any value outside the set the plan allows, MUST be
  refused at launch. No per-order spend cap is sealed, passed or enforced: orders may run full
  development cycles, and cost is bounded by the context an order carries, by limits chosen per flow,
  and by a model and effort policy, all of which are follow-up work (FR-015). Refused at launch means:
  no session and no checkout is created, the source repository's `git branch --list` is unchanged, and
  the core sees an exception (its unknown-outcome path); the order then reaches `failed` with
  `LAUNCH_NOT_FOUND` through resolve after the launch grace.
- **FR-008**: `lookup(order_id)` MUST return the handle of the session started for that order id if
  exactly one exists, `None` if none exists, and MUST raise (the core's inconclusive path) if the
  session listing cannot be read within its timeout, is not valid, or lists more than one session for
  the order id. `lookup` MUST NOT start, stop, resume or modify any session or checkout.
- **FR-009**: The runner MUST NOT copy any text produced by the CLI, git, or the operating system
  (stdout, stderr, exit message, path, exception message) into a return value, a raised exception's
  message or chain, a log the model can read, or any store file. Failures surface only as a bare
  exception carrying no runner text; the core maps it to its fixed reason codes.
- **FR-010**: Every external command the runner runs (the CLI, git) MUST have an enforced timeout, run
  without a shell, and receive arguments as a list; a timeout is a failure under FR-009.
- **FR-011**: The runner MUST only touch paths inside the factory-owned directory and the sealed
  repository's git metadata; it MUST refuse an order id that is not a safe single path component, and
  MUST NOT follow a symlink when creating or reusing a checkout directory.
- **FR-012**: The default test suite (`uv run pytest -q`) MUST cover FR-003 to FR-011 with a stand-in
  `claude` executable (a script that records how it was invoked and its environment, and can be told to
  fail, hang or print a canary), starting no real session and spending nothing.
- **FR-013**: The acceptance task MUST ask Angel for an interactive confirmation that names the model and
  states that the run is a paid real session before it starts any session, and MUST refuse to run
  without one. The acceptance test MUST then drive create, approve, seal, dispatch, lookup after a
  simulated crash, `late_handle`, and the canary check against the real CLI on a real `factory.db`. It
  MUST run only when an explicit opt-in is set, MUST be excluded from the default collection (not
  skipped), and MUST fail rather than pass when the CLI is missing or not logged in under the opt-in.
  Teardown is part of the test: it MUST stop every session it started with the stop method S4 records,
  assert 0 sessions remain for its order ids, and remove its worktrees; a teardown failure fails the run.
- **FR-014**: The task wrapper, after pytest actually ran against the real CLI, MUST append one line to
  `specs/004-claude-local-runner/acceptance-runs.md`: date, CLI version, token usage, duration, and
  pass or fail. A declined confirmation or a missing opt-in runs no pytest and writes no line. The file is the checked-in gate for issue #16.
- **FR-015**: Issue #16 MUST be closed by this feature's final pull request, and the follow-ups it
  cannot cover MUST each have a GitHub issue linked from that pull request: Codex, pi and Kimi
  harness runners, the sandbox placement, cloud runners, validating runner args at seal time, per-flow
  turn and time limits, and a model and effort escalation policy.

### Key Entities

- **Runner `claude@local`**: an agent (Claude Code) at a placement (a factory-owned checkout on this
  machine), registered under one id. It has no state of its own beyond what is on disk and in the
  CLI's session listing.
- **Handle**: the id of the Claude Code session started for one order. Stored by the core in the
  order's `response`; looked up again by order id.
- **Order checkout**: the isolated git checkout for one order, at the sealed base SHA on
  `factory/<order-id>`, under the factory-owned directory.
- **Launch args**: the runner-specific part of the sealed launch description: permission mode and any
  further keys the plan names.
- **S4 findings**: the checked-in record of what the CLI does; the plan cites it.
- **Acceptance run record**: one line per run of the real-runner acceptance test.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: In 20 consecutive dispatches of the same approved order against the stand-in executable
  (each in a fresh store, crash simulated in 10 of them), the stand-in records exactly 1 launch per
  order id, and in the 10 crashed ones `resolve` ends `running` with the same handle; zero double
  launches and zero `LAUNCH_NOT_FOUND` for an order that was launched.
- **SC-002**: With a canary in every failing component's output (CLI, git, listing), 0 occurrences of
  the canary across the store directory, its export, every return value and every exception message
  and chain, for each of at least 6 failure cases (missing executable, non-zero exit, hang, bad
  base SHA, invalid listing, two sessions for one order).
- **SC-003**: After a launch the source repository's `git status --porcelain` and `git rev-parse HEAD`
  are identical to their values before it, and its `git branch --list` equals the prior list plus
  exactly `factory/<order-id>`, in every test that launches.
- **SC-004**: The default suite adds the new tests, passes, has 0 skipped and 0 expected-to-fail
  tests, and adds under 30 seconds of wall-clock time on the 4-core cloud environment 003 uses as its reference.
- **SC-005**: One on-demand acceptance run against the real CLI passes, with 0 sessions left after (amended: A-002)
  teardown and a line appended to `acceptance-runs.md` recording the token usage read from the session
  transcript; issue #16 is closed by the final pull request.
- **SC-006**: Before PR 2 begins, `s4-findings.md` exists and every S4 row the plan relies on is
  either verified or resolved by a decision rule in `plan.md`; any outcome outside those rules amends
  this spec first. (Amended 2026-12-04: the plan was written on partial findings, with the live spike
  gated before PR 2.)

## Assumptions

- Single operator, single machine, macOS or Linux, a local git repository on local disk; network
  filesystems and submodule-heavy repositories are not supported and not tested.
- The installed Claude Code CLI offers the flags the exploration and `claude --help` show
  (`-p`, `--bg`, `--session-id`, `-n/--name`, `--permission-mode`, `--max-budget-usd`,
  `claude agents --json --all`, `claude stop`); the spike confirms them. Where the spike shows a
  flag does not behave as assumed, the plan adapts and the spec is amended, not silently worked around.
- `launch` receives only `order_id` and the sealed launch description. The sealed brief, repository,
  base SHA and target branch therefore travel inside the launch description's `args` (FR-005); the
  caller that builds the order (the tests and, later, the gateway) fills them from the same values
  it seals, and the request hash covers `args`. `Runner` and the core are unchanged.
- Claude Code authentication for the local runner is whatever the operator's CLI is already logged in
  with; the factory stores no credentials and never writes them to the store. How the allowlisted
  environment provides them is decided in the plan.
- The acceptance test runs on demand on Angel's machine (spend and login are his), not in CI; a CI
  run is a later decision.
- No spend cap is applied to any order: S4 row 37 shows `--bg` ignores `--max-budget-usd`, and orders
  are meant to do real work. The acceptance run uses a small model and a tiny brief, and its token
  usage is recorded, not limited.
- A branch push or pull request is not part of launching: the session may commit on its checkout's
  branch, and anything beyond that is Delivery.
- Out of scope: polling, status, cancel, timeout enforcement and result collection (Observation, the
  `poll`, `cancel` and `collect` operations of the runner port in exploration 05), deliverable
  evaluation, the gateway and OAuth, the sandbox placement `claude@sbx:claude-daily`, cloud runners,
  Codex, pi and Kimi harnesses, SDK-built agents, insights capture, routing, running on CI, and fixing
  defects found in the order core (reported as findings, fixed in their own feature).
