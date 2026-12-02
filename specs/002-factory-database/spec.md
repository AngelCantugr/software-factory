# Feature Specification: Factory Database (Order Store Migration)

**Feature Branch**: `002-factory-database`

**Created**: 2026-12-02

**Status**: Draft

**Input**: User description: "Angel wants a database to track orders and the other important
domains of the factory. Keep every guarantee of the file store from 001-order-core (crash safety,
append-only history, at-most-once launch, hash tamper detection, no self-approval), and give the
factory a store that can answer questions across orders." Source:
`specs/002-factory-database/exploration.md` (decision D-001, dropped E-001, E-003, E-004) and
`docs/explorations/2026-12-01-initial-exploration/` (04, 07, decisions P2, D14).

## User Scenarios & Testing *(mandatory)*

The primary user is Angel, the factory's only operator. A second actor is the model in his Claude
Code session, which may draft, seal and cancel orders but must never approve one. This feature
changes where the order core keeps its data, not what the core does: the core's operations, reason
codes, lifecycle table and actor rules from `001-order-core` stay as they are. Like 001, nothing in
this feature is reachable from a model session (no command, tool or listener); the core is
exercised only by tests until the gateway feature (FR-018 of 001).

### User Story 1 - An order and its history can never disagree (Priority: P1)

Every change to an order is stored together with the event that describes it, in one step that
either happens completely or not at all. After a crash at any point, the order is in its previous
or its new state and its event history matches that state, with no repair step needed.

**Why this priority**: This is the guarantee the file store reached with a recovery marker and a
`reconcile` repair. A single all-or-nothing step makes the gap that needed repair impossible.

**Independent Test**: Kill the process at each commit point of every write operation in FR-002;
reopen the store; check the invariants of SC-001.

**Acceptance Scenarios**:

1. **Given** a draft order, **When** the process is killed at any point during seal, **Then** on
   reopen the order is either `draft` with no `sealed` event or `sealed` with exactly one `sealed`
   event, never the mixed state.
2. **Given** a sealed order, **When** the process is killed at each of the three dispatch steps
   (before the commit, after the commit and before the runner call, after the runner call and
   before the handle is stored), **Then** on reopen the order is `sealed` with no approval, or
   `launching` with exactly one `dispatched` event, and no recovery path launches again.
3. **Given** a successful commit that has returned to its caller, **When** the process is killed
   immediately afterwards, **Then** on reopen the committed order and event are both present.
4. **Given** any reopened store, **When** it is opened, **Then** no repair step is needed and none
   runs: opening a store never appends an event.

---

### User Story 2 - Dispatch still happens exactly once (Priority: P1)

Dispatch, approval and the consumed attempt keep the behaviour 001 specified, enforced by the
store itself so a code path that forgets a check still cannot launch twice or approve twice.

**Why this priority**: Constitution I and II. Success measure: 0 double dispatches, 0 dispatches
without an approval.

**Independent Test**: The 001 dispatch concurrency and launch tests, run unchanged against the new
store, plus a direct attempt to record a second approval and a second attempt for one order.

**Acceptance Scenarios**:

1. **Given** a sealed order, **When** 100 dispatch calls race, **Then** exactly one launches and
   the rest are refused with `ALREADY_DISPATCHED`.
2. **Given** an order that already has an approval, **When** a second approval or a second dispatch
   attempt is written for it directly through the store, **Then** the store refuses it with `ALREADY_DISPATCHED` and the first approval and attempt are unchanged.
3. **Given** two operating-system processes using the same store file, **When** both dispatch the
   same sealed order, **Then** exactly one launches.
4. **Given** an order in `launching`, **When** the launcher's liveness is checked, **Then** a live
   process is distinguished from a dead one and from a reused process id, as in 001.

---

### User Story 3 - History stays append-only and tampering is still caught (Priority: P1)

Events cannot be edited or removed, a sealed request cannot be changed, and an out-of-band edit to
a sealed request is caught at dispatch by the request hash.

**Why this priority**: Constitution I and VI. The audit questions in Story 4 are only trustworthy
if the history underneath them is.

**Independent Test**: Try to change and delete an event and to rewrite a sealed request through
the store; then alter a stored request without going through the core and dispatch.

**Acceptance Scenarios**:

1. **Given** an existing event, **When** an update or a delete of it is attempted through the
   store, **Then** it is refused with `STORE_IMMUTABLE` and the event is unchanged afterwards (compared as in FR-017).
2. **Given** a sealed order, **When** its stored request is rewritten through the store, **Then** the store refuses it with `STORE_IMMUTABLE`. **Given** a draft order, **Then** the same rewrite succeeds until seal.
3. **Given** a sealed order whose stored request was altered outside the core, **When** dispatch is
   called with an approval for the original hash, **Then** it is refused with `HASH_MISMATCH`,
   nothing is launched, and one `dispatch_refused` event is appended.
4. **Given** the store file contains a request that is not a JSON object, **When** dispatch is
   called, **Then** it is refused with `HASH_MISMATCH` (as in 001).

---

### User Story 4 - Ask questions across orders (Priority: P2)

The order book can answer what the success measures need without reading every order by hand:
how many orders were created in a period, how many are in each status, and whether any dispatch
lacked a matching approval or happened twice. In this feature the questions are library calls
checked by tests; Angel uses them through the gateway's status and list tools later.

**Why this priority**: This is the reason for moving to a database at all (constitution Quality
Standards: success measures come from the event log). This feature proves the store can answer
them (SC-007); it does not yet put them in Angel's hands.

**Independent Test**: Seed orders across two repos and three weeks; run each question and compare
to the known answer, including each planted mismatch.

**Acceptance Scenarios**:

1. **Given** orders created on known dates in repos A and B, **When** orders are counted for the
   half-open range `[start, end)`, optionally for one repo, **Then** the count equals the orders
   whose `created_at` falls in it; an empty range, or an empty store, returns 0.
2. **Given** a store where every dispatched order has exactly one approval with
   `approval.request_hash` equal to the sealed `request_hash` and to the `dispatched` event's
   `request_hash`, **When** unapproved dispatches are checked, **Then** the result is `[]`.
   **Given** a planted `dispatched` event whose order has (a) no approval, (b) an approval with a
   different hash, or (c) a `dispatched` event whose hash differs from the sealed hash, **Then**
   the result names that order id, one case per plant.
3. **Given** orders in several statuses, **When** orders are counted by status, **Then** every
   lifecycle state appears, with 0 where none exist, and the counts sum to the number of orders.
4. **Given** a planted order with two `dispatched` events, **When** repeated dispatches are
   checked, **Then** the result names that order id; **given** no such order, **then** it is `[]`.
5. **Given** a range whose end is before its start, a range value that is not ISO 8601 with a UTC offset, or an empty-string repo, **When** orders are counted,
   **Then** it is refused with `INVALID_FILTER`.

---

### User Story 5 - Read the history with ordinary tools (Priority: P3)

Angel can export any order's events, or all of them, as lines of JSON he can read, search and keep
outside the store.

**Why this priority**: The file store let him `cat` and `grep` its history; a database should not
cost that. In this feature the export is a library call checked by tests.

**Independent Test**: Export one order, then all orders, and compare to the events read through
the core.

**Acceptance Scenarios**:

1. **Given** an order with N events, **When** its history is exported to a text stream the caller supplies, **Then** the stream receives N lines, one JSON object per event, in `seq` order, with the same fields as `get_events` returns.
2. **Given** an unknown order id, **When** its history is exported, **Then** it is refused with `ORDER_NOT_FOUND` and nothing is written to the stream.
3. **Given** an empty store, **When** all histories are exported, **Then** 0 lines are written and there is no error.

### Edge Cases

- Store root directory or `<root>/factory.db` that is a symlink: the store refuses to open it with
  `UNSAFE_STORE_PATH`, and creates nothing.
- Store file or its journal files with permissions broader than owner-only: creation uses
  owner-only permissions; opening a file with broader permissions is refused with
  `UNSAFE_STORE_PATH`.
- Store written by a newer schema than this code understands: opening is refused with
  `STORE_SCHEMA_UNSUPPORTED` and nothing is written. Only a missing or zero-length file is initialised at the current schema; any other file without the factory's version marker is `STORE_CORRUPT`.
- Store file that is not a valid store (truncated or corrupt): opening is refused with
  `STORE_CORRUPT`; nothing is repaired automatically.
- Unknown order id: refused with `ORDER_NOT_FOUND`; nothing is written (as in 001).
- Two orders given the same id by a buggy id source: the second create is refused and the first
  order is unchanged (as in 001).
- Runner error text: never stored or returned; only fixed reason codes (as in 001).
- A date range or status filter that is malformed: refused with `INVALID_FILTER`.
- Store busy beyond the wait limit (FR-007): refused with `STORE_BUSY`; nothing is written, not even a `dispatch_refused` event.
- A write that fails midway (disk full, read-only file): the caller receives `STORE_WRITE_FAILED`, and the
  order and its events are in their previous state.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: The store MUST keep every order, its sealed request, its approval, its response, its
  launch marker and its events in one database file on local disk, owned by the user, one file for
  all repos. The core is given a store root directory, as in 001; the store is `<root>/factory.db`.
- **FR-002**: Every change to an order (create, update draft, seal, dispatch commit, handle stored,
  resolve, cancel, launch-outcome-unknown, late handle) MUST be written together with its one event
  in a single all-or-nothing step, and MUST be durable when the call returns. A refusal that appends only an event (`dispatch_refused`, `resolution_inconclusive`) MUST append exactly that event and change no order field, and MUST be refused if the order's `version` is no longer the one the caller read. The one exception to "change with its event" is clearing the in-flight launch marker: it is one durable write with no event and no `version` change, and the marker is set only by the `dispatched` commit. A change of the sealed request at seal is written in the same step as the seal commit.
- **FR-003**: Opening a store MUST NOT write an event and MUST NOT repair state. The 001 `reconcile`
  operation and its `last_commit` recovery marker MUST be removed; no caller needs them.
- **FR-004**: Events MUST be append-only: the store MUST refuse every update or delete of an event with `STORE_IMMUTABLE`.
  Each event carries order id, `seq` (1, 2, ... assigned in commit order, no gaps, unique per
  order), `version`, type, from and to status where relevant, timestamp, actor, and reason code.
  Event types and fields are those of 001 (including `draft_updated`) except `recovered`, which is removed with FR-003.
- **FR-005**: A sealed request MUST be write-once: after seal the store MUST refuse any rewrite of it with `STORE_IMMUTABLE`; before seal a draft's request MAY be overwritten. Dispatch MUST still recompute the request
  hash from the stored request and refuse with `HASH_MISMATCH` on any difference or on a stored
  request that is not a JSON object (001 FR-006).
- **FR-006**: The store MUST allow at most one approval and at most one dispatch attempt per
  order, and MUST refuse a second write of either itself with `ALREADY_DISPATCHED`, without relying on
  the core to check. A response MAY be replaced only by a commit whose event type is `late_handle`.
- **FR-007**: Concurrent writers, whether threads or separate processes using the same file, MUST
  be serialised so that no update is lost and no order's `version` skips or repeats. A writer that
  cannot get the store within 5 seconds (a store constructor parameter defaulting to 5; a non-positive value is refused with `INVALID_FIELD`) MUST be refused with `STORE_BUSY` rather
  than block forever, and so MUST a writer whose update keeps losing to a newer `version` after 5 re-reads under one overall deadline of the same length. The deadline is checked between attempts, so an attempt that starts before it may wait one further store timeout; the wait is bounded by the 5 attempts, not by the deadline alone. `STORE_BUSY` writes nothing, not even a `dispatch_refused` event, and sits outside the FR-019 check order of 001. (amended: A-001)
- **FR-008**: The launch marker (`pid`, `process_token`, `started_at`, `pid_start`) and the 001
  rules for telling a live launcher from a dead one or a reused process id MUST be kept
  unchanged: at-most-once launch is still a property of the marker plus the consumed attempt.
- **FR-009**: The core MUST reach the store only through its public operations, including reading and writing the sealed request, and MUST NOT reference store internals (private names, file descriptors, file paths). This is encapsulation, not a port: this feature adds no store protocol or backend registry (constitution IV).
- **FR-010**: The store MUST refuse a symlinked store root or `factory.db` with `UNSAFE_STORE_PATH`, MUST
  create its file and any side files with owner-only permissions, and MUST refuse to open one with
  broader permissions (constitution V).
- **FR-011**: The store MUST record its schema version. Opening a store with a newer version than
  the code supports MUST be refused with `STORE_SCHEMA_UNSUPPORTED`; an invalid store file MUST be
  refused with `STORE_CORRUPT`. Both leave the file unchanged (FR-017). A failed write (disk full, read-only file) is refused with `STORE_WRITE_FAILED` and leaves the previous state (FR-017). The first feature that bumps the schema defines a forward-only migration that runs in one transaction; this feature builds none.
- **FR-012**: The store MUST answer these questions as fixed-field results, never runner text:
  (a) the count of orders whose `created_at` is in a half-open UTC range `[start, end)`, optionally
  for one repo; (b) the count of orders per status, listing every lifecycle state with 0 where
  none; (c) the order ids with a `dispatched` event that lacks a matching approval, where matching
  means exactly one approval exists and `approval.request_hash` equals the sealed `request_hash`
  and the event's `request_hash`; (d) the order ids with more than one `dispatched` event. On an
  empty store (a) returns 0, (b) all zeros, (c) and (d) `[]`. Range bounds are ISO 8601 with a
  UTC offset. A range ending before it starts, a bound that is not so formatted, or a repo that is the empty string MUST be refused with `INVALID_FILTER`; a repo with no orders counts 0. Any explicit UTC offset is accepted and normalised to UTC; for example `start=2026-12-01T00:00:00+00:00` includes an order created at that instant and an `end` of the same instant excludes it.
- **FR-013**: The store MUST export one order's events, or all orders' events, to a text stream the
  caller supplies, as one JSON object per line in (order id, `seq`) order (`seq` is unique per
  order, so the order is total), with exactly the fields `get_events` returns
  (`specs/001-order-core/contracts/core-api.md`, minus `recovered`). Export of all orders on an
  empty store writes 0 lines. An unknown order id MUST be refused with `ORDER_NOT_FOUND` and
  nothing written.
- **FR-014**: Every behaviour of `001-order-core` MUST be unchanged: operations, actors, check
  orders, lifecycle table, secret scan and hash rules; 001 reason codes are unchanged in meaning, and the reason-code enumeration is extended with exactly `STORE_IMMUTABLE`, `STORE_BUSY`, `STORE_SCHEMA_UNSUPPORTED`, `STORE_CORRUPT` and `STORE_WRITE_FAILED`, which `data-model.md` MUST list. Of the 001 tests: (a) those
  that call `reconcile`, assert `recovered` events or `last_commit`, or assert the file layout
  itself (`ord_<id>/` folders, `order.lock`, symlinked directory walks) are deleted or replaced by
  tests of the same property against the new store; (b) those that tamper with or crash the store
  by touching `ord_<id>/` files directly MAY change how they tamper or crash, never their
  assertions; (c) every other test runs with no assertion edited; only setup-helper call shapes (how a test seeds or crashes the store) may change, through the shared helpers named in the plan, and `test_errors.py`'s exact reason-code enumeration is the one declared assertion edit. Each 001 success criterion in
  `test_sc_coverage.py` MUST still map to at least one passing test, and 002's SC-001 to SC-008
  are added to that map.
- **FR-015**: Once the new store passes that suite, the file store (`ord_<id>/` folders,
  `order.lock`, `events.jsonl`, `request.json`) MUST be removed from the code, and the lifecycle
  and data-model documents MUST describe the new store. No importer for file-store orders is
  built (see Assumptions).
- **FR-016**: This feature MUST ship no entry point a model session can reach, as 001 FR-018:
  no console script, no MCP tool, no network listener. This continues the recorded, temporary deviation from constitution II and VI of 001 FR-018; the plan MUST state and justify it. The export and counting operations of
  FR-012 and FR-013 are library calls exercised by tests.

- **FR-017**: "Unchanged" for a refused operation means: every row of the order, request, approval, attempt, response and events, read back through the store, is equal before and after. For a refused open, it means the main file's bytes are unchanged and no `-wal` or `-shm` file is created.

### Key Entities

- **Order**: unchanged from 001; now one row, with a `version` that increments on every change.
- **Sealed request**: the frozen fields of 001 plus target branch and request hash; write-once
  after seal.
- **Approval**: source, request hash, time; at most one per order.
- **Dispatch attempt**: the consumed-once record for an order, with the launch marker while a
  launch is in flight.
- **Response**: runner handle and launch time, set once; replaced only by a `late_handle` commit, which keeps the earlier handle in that event's `extra` (001 behaviour).
- **Event**: append-only record keyed by order id and `seq`.
- **Store**: the one database file, its schema version, and the operations the core and the
  questions of FR-012 and FR-013 use.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: After a simulated process kill at every commit point of every write operation in FR-002 (each point killed in its own run; dispatch uses the three points of US1-2, every other operation is killed immediately before and immediately after its commit), 100% of reopened stores have, for
  every
  order, the last event's `version` equal to the order's `version`, the number of version-changing
  events equal to `version`, status equal to the `to_status` of the last version-changing event, and
  no event written during the reopen; one case ends on an event-only append
  (`dispatch_refused` or `resolution_inconclusive`), and one kills initialisation before and after
  its commit, after which the next open succeeds on an empty store.
- **SC-002**: Across 100 concurrent dispatch attempts per order, over at least 20 orders and at
  least 2 processes, 0 orders receive more than one launch, 0 orders hold more than one
  approval, and 0 racers get `STORE_BUSY` (the test sets `wait_seconds` high enough for its load).
- **SC-003**: Every one of the following attempts is refused with its named code and leaves the store unchanged as FR-017 defines:
  update of an event, delete of an event, rewrite of a sealed request, second approval, second
  attempt (5 of 5).
- **SC-004**: An out-of-band edit to a sealed request is refused at dispatch with `HASH_MISMATCH`
  in 100% of the tamper tests (one test per sealed field).
- **SC-005**: The 001 test suite, except tests of the file layout, as FR-014 partitions it, passes with 0 failures and 0 skips; no assertion of a class (b) or (c) test is edited, and `test_sc_coverage.py` passes with the 002 entries added.
- **SC-006**: A test fails if `core` references any store-private name, file descriptor or store
  path (FR-009).
- **SC-007**: The questions of FR-012 return the known answers on a seeded store of 30 orders
  across 2 repos and 3 statuses (counts, each of the three planted unapproved-dispatch cases, and the planted double dispatch), and the exported
  history of every seeded order equals the store's `read_events` result (and, once the core uses the
  store, `get_events`).
- **SC-008**: Opening a store file with a symlinked path, broader-than-owner permissions, a newer
  schema version, or corrupt content returns `UNSAFE_STORE_PATH`, `UNSAFE_STORE_PATH`,
  `STORE_SCHEMA_UNSUPPORTED` and `STORE_CORRUPT` respectively, each unchanged as FR-017 defines.

## Assumptions

- Single operator, single machine, one store file on local disk. A network or synced folder is not
  supported. If a second host or independent concurrent writers appear, the choice of store is
  revisited (exploration dropped E-003 for this reason).
- No orders worth keeping exist in the file store: 001 shipped no entry point (001 FR-018), so only
  test data was ever written. This feature therefore starts the new store empty and builds no
  importer. Angel ran the plan stage on this spec after being asked (exploration D-004, 2026-12-02); if real orders exist, an importer becomes a follow-on feature.
- The gateway will be the only process that writes the store (exploration 04 and constitution VI);
  the store is nevertheless safe under concurrent writers (FR-007).
- Domains other than orders (runs, verification results, the insights inbox, evals, gateway
  authentication) each add their own records to this store in the feature that needs them. This
  feature adds none of them, but FR-011's schema version is how they will arrive.
- A hash chain over events, for tamper evidence beyond the request hash, is deferred: it does not
  change the guarantees listed here and can be added later by amending the event record.
  (Exploration open question Q-002.)
- Backup of the store file is the operator's job in this feature; a backup command is out of scope.
- Out of scope: the gateway, OAuth, real runners, placement, deliverable evaluation, the insights
  inbox, a Postgres or other server store, importing file-store orders, hash-chained events, a
  backup command, and any new order lifecycle state.
