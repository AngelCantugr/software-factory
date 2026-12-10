# Contract: store additions

Added to the seam set in `tests/contract/test_store_seam.py`. All writes are one `BEGIN IMMEDIATE`
transaction through the existing `_write`, with fault points named `<operation>:before` and `:after`.

| Method | Does | Raises |
|---|---|---|
| `commit(order_id, record, event, expected_version, request=None, verification=None)` | as today; with `verification` also inserts the verification and its checks and deletes the claim | `StoreConflict` on a stale version; `STORE_IMMUTABLE` if the event is not `delivered`/`partial`, the status change is not `running -> delivered|partial`, or a verification already exists |
| `claim_verification(order_id, holder, now, is_dead)` | atomically re-checks `running`, `run_finished` and no verification, then inserts or replaces the claim | `INVALID_TRANSITION`, `VERIFY_IN_PROGRESS`, `ORDER_NOT_FOUND` |
| `release_claim(order_id, holder)` | deletes the claim only if it is held by `holder` (pid and start); no-op otherwise | |
| `read_verification(order_id)` | the verification and its checks in `seq` order, or `None` | `ORDER_NOT_FOUND` |
| `count_by_verification_outcome()` | `{delivered, partial}`, both always present | |
| `failed_checks_by_kind_reason()` | sorted list of `{kind, reason, count}` for `fail` and `not_evaluated` | |
| `delivered_without_clean_verification()` | sorted order ids | |
| `verification_hash_mismatches()` | sorted order ids | |

`holder` is `{"pid": int, "started_at": int | str | None}`; `now` is an aware UTC datetime from the
core's injectable clock; `is_dead(row) -> bool` must not block.

Migration: `_ensure_ready` migrates version 1 to 2 in the one `BEGIN EXCLUSIVE` it already takes
(research R1); fault points `migrate:before`, `migrate:after`.
