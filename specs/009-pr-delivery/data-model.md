# Data model: PR delivery, landing and usage

Every change adds tables or JSON keys and keeps existing rows (FR-022). Order status still comes only
from `lifecycle.TRANSITIONS`.

## Sealed request (no schema change)

| Key | Value | Layer |
|---|---|---|
| `toolchain_dirs` | list of absolute paths | 1a |
| `destination` | `{"repo": "owner/name", "base": "branch"}` or `"none"` | 1b |

Orders sealed earlier lack both: no toolchain directories beyond the system ones, and
`delivery=withheld:no_destination`.

## Schema v5 (layer 1b)

- `dispatch_tips(order_id PK, tips)`: JSON list of commit ids, written once at dispatch.
- `delivery_claims(order_id PK, token, holder_pid, holder_started_at, claimed_at)`: same takeover
  rules as verification claims except that only a dead holder is replaced; taken before any push, released or spent in one transaction.
- `deliveries(order_id PK, pr_number, pr_url, pushed_sha, draft, opened_at)`: write once.
  `opened_at` is the PR's creation time on the host.

Events: `pr_recorded` once; `delivery_withheld` with `{"code": …}`, once per distinct code per order.

## Schema v6 (layer 2)

- `landings(order_id PK, merged_at, head_sha, rescued, rescue_reason NULL)`: write once, except
  `rescue_reason`, which may change from NULL once and only when `rescued`.

Events: `landed`, `closed` (status changes), `rescue`, `rescue_reason`.

Lifecycle: `delivered|partial` → `landed|closed`; `partial → landed` is new.

## Schema v7 (layer 3)

- `ci_reads(order_id PK, read_at, checks)`: write once; `checks = 0` means `none`.
- `ci_checks(order_id, name, result, duration_ms)`: `result` in `pass|fail|pending|skipped`; a
  cancelled check is `fail`.

## Derived, never stored

| Value | From |
|---|---|
| agent wait | dispatch to last transcript entry, else observed finish; plus verification duration |
| review | `opened_at` to `merged_at` |
| Angel | created to merged, minus the two above; `unknown` if any part is missing or negative |
| factory share | `list_merged_prs` against `deliveries` of `landed` orders |
| usage | saved transcripts (research R8) |

## On disk

`<data dir>/delivery/<order id>.git`: bare repository holding the verified commit until the order is
`landed` or `closed`, so a later retry does not depend on Angel's branches. Mode 0700.
