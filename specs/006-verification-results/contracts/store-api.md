# Contract: store additions

Added to the seam set in `tests/contract/test_store_seam.py`. All writes are one `BEGIN IMMEDIATE`
transaction through the existing `_write`, with fault points named `<operation>:before` and `:after`.

| Method | Does | Raises |
|---|---|---|
| `commit(order_id, record, event, expected_version, request=None, *, verification=None)` | as today; with `verification` (keyword only) also inserts the verification and its checks and deletes the claim `WHERE token` (one row must go) | `StoreConflict` on a stale version, a lost claim token, or an existing verification; `STORE_IMMUTABLE` if the event is not `delivered`/`partial` or the status change is not `running -> delivered|partial` |
| `claim_verification(order_id, holder, now, dead, dead_token=None)` | atomically re-checks `running`, `run_finished` and no verification, then inserts or replaces the claim; `dead` was decided by the core before the transaction for the row it read (`dead_token` is that row's token), and is honoured only if the stored row's token still equals `dead_token` | `INVALID_TRANSITION`, `VERIFY_IN_PROGRESS`, `ORDER_NOT_FOUND` |
| `read_claim(order_id)` | the claim row or `None` (the core reads it, decides liveness, then claims) | |
| `record_command_group(order_id, token, pgid, started_at)` | sets the command group of the claim held by `token` | no-op if the token no longer holds |
| `release_claim(order_id, token)` | deletes the claim only if `token` matches; no-op otherwise | |
| `read_verification(order_id)` | the verification and its checks in `seq` order, or `None` | `ORDER_NOT_FOUND` |
| `count_by_verification_outcome()` | `{delivered, partial}`, both always present | |
| `failed_checks_by_kind_reason()` | sorted list of `{kind, reason, count}` for `fail` and `not_evaluated` | |
| `delivered_without_clean_verification()` | sorted order ids | |
| `verification_hash_mismatches()` | sorted order ids | |

`verification` is a dict with `token` (the claim token), `request_hash`, `head_sha`, `outcome`,
`started_at`, `finished_at` and `checks`, a list of dicts with `seq`, `kind`, `ref`, `outcome`,
`reason`, `exit_code`, `duration_ms`, `found`, `needed`.

`holder` is `{"token": str, "pid": int, "started_at": int | str | None}`; `now` is an aware UTC datetime
from the core's injectable clock; `dead` is a plain boolean and `dead_token` the token of the claim row
the core read (the `holder` token is the new claimant's), never a callable, so nothing blocks or spawns
inside the transaction. `read_claim` returns a dict keyed by the `verify_claims` column names.

`VERIFY_IN_PROGRESS` is added to `ReasonCode` in PR 1 with this API. New store code and docstrings avoid
the words `tests/contract/test_store_seam.py` forbids (`reconcile`, `last_commit`, `recovered`,
`write_request`, `order.lock`).

Migration: `_ensure_ready` runs `_SCHEMA_V2` on a version 1 store in the one `BEGIN EXCLUSIVE` it already
takes (research R1); fault points `migrate:before`, `migrate:after`. Version 0 with tables, a missing
application id and any other mismatch stay `STORE_CORRUPT`; a version above 2 stays
`STORE_SCHEMA_UNSUPPORTED`.
