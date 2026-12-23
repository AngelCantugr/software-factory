# Contract: CLI output

Existing fields and their order are unchanged; new ones follow them.

## `sf order new`, `sf order seal`

| Field | Value | Layer |
|---|---|---|
| `toolchain_dirs` | list or `none` | 1a |
| `destination` | `owner/name#base` or `none` | 1b |
| `ci_listed` | `true` or `false` | 1b |

## `sf order status ID`

| Field | When | Layer |
|---|---|---|
| `verification=confinement_unavailable` with `next=run_sf_outside_sandbox` | see confinement contract | 1a |
| `verification=processes_left` with `next=retry` | see confinement contract | 1a |
| `delivery=ready\|draft\|none\|in_progress\|withheld:<code>` | order has a verdict or ended | 1b |
| `pr=<url>` | a PR is recorded | 1b |
| `next=retry\|new_order` | delivery withheld (FR-007) | 1b |
| `landing=other_base\|unknown` | PR merged elsewhere, or unreadable | 2 |
| `rescue_reason=needed\|<reason>` | a rescue exists | 2 |

`--rescue-reason intent|test|context|env|skip` (layer 2). Refusals: `INVALID_FIELD`, `NO_RESCUE`,
`REASON_ALREADY_SET`; they change nothing.

`in_progress`: another call holds the delivery claim. A failed local copy is
`withheld:local_copy_failed` with `next=retry`. When the remote cannot be read, the host code is
printed unless a code that needs no remote already applies.

`order new` and `order seal` refuse a repository with a git filter: `GIT_FILTER_UNSUPPORTED`.

## `sf report week`

Per period, prefixed `this_week_` and `last_week_` as today.

| Field | Example | Layer |
|---|---|---|
| `factory_share` | `2/5 40%`, `n/a`, `unknown` | 2 |
| `rescues`, `rescues_delivered`, `rescues_partial` | `1/4` | 2 |
| `rescues_by_reason` | `test=1 unset=0` | 2 |
| `agent_wait_minutes`, `review_minutes`, `angel_minutes` | `35`, `60`, `25` | 2 |
| `wait_unknown_orders` | `0` | 2 |
| `largest_wait` | `review` | 2 |
| `usage` | per dispatched order: turns, compactions, agent minutes, input, output, cache read, cache write; `n/a`, `unknown` | 3 |
| `top_failing_checks` | up to five `name=count`, or `none` | 3 |
