# Contract: core operations

Check order for all three: actor (`INVALID_ACTOR`), order exists (`ORDER_NOT_FOUND`), status
(`INVALID_TRANSITION`). No lock or transaction is held across a runner call; every write re-reads the
order and its events and commits with the version it read.

Before a runner call that uses the sealed request, the request hash is checked (`HASH_MISMATCH`) and
the runner id looked up (`UNKNOWN_RUNNER`). One exception: when observe retries an owed teardown (or
times a run out) and the hash does not match, it still calls `cancel`, skips `release`, records
`teardown_incomplete` and returns normally.

**Shape of every operation that stops or releases** (as `dispatch` does): `_retrying(commit the
transition)`, then the runner calls outside any retry, then `_retrying(record the outcome)`, whose body
re-reads and writes nothing if `released` already exists. A conflict while recording never repeats the
transition or the runner call, and never turns a successful cancel into `INVALID_TRANSITION`.

## `observe_order(actor, order_id)`, actor `core`

Returns `{"status", "run", "last_activity"}`. `run` is `running`, `waiting`, `finished`, `failed`, `unknown`, (amended: A-001)
`unreadable` or `None`; `last_activity` is an ISO 8601 UTC string or `None`.

| Order | Does | `run` |
|---|---|---|
| `draft`, `sealed`, `launching` | refuses `INVALID_TRANSITION` | |
| `running`, run recorded finished | nothing, no runner call | `finished` |
| `running` | polls, then applies the FR-009 table | the poll's state, or `unreadable` |
| past `running`, owes teardown | `cancel`, `release`, records the result; never fails for them | `None` |
| past `running`, owes none | nothing, no runner call | `None` |

The decision to time out or fail is re-checked at commit: if the order is no longer `running`, or has
`run_finished`, no transition is made; if it now owes teardown, that is done instead. A `finished`
poll for an order cancelled meanwhile records nothing but the teardown.

## `get_outputs(actor, order_id)`, actor `core` or `operator`

`running` with the run recorded finished: returns `{"branch", "checkout"}` from `collect`
(`checkout` `None` when absent; `collect` may commit hand-made changes). Any other order: `INVALID_TRANSITION`. `collect` raises:
`OUTPUTS_UNAVAILABLE`. Writes nothing to the store.

## `teardown_order(actor, order_id)`, actor `core` or `operator`

| Order | Does |
|---|---|
| `running` with the run recorded finished | `release` |
| `failed` or `cancelled` with a handle | `cancel`, then `release` |
| anything else | `INVALID_TRANSITION` |

Already released: returns without a runner call or event. Success records `released` and returns the
order's status. A failed `cancel` records `stop_unconfirmed` and raises `STOP_UNCONFIRMED`; a failed
`release` records `teardown_incomplete` and raises `TEARDOWN_INCOMPLETE`.

## `cancel_order(actor, order_id)` (changed)

Commits `cancelled` exactly as today. If the order was `running`, then runs the teardown above and
raises its code on failure; the order stays `cancelled`. A `sealed` order calls no runner. The raised
`FactoryError` is built outside any `except` block, so no runner exception is chained to it.
