# Data Model: Factory Database

Tables of the one store file `<root>/factory.db`. Field names and meanings are 001's
(`specs/001-order-core/data-model.md`); this file records only where they live now and what the
store enforces. `last_commit` and the event field `recovered` no longer exist (FR-003, FR-004).

Header: `application_id` = factory constant, `user_version` = schema version (1).

> The file store (`store.py`, `order.json`, `events.jsonl`, `request.json`, `order.lock`,
> `reconcile`, `last_commit` and the `recovered` event field) is removed; `factory.db` is the only
> store.

## Tables

| Table | Key | Columns | Enforced by the store |
|---|---|---|---|
| `orders` | `order_id` (`ord_` + 16 hex, `CHECK` glob) | `repo`, `status` (`CHECK` in lifecycle states), `version`, `created_at`, `created_ts`, `updated_at`, `draft` (JSON or NULL), `reason` | no delete; `version` changes only by `+1` under `expected_version` |
| `requests` | `order_id` (FK `orders`) | `body` (JSON text; a well-formed store holds the sealed request object with `request_hash`, but the table does not enforce it, so a tampered body is readable and refused at dispatch) | written with the seal commit; no rewrite once the order is not `draft`, no delete (`STORE_IMMUTABLE`) | |
| `approvals` | `order_id` | `source`, `request_hash`, `at` | one per order (`ALREADY_DISPATCHED`); no update or delete |
| `attempts` | `order_id` | `consumed_at`, `marker` (JSON `{pid, process_token, started_at, pid_start}` or NULL) | one per order (`ALREADY_DISPATCHED`); the marker is set only by the `dispatched` commit (enforced by `commit`, not by a trigger) and cleared by `clear_marker` or by a commit that carries `launch_attempt` `null` (001 clears it in the commit that leaves `launching`); no delete | (amended: A-002)
| `responses` | `order_id` | `handle`, `launched_at` | replaced only by a `late_handle` commit (enforced by `commit`, not by a trigger; earlier handle kept in that event's `extra`); no delete | (amended: A-003)
| `events` | `(order_id, seq)` | `version`, `type`, `actor`, `reason`, `from_status`, `to_status`, `at`, `request_hash`, `approval_source`, `extra` | no update or delete (`STORE_IMMUTABLE`); `seq` gap-free (assigned by the store, not enforced by a trigger) | (amended: A-004)

Indexes: `orders(repo, status)`, `orders(created_ts)`, `events(type, order_id)`.

## Mapping from 001's `order.json`

`OrderCore` keeps handing the store a record dict of the same shape as 001's, minus `last_commit`.
The store splits it across the tables on write and rebuilds the same dict on read:

| 001 record field | Now |
|---|---|
| `order_id`, `repo`, `status`, `version`, `created_at`, `updated_at`, `reason` | `orders` columns |
| `draft` | `orders.draft` |
| `approval` | `approvals` row (NULL when absent) |
| `launch_attempt` | `attempts.marker`; the row's existence is the consumed attempt (a cleared marker leaves the row) |
| `response` | `responses` row |
| `request.json` | `requests.body`, through `read_request` and the seal commit |

## Event types

Unchanged from 001 (`created`, `sealed`, `dispatched`, `launched`, `launch_outcome_unknown`,
`resolution_inconclusive`, `late_handle`, `cancelled`, `failed`, `dispatch_refused`). Exactly one
event per `commit`; `append_event` writes the event-only types (`resolution_inconclusive`, `dispatch_refused`, `draft_updated`).

## Reason codes added

`STORE_IMMUTABLE`, `STORE_BUSY`, `STORE_SCHEMA_UNSUPPORTED`, `STORE_CORRUPT`, `STORE_WRITE_FAILED`. All others unchanged.

## Questions (FR-012)

| Question | Result | Source |
|---|---|---|
| orders created in `[start, end)`, optional repo | integer | `orders.created_ts`, `orders.repo` |
| orders per status | `{status: count}` for all lifecycle states | `orders.status` |
| dispatched without a matching approval | sorted list of order ids | `events` (type `dispatched`) joined to `approvals` and `requests` |
| more than one `dispatched` event | sorted list of order ids | `events` grouped by `order_id` |
