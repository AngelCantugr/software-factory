# Data model: Claude Local Runner

No new store table, no schema change. Everything below is either a value inside the existing sealed
`launch_description`, a handle string the core already stores, or a file under the factory-owned root.

## Launch args (inside the sealed `launch_description`, runner id `claude@local`)

| Field | Type | Rule |
|---|---|---|
| `model` | string | existing core rule (non-empty); passed as `--model` |
| `args.brief` | string | non-empty; the session prompt; scanned at seal with the rest of `launch_description` |
| `args.repo` | string | absolute path of an existing git repository |
| `args.base_sha` | string | 40 lowercase hex, an existing commit of `repo` |
| `args.branch` | string | MUST equal `factory/<order_id>` |
| `args.permission_mode` | string | one of `acceptEdits`, `dontAsk`, `plan` (each confirmed by T001 to run without a terminal); never `bypassPermissions`, `auto` or `manual` |
| `args.max_budget_cents` | integer (not a bool, never a float: the core's `check_sealed_values` refuses every float) | 1 to 500; the adapter converts to dollars for `--max-budget-usd` |

Any other key, a non-object `args`, a `bool` where a number is expected: refused at launch.

## Handle

The short `id` (8 hex characters) the CLI assigns to the `--bg` session, as printed by `claude --bg` and
shown in `claude agents --json`. Stored by the core in the order's `response.handle`; compared for
equality only. The session name is `factory/<order_id>`.

## Factory-owned root

`<SF_RUNNER_ROOT>` (default `~/.software-factory/runners`, mode 0700, outside the store directory).

```
<root>/<order_id>/receipt.json   mode 0600: {"order_id", "handle", "base_sha"}
<root>/<order_id>/work/          the git worktree on factory/<order_id>
```

## State transitions

None added. The runner has no state machine; the core's existing `launching -> running | failed`
and `late_handle` carry it.

## Failure surface

One exception class, `RunnerError`, raised with no arguments, outside any `except` block. The core maps
it to `LAUNCH_OUTCOME_UNKNOWN` (launch) or `resolution_inconclusive` (lookup).
