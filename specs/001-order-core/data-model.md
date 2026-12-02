# Data Model: Order Core

> **Superseded in part by [002-factory-database](../002-factory-database/data-model.md).** The
> storage layout, the order record (`order.json`) and the event log (`events.jsonl`) described
> below are replaced by the SQLite tables there; the sealed fields, the hash rules and the
> lifecycle still hold.

Entities from the spec, with fields, validation and state rules. Field names are the ones used in
the store files and in the sealed hash.

## Sealed request (`request.json`)

Written at seal by atomic replace. Authoritative only when `order.json` status is not `draft`; a
leftover file on a `draft` order (crash during seal) is overwritten by the next seal.

| Field | Type | Rule |
|---|---|---|
| `order_id` | string | `ord_` + 16 lowercase hex, unique, set at creation |
| `intent` | string | non-empty, scanned |
| `brief` | string | non-empty, scanned |
| `repo` | string | non-empty, scanned (format not validated) |
| `base_sha` | string | exactly 40 hexadecimal characters, else `INVALID_FIELD` |
| `runner_id` | string | non-empty, must be in the core's runner mapping, else `UNKNOWN_RUNNER` |
| `launch_description` | object | non-empty; holds `model` (non-empty string) and runner-specific `args`; every string leaf scanned |
| `deliverable_predicate` | object | non-empty; fields below |
| `memories` | list of strings | may be empty; each scanned |
| `conventions` | string | may be empty; scanned |
| `target_branch` | string | set at seal to `factory/<order_id>` |
| `request_hash` | string | `sha256:<hex>` over every field above except itself (research R2) |

Sealed values may be strings, integers, booleans, null, lists and string-keyed objects only. A
float, NaN or non-string key is `INVALID_FIELD` naming its path.

Deliverable predicate: `branch`, `min_commits_past_base` (integer), `verify` (list of `{cmd,
expect}`), `tasks` (list of ids), `pr` (`required` or `optional`), `report_path`. Sealed here,
evaluated in a later feature. `verify[].cmd` is scanned.

Seal check order: `INVALID_ACTOR`, `ORDER_NOT_FOUND`, `INVALID_TRANSITION` (not `draft`),
`MISSING_FIELD` (intent, brief, repo, base_sha, runner_id, launch_description, model,
deliverable_predicate), `INVALID_FIELD`, `UNKNOWN_RUNNER`, `SECRET_IN_BRIEF`.

## Order record (`order.json`)

| Field | Type | Rule |
|---|---|---|
| `order_id` | string | same as the request |
| `repo` | string | copied at creation, used for listing |
| `status` | enum | one of the lifecycle states |
| `version` | integer | increments on every replace; each event records the version it belongs to |
| `created_at`, `updated_at` | UTC timestamps | ISO 8601, from the injectable clock |
| `draft` | object or null | the draft fields before seal; cleared at seal |
| `approval` | object or null | written once by dispatch: `source` (`operator_signal`), `request_hash`, `at` |
| `launch_attempt` | object or null | in-flight marker `{pid, process_token, started_at, pid_start} (`pid_start` is the integer start-time ticks of the dispatching process, field 22 of `/proc/<pid>/stat`; a live foreign pid with a different start time is a reused pid, not the launcher)` set at the `launching` commit, cleared when `launch` returns (handle or exception) |
| `response` | object or null | written once when a handle arrives: `handle`, `launched_at` |
| `reason` | string or null | reason code of the last failure, for example `LAUNCH_NOT_FOUND` |
| `last_commit` | object | `{type, actor, reason, from_status, to_status}` of the event this version belongs to; lets reconcile rebuild it exactly |

## Event (`events.jsonl`, one JSON object per line)

`order_id`, `seq` (1, 2, ..., assigned under the lock), `version` (the `order.json` version this
event belongs to, or the current version for a refusal), `type`, `from_status`, `to_status`
(where relevant), `at`, `actor` (`model`, `operator`, `core`), `reason` (code or null),
`recovered` (true only when rebuilt by reconcile).

Event types: `created`, `sealed`, `dispatched` (also carries `request_hash` and
`approval_source`), `launched`, `launch_outcome_unknown`, `resolution_inconclusive`,
`late_handle`, `cancelled`, `failed`, `dispatch_refused`. Exactly one event per `order.json`
commit (`launch_outcome_unknown` and `late_handle` are commits without a status change).
`resolution_inconclusive` and `dispatch_refused` are event-only and do not change `order.json`.

## Lifecycle and actors

Single source: `lifecycle.py`. The transition table is the one in spec FR-011, plus the
operation-to-allowed-actor table:

| Operation | Allowed actors |
|---|---|
| `create_order`, `update_draft`, `seal_order`, `cancel_order` | `model`, `operator` |
| `dispatch` | `operator` |
| `resolve` | `core` |
| `get_order`, `get_events`, `list_orders` | `model`, `operator`, `core` |

## Reason codes

`MISSING_FIELD`, `INVALID_FIELD`, `UNKNOWN_RUNNER`, `SECRET_IN_BRIEF`, `ORDER_SEALED`,
`ORDER_NOT_FOUND`, `ORDER_CANCELLED`, `NOT_SEALED`, `ALREADY_DISPATCHED`, `HASH_MISMATCH`,
`APPROVAL_REQUIRED`, `INVALID_TRANSITION`, `INVALID_FILTER`, `INVALID_ACTOR`,
`UNSAFE_STORE_PATH`, `LAUNCH_NOT_FOUND`, `LAUNCH_OUTCOME_UNKNOWN`. One enumeration, used by
errors, events and tests. `LAUNCH_OUTCOME_UNKNOWN` is a plan-level addition (the reason on
`launch_outcome_unknown` events); recovery is a flag, not a reason code. `002-factory-database`
adds `STORE_IMMUTABLE`, `STORE_BUSY`, `STORE_SCHEMA_UNSUPPORTED`, `STORE_CORRUPT` and
`STORE_WRITE_FAILED`; no 001 code changes meaning.
