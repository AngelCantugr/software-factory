# Feature Specification: Order Core (Seal and Dispatch)

**Feature Branch**: `001-order-core`

**Created**: 2026-12-01

**Status**: Draft

**Input**: User description: "The factory's order core: draft and seal an order, bind approval to the
sealed bytes, dispatch each approval exactly once, and keep one order book with an append-only event
history. Runners and the gateway are out of scope; the core reaches a runner only through a runner
interface that tests fake." Source: `docs/explorations/2026-12-01-initial-exploration/` (04, 07,
decisions D7, D14, P2).

## User Scenarios & Testing *(mandatory)*

The primary user is Angel, the factory's only operator, acting through a Claude Code session. A
second actor is the model in that session, which may draft, seal and cancel orders but must never be
able to approve one. The gateway and real runners are later features. In this feature the operator's
approval arrives as an approval signal on the dispatch call, the core is reachable only from tests
(FR-018), and the runner is a stand-in that records every launch it receives.

### User Story 1 - Seal an order so what runs is fixed (Priority: P1)

Angel (or the model on his behalf) drafts an order from a brief and seals it. Sealing freezes every
field that can change what runs and gives the order a request hash. After sealing, any change to
those fields is refused, and the hash identifies exactly what was sealed.

**Why this priority**: Everything else (approval, dispatch, audit) is bound to the sealed bytes. The
work plugin's defect was a model choice outside the hash; without sealing nothing downstream can be
trusted.

**Independent Test**: Draft an order, seal it, read it back, and recompute the hash from the stored
sealed fields; then try to edit a sealed field and confirm the refusal. Delivers a tamper-evident
order record with no runner involved.

**Acceptance Scenarios**:

1. **Given** a draft with intent, brief, repo, base SHA, runner id, launch description (including
   model) and deliverable predicate, **When** it is sealed, **Then** its status is `sealed`, it has
   a request hash, its target branch is `factory/<order-id>`, and a `sealed` event is appended.
2. **Given** a draft missing the base SHA, **When** sealing is attempted, **Then** sealing is
   refused with `MISSING_FIELD` naming `base_sha`, the status stays `draft`, and no `sealed` event
   is appended.
3. **Given** a draft whose launch description has an empty model, **When** sealing is attempted,
   **Then** it is refused with `MISSING_FIELD` naming `model`.
4. **Given** a sealed order, **When** any sealed field (for example the model) is changed through
   the core, **Then** the change is refused with `ORDER_SEALED` and the stored order and hash are
   unchanged.
5. **Given** one sealed field set with hash H, **When** only the model is changed and the hash is
   recomputed over that field set, **Then** the result differs from H.
6. **Given** a sealed order, **When** only its stored model is altered on disk and dispatch is
   called with an approval for the original hash, **Then** dispatch is refused with
   `HASH_MISMATCH` and nothing is launched.

---

### User Story 2 - Dispatch exactly what was approved, exactly once (Priority: P1)

Angel approves a sealed order, and in the same step the core consumes the approval and launches the
runner. The approval is bound to the request hash; it cannot be reused, cannot be recorded without a
launch, and no model-reachable path can make one.

**Why this priority**: This is the governance guarantee (constitution I and II, success measure
"0 dispatches without approval, 0 double dispatches").

**Independent Test**: With a fake runner that counts launches, dispatch a sealed order with an
approval signal and check the launch count is 1; dispatch again and check it is still 1.

**Acceptance Scenarios**:

1. **Given** a sealed order with hash H, **When** dispatch is called with an approval signal for H,
   **Then** in one atomic step the approval is recorded (source `operator_signal`, hash H), the
   attempt is consumed, the status becomes `launching`, and the runner receives exactly one launch
   carrying the sealed launch description.
2. **Given** an order already dispatched, **When** dispatch is called again for it, **Then** it is
   refused with `ALREADY_DISPATCHED`, the runner launch count stays 1, and one `dispatch_refused`
   event is appended.
3. **Given** a sealed order whose stored sealed fields were altered on disk after sealing, **When**
   dispatch is called, **Then** it is refused with `HASH_MISMATCH`, nothing is launched, and the
   status stays `sealed`.
4. **Given** a sealed order, **When** dispatch is called with no approval signal, a malformed or
   empty one, or one for a different hash, **Then** it is refused with `APPROVAL_REQUIRED`, nothing
   is launched, no approval is recorded, and the `dispatch_refused` event's actor is `core`.
5. **Given** a draft order, **When** dispatch is called, **Then** it is refused with `NOT_SEALED`.
6. **Given** two dispatch calls for the same sealed order arriving concurrently, **When** both run,
   **Then** exactly one launches and the other is refused with `ALREADY_DISPATCHED`.
7. **Given** a `running` order, **When** dispatch is called again with a valid approval signal,
   **Then** it is refused with `ALREADY_DISPATCHED`, not `NOT_SEALED`.
8. **Given** a draft order and no approval signal (two refusal conditions), **When** dispatch is
   called, **Then** it is refused with `NOT_SEALED`, per the check order in FR-019.

---

### User Story 3 - Know the truth about a launch that may or may not have started (Priority: P2)

When the runner's launch outcome is unknown (crash, timeout), the order stays in `launching` and is
resolved by looking the launch up through the runner, never by launching again.

**Why this priority**: Without the uncertain-start state, recovery tends to relaunch and break
consume-once.

**Independent Test**: Make the fake runner fail after accepting a launch; confirm the order stays
`launching`; resolve it and confirm the launch count is still 1.

**Acceptance Scenarios**:

1. **Given** a dispatch where the runner returns a handle, **When** dispatch completes, **Then**
   the handle is stored and the status becomes `running`.
2. **Given** a dispatch where the runner call fails with an unknown outcome, **When** dispatch
   returns, **Then** the status stays `launching`, the attempt remains consumed, and a
   `launch_outcome_unknown` event is appended.
3. **Given** an order in `launching`, **When** `resolve` runs and the runner lookup finds the
   launch, **Then** the status becomes `running`; **when** the lookup reports no launch, **then**
   the status becomes `failed` with reason `LAUNCH_NOT_FOUND`. In neither case is a new launch made.
4. **Given** an order in `launching`, **When** `resolve` runs and the runner lookup errors or times
   out, **Then** the status stays `launching`, a `resolution_inconclusive` event is appended, and
   the launch count is unchanged.
5. **Given** an order not in `launching`, **When** `resolve` is called, **Then** it is refused with
   `INVALID_TRANSITION`.
6. **Given** an order that ended `failed`, **When** dispatch is called again, **Then** it is refused
   with `ALREADY_DISPATCHED`; Angel retries by creating, sealing and approving a new order.

---

### User Story 4 - One order book with a full history (Priority: P2)

Angel lists orders across repos and reads any order's status and its event history. The history is
append-only and every event carries the order id.

**Why this priority**: Goal G1 (one order book) and G7 (traceability); also the source for every
success measure.

**Independent Test**: Create orders in two repos, move them through states, list them, and check
each order's events are in order and never rewritten.

**Acceptance Scenarios**:

1. **Given** orders for repos A and B, **When** orders are listed, **Then** both appear with id,
   repo, status and last-updated time; filtering by status `running` returns only running orders;
   filtering by repo A returns only repo A's orders.
2. **Given** a repo with no orders, **When** orders are listed filtered by it, **Then** the result
   is an empty list. **Given** a status filter that is not a lifecycle state, **Then** listing is
   refused with `INVALID_FILTER`.
3. **Given** any state transition, **When** it happens, **Then** exactly one event with the order
   id, the old and new status, a timestamp and the actor (FR-020) is appended, and earlier events
   are unchanged.
4. **Given** an attempted transition the lifecycle does not allow (for example `draft` to
   `running`), **When** it is attempted, **Then** it is refused with `INVALID_TRANSITION` and no
   event is appended.
5. **Given** a sealed or running order, **When** it is cancelled, **Then** its status becomes
   `cancelled`, a `cancelled` event is appended, and a later dispatch is refused with
   `ORDER_CANCELLED`. **Given** a `draft`, `launching` or terminal order, **When** cancel is
   called, **Then** it is refused with `INVALID_TRANSITION`.

### Edge Cases

- Empty intent, brief, repo, runner id, launch description or model at seal: refused with
  `MISSING_FIELD` naming the first missing field (order in FR-002).
- Base SHA that is not exactly 40 hexadecimal characters: refused with `INVALID_FIELD` naming
  `base_sha`.
- Unknown order id on any operation: refused with `ORDER_NOT_FOUND`; nothing is written.
- Runner id that no registered runner provides: sealing is refused with `UNKNOWN_RUNNER`.
- Secret-like content in a scanned field (FR-016): sealing is refused with `SECRET_IN_BRIEF`,
  naming the field and line number, never the value.
- Store write interrupted at any dispatch crash point (FR-021): on restart the order is fully in its
  previous or new state, never half-written, and is never relaunched.
- Store path that is a symlink: the store refuses to follow it and reports `UNSAFE_STORE_PATH`.
- Runner error text: never copied into the order's status or events; only a fixed reason code is
  stored.
- Missing or unknown actor on a call: refused with `INVALID_ACTOR`.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: The core MUST create a draft order from: intent, brief, source repo, base SHA, runner
  id, launch description (including model), deliverable predicate, recalled memories (may be an
  empty list), and convention text (may be empty). Each order gets a unique id at creation.
- **FR-002**: Sealing MUST refuse an order missing, in this order, intent, brief, repo, base SHA,
  runner id, launch description, model or deliverable predicate with `MISSING_FIELD` naming the
  first missing field, and leave it `draft`. A base SHA that is not 40 hexadecimal characters MUST
  be refused with `INVALID_FIELD` naming `base_sha`.
- **FR-003**: Sealing MUST set the target branch to `factory/<order-id>` and compute a request hash
  over every sealed field (FR-001 fields plus target branch). The same sealed fields MUST always
  give the same hash; changing any one sealed field MUST change it.
- **FR-004**: After sealing, any attempt to change a sealed field MUST be refused with
  `ORDER_SEALED`, with the stored order unchanged.
- **FR-005**: Dispatch MUST require an approval signal that names the order's request hash. Without
  one, or with a malformed, empty or different-hash one, it MUST refuse with `APPROVAL_REQUIRED`.
- **FR-006**: Dispatch MUST recompute the request hash from the stored sealed fields and refuse with
  `HASH_MISMATCH` if it differs from the sealed hash.
- **FR-007**: In one atomic, exclusive update, dispatch MUST record the approval (source
  `operator_signal`, hash, time), consume the attempt, and move the order to `launching`, then hand
  the sealed launch description to the runner exactly once. The source `operator_prompt` is reserved
  for the gateway feature, which alone may record that an approval came from a permission prompt.
- **FR-008**: A second dispatch of an order whose attempt is consumed MUST be refused with
  `ALREADY_DISPATCHED`, including under concurrent calls and after `failed`; the runner MUST receive
  at most one launch per order.
- **FR-009**: There MUST be no operation, other than dispatch with an approval signal, that records
  an approval. The operations create, seal, list, status, cancel and resolve MUST NOT accept or
  record one.
- **FR-010**: When the runner returns a handle, the core MUST store it and move the order to
  `running`. When the outcome is unknown, the order MUST stay `launching`. The `resolve` operation
  (actor `core`) MUST use runner lookup only: found → `running`; not found → `failed`
  (`LAUNCH_NOT_FOUND`); lookup error or timeout → stays `launching` with a `resolution_inconclusive`
  event. `resolve` on an order not in `launching` MUST be refused with `INVALID_TRANSITION`.
- **FR-011**: The lifecycle MUST be exactly the transition table below; every other pair MUST be
  refused with `INVALID_TRANSITION`. One table MUST define these transitions for both code and docs.

  | From | To | Exercised in this feature |
  |---|---|---|
  | `draft` | `sealed` | yes (seal) |
  | `sealed` | `launching` | yes (dispatch) |
  | `sealed` | `cancelled` | yes (cancel) |
  | `launching` | `running` | yes (handle returned, or resolve found) |
  | `launching` | `failed` | yes (resolve not found) |
  | `running` | `delivered` | no (deliverable evaluation, later feature) |
  | `running` | `partial` | no (later feature) |
  | `running` | `failed` | no (later feature) |
  | `running` | `cancelled` | yes (cancel) |
  | `delivered` | `landed` | no (later feature) |
  | `delivered` | `closed` | no (later feature) |
  | `partial` | `closed` | no (later feature) |
  | `failed` | `closed` | no (later feature) |
  | `cancelled` | `closed` | no (later feature) |

  Disallowed examples tested: `draft -> running`, `draft -> cancelled`, `launching -> cancelled`,
  `failed -> landed`, `cancelled -> landed`.
- **FR-012**: Every transition and every refused dispatch of an existing order MUST append one
  event (order id, event type, old and new status where relevant, timestamp, actor, reason code).
  Dispatch on an unknown id (`ORDER_NOT_FOUND`) writes nothing. Events MUST never be edited or
  removed.
- **FR-013**: The order book MUST hold orders from any number of repos, and MUST list them with id,
  repo, status and last-updated time, filterable by status and by repo. An unknown status filter
  MUST be refused with `INVALID_FILTER`; a repo with no orders MUST return an empty list.
- **FR-014**: Store updates MUST be all-or-nothing, exclusive between concurrent writers, created
  with owner-only permissions, and MUST refuse symlinked paths with `UNSAFE_STORE_PATH`.
- **FR-015**: Status and errors returned to callers MUST be fixed fields and reason codes; text
  from a runner MUST NOT be returned or stored.
- **FR-016**: Sealing MUST scan every sealed text a runner will read: intent, brief, repo,
  convention text, recalled memories, launch description and the deliverable predicate's verify
  commands (repo added in plan review: a repo URL can embed a token). It
  MUST refuse with `SECRET_IN_BRIEF`, naming the field and line number (for a memory, its index and
  line, for example `memories[2]:5`; a dict key is located by its parent path plus the fixed segment `[key]`, because the key text is itself the value) but never the value. At minimum it MUST catch:

  | Pattern | Caught example | Not caught example |
  |---|---|---|
  | Private key header `-----BEGIN ... PRIVATE KEY-----` | `-----BEGIN OPENSSH PRIVATE KEY-----` | `see the BEGIN section` |
  | GitHub token `ghp_` / `github_pat_` followed by 20+ token characters | `ghp_` + 36 alphanumerics | `ghp_short` |
  | API key `sk-` (not preceded by a letter or digit) followed by 20+ token characters | `sk-` + 40 alphanumerics | `sk-learn`, `disk-encryption-configuration-service` |
  | AWS access key id `AKIA` + 16 uppercase alphanumerics | `AKIA` + 16 chars | `AKIA` alone |

- **FR-017**: Cancelling a `sealed` or `running` order MUST move it to `cancelled`; cancelling any
  other state MUST be refused with `INVALID_TRANSITION`. Dispatch of a cancelled order MUST be
  refused with `ORDER_CANCELLED`. Stopping a running runner on cancel is out of scope (recorded only).
- **FR-018**: This feature MUST ship no entry point that a model session can reach: no command-line
  tool, no console script, no MCP tool, no network listener. The core is exercised only by tests
  until the gateway feature wraps it. This is a recorded, temporary deviation from constitution II
  and VI that the plan MUST state and justify.
- **FR-019**: Dispatch MUST check refusal conditions in this order and return the first that
  applies: `ORDER_NOT_FOUND` (no order with that id), `ORDER_CANCELLED` (status is `cancelled`),
  `NOT_SEALED` (status is `draft`), `ALREADY_DISPATCHED` (attempt consumed: status is `launching`,
  `running`, `failed` or any later state), `HASH_MISMATCH`, `APPROVAL_REQUIRED`. Sealing MUST
  likewise check in this order: `MISSING_FIELD`, `INVALID_FIELD`, `UNKNOWN_RUNNER`,
  `SECRET_IN_BRIEF`.
- **FR-020**: Each event's actor MUST be set as follows: dispatch's approval and launch → `operator`;
  create, seal and cancel → the caller-declared actor, which MUST be `model` or `operator`; resolve,
  runner outcomes and `dispatch_refused` events → `core`. A missing or other actor MUST be refused with `INVALID_ACTOR`.
- **FR-021**: Crash safety MUST hold at each dispatch step: before the store commit (order stays
  `sealed`, no launch), after the commit but before the runner call (order `launching`, resolved by
  lookup), and after the runner call but before the handle is stored (order `launching`, resolved by
  lookup). No recovery path launches again.

### Key Entities

- **Order**: one unit of work. Id, repo, status, created and updated times; holds its request,
  approval, response and event log.
- **Sealed request**: the frozen fields of FR-001 plus target branch and request hash.
- **Deliverable predicate**: what "done" will mean (branch, minimum commits past base, verify
  commands and expectations, task ids, PR required or optional, report path). Sealed here,
  evaluated in a later feature.
- **Approval**: source, request hash, time. At most one per order, written only by dispatch.
- **Response**: runner handle and launch time, frozen once set.
- **Event**: append-only record of a transition or refusal, keyed by order id, with an actor.
- **Runner interface**: what the core calls to launch and to look up a launch. In this feature only
  a test runner implements it.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: Across the acceptance suite, including 100 concurrent double-dispatch attempts, 0
  orders receive more than one launch.
- **SC-002**: 0 launches occur without a recorded approval whose hash equals the order's sealed hash,
  checked by comparing the runner's launch log with the event history.
- **SC-003**: Changing any single sealed field of one field set changes the request hash in 100% of
  the cases tested (one test per sealed field).
- **SC-004**: Every refusal listed in FR-002 to FR-021 returns its named reason code and leaves the
  order's fields, request, approval and response byte-identical. The event log grows by exactly one
  `dispatch_refused` event for a dispatch refusal of an existing order and by zero events for every other refusal.
- **SC-005**: After a simulated crash at each of the three dispatch steps in FR-021, 100% of orders
  are found in a valid lifecycle state and none is relaunched on recovery.
- **SC-006**: The lifecycle table and the lifecycle documentation are generated from or checked
  against one source, and a test fails if they differ.

## Assumptions

- Single operator, single machine. The store is per user and holds every repo's orders (P2).
- The approval signal is supplied by the caller of dispatch, and only tests can call dispatch in
  this feature (FR-018). Making that signal come only from a Claude Code permission prompt is the
  gateway feature's job (spike S1).
- Memories are passed in already recalled; recalling them from Hindsight is a later feature.
- Repo format is not validated beyond being non-empty; validating it against a real host is a later
  feature.
- A failed launch is not retried in place; Angel creates a new order. Cloning an order is out of
  scope.
- Out of scope: the gateway and its MCP tools, OAuth, real runners (local, sbx, cloud), placement,
  observation polling, evaluating the deliverable predicate (`delivered` vs `partial`), the
  insights inbox, the thin marketplace plugin, and stopping a running runner on cancel.
