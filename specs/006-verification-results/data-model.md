# Data Model: Verification and Result Storage

Schema version 2. Tables, columns and enforcement are added to `factory.db`; nothing existing changes.
Field meanings for orders, requests, approvals, attempts, responses and events are 002's.

## Tables

| Table | Key | Columns | Enforced by the store |
|---|---|---|---|
| `verifications` | `order_id` (FK `orders`) | `request_hash`, `head_sha`, `outcome` (`CHECK` in `delivered`, `partial`), `started_at`, `finished_at` | no update, no delete, no replace (`STORE_IMMUTABLE`); written only by a `commit` carrying `verification=` |
| `verification_checks` | `(order_id, seq)` (FK `verifications`) | `kind`, `ref`, `outcome`, `reason`, `exit_code`, `duration_ms`, `found`, `needed` | no update, no delete, no replace; `kind` and `outcome` `CHECK`ed to the closed sets below; `reason` NULL if and only if `outcome` is `pass` (`CHECK`) |
| `verify_claims` | `order_id` (FK `orders`) | `holder_pid`, `holder_started_at` (integer ticks or ISO text, NULL if unreadable), `claimed_at` | the only mutable table; no trigger; at most one row per order |

Indexes: `verifications(outcome)`, `verification_checks(kind, reason)`.

`ref` is the `verify` index (as text), the task id as sealed, or NULL. `found` and `needed` are set for
`commits` (and nowhere else). `exit_code` and `duration_ms` are set for `verify` rows that ran.

## Closed sets

| Set | Values |
|---|---|
| `kind` | `branch`, `commits`, `verify`, `task`, `report`, `pr` |
| `outcome` (check) | `pass`, `fail`, `skipped`, `not_evaluated` |
| `reason` | `branch_mismatch`, `branch_missing`, `too_few_commits`, `base_not_ancestor`, `wrong_exit_code`, `timed_out`, `not_started`, `invalid_predicate`, `task_absent`, `task_unchecked`, `task_file_absent`, `report_missing`, `report_empty`, `unsafe_path`, `check_error`, `branch_failed`, `commits_failed`, `no_git_host`, `pr_optional` |

| Reason | Kinds it can appear on | Outcome |
|---|---|---|
| `branch_mismatch`, `branch_missing` | `branch` | `fail` |
| `too_few_commits`, `base_not_ancestor` | `commits` | `fail` |
| `wrong_exit_code`, `not_started` | `verify` | `fail` |
| `timed_out` | `verify` | `fail` |
| `task_absent`, `task_unchecked`, `task_file_absent` | `task` | `fail` |
| `report_missing`, `report_empty` | `report` | `fail` |
| `unsafe_path` | `task`, `report` | `fail` |
| `invalid_predicate`, `check_error` | any | `fail` |
| `branch_failed`, `commits_failed` | `commits`, `verify`, `task`, `report` | `not_evaluated` |
| `no_git_host` | `pr` | `not_evaluated` |
| `pr_optional` | `pr` | `skipped` |

## Events

| Type | Written when | At most |
|---|---|---|
| `delivered` | verify commit, no check `fail` or `not_evaluated` | once |
| `partial` | verify commit, any check `fail` or `not_evaluated` | once |

Both carry `from_status = running`, `reason = NULL`, `actor` as called (`core` or `operator`), no free
text. The verification is identified by the order id.

## Derived state (read from tables, never stored)

| Question | Rule |
|---|---|
| verified? | a `verifications` row exists |
| verifying now? | a `verify_claims` row exists whose holder is not gone |
| row count of a verification | 1 + 1 + `verify` entries (or 1 if not a list) + task ids (or 1 if not a list) + 1 + 1 |

## Store questions (additions to 002's)

| Question | Result | Source |
|---|---|---|
| orders per verification outcome | `{delivered: n, partial: n}` | `verifications.outcome` |
| failed or not-evaluated checks by kind and reason | list of `{kind, reason, count}`, sorted | `verification_checks` |
| `delivered` orders without a clean verification | sorted order ids (expected empty) | `orders` left-joined to `verifications` and `verification_checks` |
| verifications whose `request_hash` differs from the order's | sorted order ids (expected empty) | `verifications` joined to `requests` |

## Reason codes

Added: `VERIFY_IN_PROGRESS`. All others unchanged (`HASH_MISMATCH`, `OUTPUTS_UNAVAILABLE`,
`INVALID_TRANSITION`, `INVALID_ACTOR`, `ORDER_NOT_FOUND` are reused).

## Transitions

Unchanged. `running -> delivered` and `running -> partial` gain `verify_order` as their only caller.
