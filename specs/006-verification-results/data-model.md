# Data Model: Verification and Result Storage

Schema version 2. Tables, columns and enforcement are added to `factory.db`; nothing existing changes.
Field meanings for orders, requests, approvals, attempts, responses and events are 002's.

## Tables

| Table | Key | Columns | Enforced by the store |
|---|---|---|---|
| `verifications` | `order_id` (FK `orders`) | `request_hash`, `head_sha` (NULL only when the branch did not resolve), `outcome` (`CHECK` in `delivered`, `partial`), `started_at`, `finished_at` | no update, no delete, no replace (`STORE_IMMUTABLE`); written only by a `commit` carrying `verification=` |
| `verification_checks` | `(order_id, seq)` (FK `verifications`) | `kind`, `ref`, `outcome`, `reason`, `exit_code`, `duration_ms`, `found`, `needed` | no update, no delete, no replace; `kind` and `outcome` `CHECK`ed to the closed sets below; `reason` NULL if and only if `outcome` is `pass` (`CHECK`) |
| `verify_claims` | `order_id` (FK `orders`) | `token` (random per call), `holder_pid`, `holder_started_at` (integer ticks or text, NULL if unreadable), `claimed_at`, `command_pgid` and `command_started_at` (NULL until a command runs) | the only mutable table; no immutability trigger; at most one row per order; deleted only by the verification commit (matching `token`) or `release_claim` (matching `token`) or a takeover |

Triggers: `verifications` and `verification_checks` refuse update, delete and replace (`STORE_IMMUTABLE`);
`orders_verdict_needs_verification` refuses an update to `delivered` or `partial` with no matching
verification row; `checks_only_while_running` refuses an insert into `verification_checks` when the
order is not `running`.

Indexes: `verifications(outcome)`, `verification_checks(kind, reason)`.

`ref` is the `verify` index (as text), the task id as sealed, the escaped path of a `scope` `fail` row that
names one (008 FR-012), or NULL. `found` and `needed` are set for `commits`; `found` is also set on the
`scope` `fail` rows that name a path (the total number of offending paths). Neither is set anywhere else.
`exit_code` and `duration_ms` are set for `verify` rows that ran. (amended: contracts A-008)

## Closed sets

| Set | Values |
|---|---|
| `kind` | `branch`, `commits`, `verify`, `task`, `report`, `pr`, `scope` | (amended: contracts A-004)
| `outcome` (check) | `pass`, `fail`, `skipped`, `not_evaluated` |
| `reason` | `branch_mismatch`, `branch_missing`, `too_few_commits`, `base_not_ancestor`, `wrong_exit_code`, `timed_out`, `not_started`, `invalid_predicate`, `task_absent`, `task_unchecked`, `task_file_absent`, `report_missing`, `report_empty`, `unsafe_path`, `check_error`, `branch_failed`, `commits_failed`, `no_git_host`, `pr_optional`, `protected_path_changed`, `test_removed` |

| Reason | Kinds it can appear on | Outcome |
|---|---|---|
| `branch_mismatch`, `branch_missing` | `branch` | `fail` |
| `too_few_commits`, `base_not_ancestor` | `commits` | `fail` |
| `wrong_exit_code`, `not_started` | `verify` | `fail` |
| `timed_out` | `verify` | `fail` |
| `task_absent`, `task_unchecked`, `task_file_absent` | `task` | `fail` |
| `report_missing`, `report_empty` | `report` | `fail` |
| `unsafe_path` | `task`, `report` | `fail` |
| `protected_path_changed`, `test_removed` | `scope` | `fail` | (amended: contracts A-006)
| `invalid_predicate`, `check_error` | any | `fail` (`invalid_predicate` covers an unsplittable `cmd` and a non-integer `expect`) |
| `branch_failed`, `commits_failed` | `commits`, `verify`, `task`, `report`, `scope` | `not_evaluated` | (amended: contracts A-007)
| `no_git_host` | `pr` | `not_evaluated` |
| `pr_optional` | `pr` | `skipped` |

## Precedence: what an earlier failure does to a later row

A row is **valid** when its predicate part is well formed. Cells give the stored outcome and reason.

| Row kind | branch failed | commits failed (branch ok) | neither failed |
|---|---|---|---|
| `commits` | `not_evaluated` `branch_failed` | evaluated (valid) or `fail` `invalid_predicate` | evaluated or `fail` `invalid_predicate` |
| `verify` (valid) | `not_evaluated` `branch_failed` | `not_evaluated` `commits_failed` | evaluated |
| `verify` (invalid) | `not_evaluated` `branch_failed` | `not_evaluated` `commits_failed` | `fail` `invalid_predicate` |
| `task` (valid) | `not_evaluated` `branch_failed` | evaluated | evaluated |
| `task` (invalid) | `not_evaluated` `branch_failed` | `fail` `invalid_predicate` | `fail` `invalid_predicate` |
| `report` (valid) | `not_evaluated` `branch_failed` | evaluated | evaluated |
| `report` (invalid) | `not_evaluated` `branch_failed` | `fail` `invalid_predicate` | `fail` `invalid_predicate` |
| `pr` | by the predicate (`pr_optional` or `no_git_host`); an invalid `pr` is `fail` `invalid_predicate` | same | same |

A non-list `verify` or `tasks` stores one row of that kind, `ref` NULL, treated as invalid. A
`run_commands` that raises (the checkout could not be made) stores nothing and refuses
`OUTPUTS_UNAVAILABLE`; only a read that raises on its own row is `check_error`.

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
| row count of a verification | 1 + 1 + `verify` entries (or 1 if not a list) + task ids (or 1 if not a list) + 1 + 1, + 1 `settings` row when the outputs report it (007), + the `scope` rows (1, or 1 per offending path up to 100) | (amended: contracts A-009)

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
