# Contract: Order core operations

The core's public surface is `software_factory.core.OrderCore`, imported only by tests in this
feature (FR-018). The gateway feature will wrap it. Signatures are a contract, not implementation.

## Construction

```text
OrderCore(store_root, runners, *, clock=utc_now, ids=random_order_id, launch_grace=60s)
```

- `store_root`: directory of the order book; created 0700 if absent; a symlink is
  `UNSAFE_STORE_PATH`.
- `runners`: mapping of `runner_id` to a `Runner`. Seal refuses an id not in it
  (`UNKNOWN_RUNNER`); dispatch re-checks before any commit.
- `clock`, `ids`, `launch_grace`: injectable for deterministic tests.

## Operations

Every operation takes `actor` and checks it first (`INVALID_ACTOR`). Every `order_id` is checked
against `^ord_[0-9a-f]{16}$` before any file is touched (`ORDER_NOT_FOUND`). All failures raise
`FactoryError` with a `code` and fixed fields only.

| Operation | Allowed actors | Input | Result | Refusals, in check order |
|---|---|---|---|---|
| `create_order` | `model`, `operator` | draft fields (FR-001 names only) | order id; status `draft` | `INVALID_ACTOR`, `INVALID_FIELD` (unknown field name) |
| `update_draft` | `model`, `operator` | order id, draft fields (FR-001 names only) | draft updated | `INVALID_ACTOR`, `ORDER_NOT_FOUND`, `ORDER_SEALED` (any status other than `draft`), `INVALID_FIELD` (unknown field name) |
| `seal_order` | `model`, `operator` | order id | `request_hash`; status `sealed` | `INVALID_ACTOR`, `ORDER_NOT_FOUND`, `INVALID_TRANSITION`, `MISSING_FIELD`, `INVALID_FIELD`, `UNKNOWN_RUNNER`, `SECRET_IN_BRIEF` |
| `dispatch` | `operator` | order id, approval signal `{request_hash}` | status `launching` or `running` | `INVALID_ACTOR`, `ORDER_NOT_FOUND`, `ORDER_CANCELLED`, `NOT_SEALED`, `ALREADY_DISPATCHED`, `UNKNOWN_RUNNER`, `HASH_MISMATCH`, `APPROVAL_REQUIRED` |
| `resolve` | `core` | order id | status `running`, `failed` or unchanged | `INVALID_ACTOR`, `ORDER_NOT_FOUND`, `INVALID_TRANSITION` |
| `cancel_order` | `model`, `operator` | order id | status `cancelled` | `INVALID_ACTOR`, `ORDER_NOT_FOUND`, `INVALID_TRANSITION` |
| `get_order` | any | order id | order summary (fixed fields) | `INVALID_ACTOR`, `ORDER_NOT_FOUND` |
| `get_events` | any | order id | events in `seq` order | `INVALID_ACTOR`, `ORDER_NOT_FOUND` |
| `list_orders` | any | optional `status`, optional `repo` | `{order_id, repo, status, updated_at}` list | `INVALID_ACTOR`, `INVALID_FILTER` |

`INVALID_ACTOR` and `UNKNOWN_RUNNER` in dispatch are plan-level additions around the FR-019 order.

Rules for every operation:

- Only `dispatch` has an approval parameter and only it writes an approval (FR-009). Draft field
  dictionaries accept only FR-001 names, so an `approval` key is `INVALID_FIELD`. A contract test
  enumerates `OrderCore`'s public methods (no leading underscore) and fails if any method other
  than `dispatch` has an approval parameter; a method added later is covered automatically.
- A refusal leaves `request.json` and `order.json` unchanged. A refused dispatch of an existing
  order (including `INVALID_ACTOR`) appends one `dispatch_refused` event with actor `core`; every
  other refusal appends none (SC-004). `ORDER_NOT_FOUND` writes nothing.
- Read operations never write, including reconcile.
- Outputs are fixed fields. No runner text is returned or stored.

## Runner interface

| Method | Input | Returns | Core treats any exception as |
|---|---|---|---|
| `launch` | order id, sealed launch description | handle (opaque string) | unknown outcome: order stays `launching`, `launch_outcome_unknown` event |
| `lookup` | order id | handle, or `None` when no launch exists | inconclusive: order stays `launching`, `resolution_inconclusive` event |

The core calls `launch` at most once per order and `lookup` only from `resolve`, and only once the
in-flight marker has expired (research R5). Exception text never crosses the port. Adapters MUST
make a launch findable by order id once `launch` returns.

## Entry points (negative contract)

The project declares no console script, GUI script or entry point, has no `__main__.py`, and
imports no server or MCP module. `find_entry_points()` detects each case and a contract test runs
it on the repository (FR-018).
