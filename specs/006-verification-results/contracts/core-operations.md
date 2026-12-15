# Contract: core operations

No lock or transaction is held across a runner or verifier call. Every write re-reads the order and
commits with the version it read.

## `verify_order(actor, order_id)`, actor `core` or `operator`

Returns the verification result (below). Refusals, in this order:

| # | Code | When |
|---|---|---|
| 1 | `INVALID_ACTOR` | actor not `core` or `operator` |
| 2 | `ORDER_NOT_FOUND` | unknown id |
| | (returns the stored result) | the order already has a verification: nothing else runs, no runner call, no event |
| 3 | `INVALID_TRANSITION` | not `running`, or `run_finished` not recorded |
| 4 | `OUTPUTS_UNAVAILABLE` | no verifier is configured (`verifier=None`); nothing stored, no claim |
| 5 | `VERIFY_IN_PROGRESS` | a live claim exists (step 3 of the flow takes the claim) |
| 6 | `HASH_MISMATCH` | the stored request no longer matches its hash; `collect` is not called |
| 7 | `OUTPUTS_UNAVAILABLE` | `collect` raised, reports no checkout, or the throwaway checkout could not be made |

Any refusal after the claim is taken releases it, so a refusal stores nothing.

Flow:

1. check actor, existence, stored verification (return it), then status and `run_finished`.
2. build the holder `{token, pid, started_at}` (a fresh random token; `process_identity` supplies pid and
   start time).
3. read the claim; if one exists decide `dead` (`holder_alive`, or the 4000 s rule with `stop_group` and
   `clean`), then `store.claim_verification(...)`: atomic re-check and claim; `VERIFY_IN_PROGRESS` or
   takeover (research R3). A claim also sweeps leftover throwaway directories (`clean`).
4. `_verified_request`, then `runner.collect(...)`; `head_sha` is the branch tip after `collect` returns,
   read through `verifier.head(...)` (NULL if the branch does not resolve).
5. `evaluate(predicate, branch, repo, base_sha, verifier, budget)` (research R7), running commands
   through the verifier with `seconds_left = total - elapsed since the claim`, and recording the
   command group in the claim through `on_group`.
6. `store.commit(order_id, record, event, version, verification=...)` in `_retrying`. On `StoreConflict`
   re-read: a stored verification wins and is returned; an order no longer `running` writes nothing,
   releases the claim and returns `{status, verification: None}`.
7. the throwaway checkout is removed (in a `finally` around step 5).

Result shape (fixed fields only, no text):

```json
{
  "order_id": "ord_...",
  "status": "delivered",
  "verification": {
    "outcome": "delivered",
    "head_sha": "<40 hex>",
    "started_at": "...", "finished_at": "...",
    "checks": [
      {"seq": 1, "kind": "branch", "ref": null, "outcome": "pass", "reason": null,
       "exit_code": null, "duration_ms": null, "found": null, "needed": null}
    ]
  }
}
```

## `get_verification(actor, order_id)`, actors `core`, `operator`, `model`

Read-only; the result carries exactly the fixed fields above (outcome, `head_sha`, times, checks), with
no hash-derived field, and a RED test pins that field list. Unknown id: `ORDER_NOT_FOUND`; other actor: `INVALID_ACTOR`. An order with no verification
returns `{order_id, status, verification: None}`.

## `teardown_order` (amended, 005 FR-014)

| Order | Does |
|---|---|
| `delivered` or `partial`, handle, no `released` event | `release` only (no `cancel`), records `released` |
| `running` (a verification can never exist while `running`) | refuses `INVALID_TRANSITION`, even when the run is finished; the old finished-run branch of `teardown_order` is removed |
| everything else | as 005 |

## `lifecycle.ALLOWED_ACTORS`

`verify_order`: `core`, `operator`. `get_verification`: `core`, `operator`, `model`.
