# Feature Specification: Order Workflow Integration Tests

**Feature Branch**: `003-order-workflow-integration`

**Created**: 2026-12-02

**Status**: Draft

**Input**: User description: "Order workflow integration tests (fake runner, real SQLite): prove the
whole order workflow, as the operator experiences it, on a real database file, with real processes
killed and restarted, before real runners are added." Related: GitHub issue #16 (the later
acceptance test against real runners), `specs/001-order-core/spec.md`,
`specs/002-factory-database/spec.md`.

## User Scenarios & Testing *(mandatory)*

The primary user is Angel, who runs the suite before relying on a change to the order core or its
store. A second user is a coding agent that later adds a real runner and needs a harness it can
trust. This feature adds tests and test support only. It changes no behaviour of the order core
or the store; where a journey finds a defect, the defect is reported as a finding and fixed in its
own feature. A journey that finds a defect is never merged red, skipped or marked expected-to-fail
(constitution VII): the pull request layer holding it waits until the fix lands, and other layers
merge on their own.

Specs 001 and 002 already ship unit, contract and fault-injection tests, one behaviour at a time,
each on a store built fresh for that test. Those are not repeated here. This feature adds
**journeys**: long sequences through the public operations of the order core (create, update
draft, seal, dispatch, resolve, cancel, read, list) and the store's questions and export, in which
state must survive across closing and reopening the store, across killed processes, and across
processes working at the same time. Everything is real except the runner: the database is an
actual file on local disk with its normal durability settings, and the only stand-in is the fake
runner that records every launch and lookup.

### User Story 1 - A realistic order book moves through the whole lifecycle (Priority: P1)

Six orders across three repos are created and driven by their operators to different ends: one
cancelled while sealed, one cancelled while running, two running, one failed on resolve, and one
left as a draft. The store is closed and reopened between every step. At the end the book is
audited.

**Why this priority**: This is the operator's actual experience. If it does not hold, nothing a
runner does later can be trusted.

| Order | Repo | Path taken | Ends |
|---|---|---|---|
| O1 | repo-a | create, update draft | `draft` |
| O2 | repo-a | create, seal, cancel | `cancelled` |
| O3 | repo-a | create, seal, dispatch (launch returns a handle), cancel | `cancelled` |
| O4 | repo-b | create, seal, dispatch with no approval (`APPROVAL_REQUIRED`, one `dispatch_refused` event), dispatch with a valid approval (handle returned) | `running` |
| O5 | repo-b | create, seal, dispatch (fake runner raises an error carrying a marker string, dispatch returns `LAUNCH_OUTCOME_UNKNOWN`), resolve (lookup finds a handle) | `running` |
| O6 | repo-c | as O5, but resolve finds nothing (`LAUNCH_NOT_FOUND`) | `failed` |

Expected listings: repo-a 3, repo-b 2, repo-c 1; by status `draft` 1, `cancelled` 2, `running` 2,
`failed` 1; `list_orders` for a repo with no orders is empty.

**Independent Test**: Run the journey on an empty store; the audit (FR-007) passes and each order
ends in its expected status.

**Acceptance Scenarios**:

1. **Given** an empty store, **When** six orders in three repos are driven as above with the store
   reopened before every operation, **Then** each order ends in its expected status, and the book
   listed by status and by repo matches.
2. **Given** that finished book, **When** each order's events are read, **Then** they replay
   cleanly against the lifecycle table: every event's from-status equals the previous event's
   to-status, starting from creation.
3. **Given** the same journey, **When** it is run a second time on a second empty store in the same
   test session, **Then** it ends with the same statuses and event type sequences (ids and times
   may differ).

---

### User Story 2 - A killed process never leaves a half-finished order (Priority: P1)

A child process is started for each of the three dispatch crash points of 001 FR-021 and for the
seal and cancel writes, and is killed at that point. A fresh process then opens the same store
file and carries on as the operator would: it reads the order, resolves it, and audits the book.

**Why this priority**: Constitution I and II depend on at-most-once launch even after a crash;
specs 001 and 002 prove it point by point, this proves it as a recovery journey.

**Independent Test**: For each crash point in the table of FR-003, kill, reopen in a new process,
continue as the operator would, and check the end state and the fake runner's log.

**Acceptance Scenarios**:

1. **Given** a sealed order whose dispatch process is killed before the store commit, **When** a
   fresh process opens the store, **Then** the order is `sealed`, has no approval and no launch;
   the survivor's dispatch then succeeds with exactly 1 launch in total.
2. **Given** a dispatch killed after the commit and before the runner call (0 launches so far) or
   after the runner call and before the handle is stored (1 launch so far), **When** a fresh
   process resolves the order and the runner's lookup finds a handle, **Then** the order is
   `running`, the total launches stay at 0 and 1 respectively, and the survivor launches nothing.
3. **Given** the same two points, **When** lookup finds nothing, **Then** the order is `failed`
   with reason `LAUNCH_NOT_FOUND`; **When** lookup raises, **Then** the order stays `launching`
   with a `resolution_inconclusive` event and a later resolve can still finish it.
4. **Given** a process killed after a successful commit has returned, **When** the store is
   reopened, **Then** the committed order and its event are both present.
5. **Given** a killed process, **When** the store directory is inspected, **Then** any `-wal` and
   `-shm` files have owner-only permissions (0600) and opening the store appended no event.

---

### User Story 3 - Concurrent operators and processes cannot double-launch or lose work (Priority: P1)

Four worker processes share one store file. In the dispatch swarm each process calls dispatch on
each of 20 sealed orders, each holding a valid approval signal for its hash. In the mixed swarm
(10 rounds) the processes also create, update drafts, seal, cancel and list, while an observer
process reads the whole time.

**Why this priority**: Success measure of the constitution: 0 double dispatches.

**Independent Test**: Run both swarms; the audit passes and the launch counts are as below.

**Acceptance Scenarios**:

1. **Given** 20 sealed orders and 4 processes each dispatching every order, **When** all finish,
   **Then** each of the 20 orders has exactly one `dispatched` event and exactly one launch in the
   runner log, and every other dispatch got `ALREADY_DISPATCHED`.
2. **Given** a cancel and a dispatch of the same sealed order from two processes, **When** both
   finish, **Then** the result is one of three: (a) cancel first: order `cancelled`, dispatch got
   `ORDER_CANCELLED`, 0 launches; (b) cancel while `launching`: cancel got `INVALID_TRANSITION`,
   1 launch; (c) cancel after `running`: both succeeded, order `cancelled`, 1 launch.
3. **Given** the observer reading during the swarms, **When** it lists orders and reads events in
   one read transaction, **Then** each order's status equals the to-status of its last event.
4. **Given** a holder process keeping the store's write lock for 3 seconds and a writer with a
   1-second wait limit, **When** the writer tries to write, **Then** it is refused with
   `STORE_BUSY` and the event count is unchanged.
5. **Given** a process killed while another holds the write lock, **When** the lock is released,
   **Then** the survivors finish, the killed process's write is absent or complete, and the audit
   passes.

---

### User Story 4 - The database file is what the specs say it is (Priority: P2)

The operator, or an outsider with file access, looks at the real file and its surroundings
independently of the order core, and the result matches the specs.

**Why this priority**: The guarantees of 002 are properties of the file as well as of the code, and
only an independent look at the file shows whether they hold on this machine.

**Independent Test**: After a journey, open the file with a plain connection and read the settings
and contents.

**Acceptance Scenarios**:

1. **Given** a store after a journey, **When** inspected from outside, **Then** the store directory
   is mode 0700, the database file is mode 0600, the journal mode is `wal`, and no unexpected file
   sits in the store directory; a connection opened by the store itself reports synchronous
   `FULL`.
2. **Given** an outsider who edits a sealed request, **When** the operator dispatches, **Then**
   dispatch is refused with `HASH_MISMATCH` and the audit reports nothing; **Given** an outsider who
   inserts a `dispatched` event with no approval, **When** the audit runs, **Then** it reports
   exactly the three violations listed in FR-008 for that order id.
3. **Given** a store path that is a symlink, or a database file with group-readable permissions,
   **When** the core opens it, **Then** it is refused with `UNSAFE_STORE_PATH` and nothing is
   written.

---

### User Story 5 - The journeys really catch defects (Priority: P2)

A named list of deliberate defects is swapped in, one at a time, using test-only variants of the
store or core. Each one must make at least one journey fail.

**Why this priority**: A green suite proves nothing if it cannot go red. Constitution VII asks for
gates that are tests, and tests that never fail are decoration.

**Independent Test**: Run the journeys against each variant; every variant is caught.

**Acceptance Scenarios**:

1. **Given** a variant where a commit writes the order change but not its event, **When** the
   journeys run, **Then** at least one fails.
2. **Given** each of the other variants in FR-010, **When** the journeys run, **Then** at least one
   fails per variant, and the failing journey is named in the result.
3. **Given** the unmodified code, **When** the journeys run, **Then** all pass.

---

### User Story 6 - Running it is cheap and leaves nothing behind (Priority: P3)

Angel can run the integration suite on any checkout, repeatedly, and get the same answer without
cleanup.

**Why this priority**: A suite nobody runs protects nothing.

**Independent Test**: Run twice in a row; compare results and the working tree.

**Acceptance Scenarios**:

1. **Given** a clean checkout, **When** the suite is run with the project's normal test command,
   **Then** it passes with no skipped tests.
2. **Given** a passing run, **When** the working tree is checked, **Then** no file in the repository
   is added or changed by the run, and all store files were created under temporary locations.
3. **Given** two runs back to back, **Then** both give the same pass result, and a run with the
   real clock and id source (not the fixed ones used elsewhere) also passes.

---

### Edge Cases

- A journey step is refused (for example, dispatch on a draft): the refusal's reason code is
  asserted, the order and request are unchanged, and the journey continues from there.
- A listing for a repo with no orders returns an empty list; an unknown status filter is refused
  with `INVALID_FILTER`; each is checked inside the journey after other orders exist.
- The fake runner's log is missing at audit time: the audit reports it as a failure, not as zero
  launches (FR-007).
- Two child processes writing in the same second with the real clock: events are ordered by the
  store's sequence number; equal timestamps are allowed.
- Behaviour of a store used after it is closed is not defined by 001 or 002, so it is not tested
  here; it is a candidate for a later spec.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: The suite MUST include a book journey (User Story 1) with six orders across three
  repos ending in the statuses `draft`, `cancelled` (from `sealed`), `cancelled` (from `running`),
  `running`, `running` and `failed`, and MUST close and reopen the store before every operation.
  Every step's refusal, if any, MUST be asserted by reason code, including the dispatch without an
  approval of order O4.
- **FR-002**: After every journey, the suite MUST run the book audit (FR-007) and fail the journey
  if the audit reports anything.
- **FR-003**: The suite MUST include a crash-and-recover journey (User Story 2) where the victim is
  a spawned operating-system process killed at a named point and the survivor is a separate fresh
  process that opens the same file. Expected results:

  | Kill point | End state after reopen | Total launches | Survivor then |
  |---|---|---|---|
  | dispatch, before the commit | `sealed`, no approval | 0 | dispatches: 1 launch, `running` |
  | dispatch, after the commit, before the runner call | `launching`, 1 `dispatched` event | 0 | resolves (below) |
  | dispatch, after the runner call, before the handle is stored | `launching`, 1 `dispatched` event | 1 | resolves (below) |
  | seal, before the commit | `draft`, no `sealed` event | 0 | seals, then dispatches |
  | seal, after the commit | `sealed`, 1 `sealed` event | 0 | dispatches |
  | cancel, before the commit | `sealed` | 0 | cancels |
  | cancel, after the commit | `cancelled`, 1 `cancelled` event | 0 | dispatch gets `ORDER_CANCELLED` |

  The survivor's clock MUST be at least the core's launch grace (default 60 seconds) past the
  victim's in-flight marker, because a marker younger than the grace counts as a live launch. A
  separate row MUST assert the within-grace case: resolve before the grace ends leaves the order
  `launching`, records one `resolution_inconclusive` event, and makes 0 lookups.
  Resolve MUST be run under all three lookup outcomes: found gives `running`; not found gives
  `failed` with `LAUNCH_NOT_FOUND`; error leaves `launching` with a `resolution_inconclusive`
  event, and a later resolve can still finish it. Resolve on an order that is not `launching` MUST
  be refused with `INVALID_TRANSITION`.
- **FR-004**: The suite MUST include a dispatch swarm (User Story 3) of 4 spawned processes and 20
  sealed orders, each process attempting dispatch on every order, and MUST assert that each of the 20
  orders ends with exactly 1 `dispatched` event and exactly 1 launch (20 of 20), and that every
  refused dispatch returned `ALREADY_DISPATCHED`.
- **FR-005**: The suite MUST include a mixed swarm of 10 rounds over the same 4 processes in which
  each process in turn creates an order, updates a draft, seals, dispatches, cancels, resolves and
  lists (resolve is expected to be refused with `INVALID_TRANSITION`, or to leave `launching` with
  `resolution_inconclusive` and 0 lookups while a launch is live), with 3 orders cancelled before dispatch and 3 racing a cancel against a dispatch. It MUST
  assert that each racing pair ends in one of the three outcomes of User Story 3 scenario 2, that
  launches per order are at most 1, and that an observer, reading orders and events from a plain read-only connection inside one
  read transaction, never sees an order's status differ from the to-status of its last event.
- **FR-006**: The suite MUST inspect the store from outside the order core (User Story 4) and
  assert: directory mode 0700, database file mode 0600, any `-wal` and `-shm` file mode 0600,
  journal mode `wal` (stored in the file, read from an outside connection), and that the files in the store directory are a subset of
  `factory.db`, `factory.db-wal` and `factory.db-shm` (the runner log lives in a sibling temporary
  directory, never inside the store directory).
- **FR-006a**: The suite MUST also assert on a connection the store itself opened that the
  connection settings are in force: synchronous `FULL`, foreign keys on, busy timeout equal to the
  configured wait. (These are per-connection settings an outside connection cannot show.)
- **FR-007**: A book audit helper MUST check, for the whole store: each order's status equals the
  to-status of its last event; each order's events replay against the lifecycle table (check name `replay`: the `created` event starts the
  history, and every later event is a row of the table, except the event-only types
  `draft_updated` (draft to draft), `dispatch_refused`, `launch_outcome_unknown`,
  `resolution_inconclusive` and `late_handle`, which keep the status; `launching` is an allowed end
  state); launches per order in the runner log are at most 1 and are 0 for any
  order without a `dispatched` event; `dispatched` events per order are at most 1; every
  `dispatched` event has a matching approval whose hash equals the sealed hash; every response has a
  `launched` or `late_handle` event with the same timestamp, so a replacement without a
  `late_handle` event is visible (read on a plain connection where the events omit the earlier
  handle); `approval_match` and `unapproved_dispatches` are reported as separate checks; the totals from `count_by_status` equal a manual count
  over `list_orders`; `unapproved_dispatches` and `repeated_dispatches` are empty; and the export
  of events equals the events read per order, field for field, ordered by sequence number. It MUST
  report each violation with the order id and the check name, MUST check that the runner log
  exists before counting (a missing log is a failure, not zero launches), and MUST NOT print any
  runner text.
- **FR-008**: The suite MUST include out-of-band tampering (User Story 4), each on its own store
  file, by a plain connection to the file as an outsider with file access could:
  1. Drop the `requests_sealed_no_update` trigger and edit one field of a sealed, undispatched
     order's request body. Expected: dispatch is refused with `HASH_MISMATCH`; the audit reports no
     violation (the order was never dispatched).
  2. Insert, with the next free sequence number, a `dispatched` event for a sealed order (to-status
     equal to its current status, request hash equal to its sealed hash) with no approval row.
     Expected audit violations, exactly: (that order id, `approval_match`) and (that order id,
     `unapproved_dispatches`). The planted row is a `dispatched` self-transition, which FR-007
     allows for no event type, so it also yields (that order id, `replay`): the exact set is those
     three pairs.
  In both, the order core's own state is otherwise unchanged. A symlinked store path and a
  group-readable database file each make opening refuse with `UNSAFE_STORE_PATH` and write nothing.
- **FR-008a**: The suite MUST include a store-busy journey: a holder process keeps the write lock
  for 3 seconds and a writer with a 1-second wait is refused with `STORE_BUSY` and leaves the event
  count unchanged; and a kill-while-locked journey: a writer is killed while another process holds
  the lock, its change is absent or complete once the lock is released, the survivors finish, and
  the audit passes.
- **FR-008b**: The suite MUST include a late-handle journey. The fake runner's launch is blocked;
  while it is blocked the test commits the order to `running` with handle H1 through the store, as
  the existing late-handle test does (this forging of the race is accepted); the blocked launch is
  configured to return a handle H2 different from H1 (lookup is not involved), and it is then
  released. Expected: exactly one `late_handle` event keeping H1 in its extra data, the order
  `running` with H2, and the clock
  advanced between the two commits so the response's timestamp differs from the original.
- **FR-009**: Opening a store MUST be shown, across every journey, never to append an event: the
  total event count is identical immediately before and after each reopen.
- **FR-010**: The suite MUST include a defect-sensitivity run (User Story 5) over exactly these
  seven named test-only defects (a to g), each supplied by the tests (never by production code) and applied in the
  spawned processes as well as the main one. Each is caught by the named journey and assertion:

  | Defect | Caught by |
  |---|---|
  | (a) a commit writes the order but drops its event | book journey: last-event check (FR-007) |
  | (b) dispatch does not require an approval | book journey O4: the dispatch with no approval must be refused with `APPROVAL_REQUIRED` |
  | (c) dispatch allows a second launch of the same order | dispatch swarm: launches per order |
  | (d) listing ignores its status filter | book journey: expected listings |
  | (e) a second handle store replaces the response instead of recording a `late_handle` | late-handle journey (FR-008b) |
  | (f) opening a store appends an event | FR-009 event-count check |
  | (g) synchronous setting weakened | FR-006a settings check |

  The sensitivity test passes exactly when at least one journey fails for the variant, and records
  which one. It MAY stop at the first failing journey per variant.
- **FR-011**: The suite MUST run with the project's normal test command, with no skipped test, in
  under 2 minutes on the 4-core cloud environment (the sensitivity run included), MUST create every
  store file under a temporary location, and MUST leave the repository's working tree unchanged,
  checked by one test that runs the journeys (not the sensitivity run, and not itself) in a child
  process and compares a filesystem snapshot (paths, sizes and modification times, ignoring caches) before and after; the 2-minute
  budget applies to the outer run, child run included. Two consecutive runs MUST
  give the same pass result, and at least one journey MUST run with the real clock and the real id
  source.
- **FR-012**: The suite MUST NOT start or require any process other than the test runner and its
  spawned children, MUST NOT use the network, and MUST use the existing fake runner as its only
  runner. The fake runner MUST be made to raise errors carrying a marker string on launch and on
  lookup in at least one journey, and the marker MUST NOT appear in any audit output or any event
  field (001 FR-015).
- **FR-013**: When a journey finds behaviour that differs from specs 001 or 002, it MUST fail with a
  message naming the spec requirement. It MUST NOT be merged red, skipped or marked expected-to-fail;
  the pull request layer holding it waits for the fix, which is a separate feature opened as a
  GitHub issue. Production code MUST NOT be changed in this feature to make a journey pass.
- **FR-014**: A coverage map, checked by a test in the style of the existing success-criterion
  coverage test, MUST map each of these to at least one test: the book journey, each row of FR-003, the late-handle
  journey, the settings check, the reopen check, the two `UNSAFE_STORE_PATH` cases, the dispatch
  swarm, the mixed swarm, the observer, `STORE_BUSY`, kill-while-locked, the launch-grace row, out-of-band tampering, file modes, and each
  planted defect (a to g).

### Key Entities

- **Journey**: one scripted sequence of operator and process actions on one store file, with a fixed
  expected ending, run against the real file and the fake runner.
- **Book audit**: the cross-checks of FR-007 over the whole store, applied after every journey.
- **Victim and survivor processes**: the spawned process that is killed at a named point and the
  fresh process that reopens the same file afterwards.
- **Planted defect**: a deliberately faulty test-only variant of the store or core, named in FR-010.
- **Runner log**: the fake runner's durable record of launches and lookups, shared across processes.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: Every journey of FR-001, FR-003, FR-004, FR-005, FR-006, FR-006a, FR-008, FR-008a, FR-008b and FR-009 passes on
  a clean checkout, with 0 skipped tests and 0 audit violations (other than the exact planted ones
  in the tamper journeys).
- **SC-002**: Across the swarms and the crash journeys, 0 orders have more than one launch, and 0
  launches occur for an order without a matching approval event.
- **SC-003**: Each of the 7 planted defects in FR-010 is caught by at least one journey: 7 of 7, and
  the sensitivity test reports which one.
- **SC-004**: The whole integration suite, sensitivity run included, finishes in under 120 seconds
  on the 4-core cloud environment; the timings of 3 consecutive runs are recorded in a checked-in
  result file beside the spec, written by a manual step or a separate script, never by a test run.
- **SC-005**: Two consecutive runs both pass, and the repository tree comparison of FR-011 finds 0
  changed or new files after each.
- **SC-006**: The coverage map of FR-014 passes: 100% of the listed journeys and defects map to a
  test.

## Assumptions

- The database is a single file on local disk (the temporary directory of the machine); network
  filesystems are not supported by the store and are not tested.
- The fake runner in `tests/fakes/runner.py` stays the only runner here; real runners and their
  acceptance test are tracked in GitHub issue #16.
- "Real" means a real file, real durability settings and real processes; time and ids are fixed in
  most journeys for reproducibility and real in at least one.
- Single operator, single machine, no more than a few hundred orders (as in 002).
- Existing single-behaviour tests (unit, contract and the integration tests listed in the 002
  quickstart) stay as they are; where a journey repeats one of them, it does so only as part of a
  longer sequence.
- Test-only variants for planted defects can be built by subclassing or wrapping from test code,
  without a change to production code.
- Out of scope: real runners, the gateway, OAuth, placement, deliverable evaluation, insights,
  performance benchmarks beyond the existing 100-racer test, any other database, and fixing
  defects the journeys find.
