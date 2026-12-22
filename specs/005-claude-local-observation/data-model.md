# Data model: Claude Local Observation

No new table, column or schema version.

## Sealed request

`launch_description.time_limit_seconds`: integer (not boolean), 1 to 86400. Written as 21600 when the
draft has none. Covered by `request_hash`. A request sealed before this feature has no key and is
treated as 21600.

## Runner values (`runner.py`)

| Type | Fields |
|---|---|
| `Poll` | `state`: `running`, `waiting`, `finished`, `failed` or `unknown`; `last_activity`: aware UTC `datetime` or `None` | (amended: A-005)
| `Outputs` | `branch`: str; `checkout`: str or `None` (absent) |

The core treats runner values as untrusted: a `state` outside the four, or a value that is not a
`Poll`, counts as an unreadable poll; a `last_activity` that is not an aware `datetime` counts as none.

## Events

All carry `from_status == to_status` except the two transitions, and no free text.

| Type | Written when | At most |
|---|---|---|
| `run_finished` | first `finished` poll with a successful `collect`, status `running` | once |
| `failed` (reason `RUN_TIMED_OUT` or `RUN_FAILED`) | observation, status `running`, no `run_finished` | once |
| `cancelled` | as today | once |
| `released` | `cancel` (where required) and `release` both returned | once |
| `stop_unconfirmed` (reason `STOP_UNCONFIRMED`) | `cancel` raised | once |
| `teardown_incomplete` (reason `TEARDOWN_INCOMPLETE`) | `release` raised | once |

`stop_unconfirmed` and `teardown_incomplete` are not written after `released`.

## Derived state (read from events, never stored)

| Question | Rule |
|---|---|
| run finished? | a `run_finished` event exists |
| released? | a `released` event exists |
| owes teardown? | not released, has a handle, and the events hold a `cancelled`, or a `failed` with `RUN_TIMED_OUT`, or a `late_handle` whose `from_status` is `failed`, `cancelled` or `closed` (history, not current status, so a later `closed` still owes it) |

## Transitions

The table is unchanged. New callers of existing rows: `running -> failed` (observe), and
`running -> cancelled` now also stops the session.

## Reason codes

Added: `RUN_TIMED_OUT`, `RUN_FAILED`, `STOP_UNCONFIRMED`, `TEARDOWN_INCOMPLETE`,
`OUTPUTS_UNAVAILABLE`.
