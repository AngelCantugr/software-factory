# Contract: Store operations (`SqliteStore`)

The public surface of `software_factory.sqlite_store.SqliteStore`, used by `OrderCore` and by tests. Signatures
are a contract, not implementation. Nothing here is reachable from a model session (FR-016).

## Construction

```text
SqliteStore(store_root, *, ids=..., clock=utc_now, wait_seconds=5, fault=None)
```

- `store_root`: directory; created 0700 if absent; the file is `<root>/factory.db`.
- `wait_seconds`: how long a writer waits for the store; non-positive is `INVALID_FIELD`.
- `fault`: test hook called with a point name before and after each commit; `None` in production.
- Opening runs R3's checks and never appends an event. The store is a context manager with `close()`; the core is the only source of order ids (a duplicate id is an internal `IdCollision` and the core draws again).
  Refusals: `UNSAFE_STORE_PATH`, `STORE_SCHEMA_UNSUPPORTED`, `STORE_CORRUPT`.

## Operations

| Operation | Input | Result | Refusals |
|---|---|---|---|
| `create_order` | record dict (the core supplies the id it drew, or the store draws one) and the `created` event | order id | `UNSAFE_STORE_PATH` after repeated id collisions, `STORE_BUSY` |
| `read_order` | order id | record dict | `ORDER_NOT_FOUND` |
| `list_order_ids` | none | sorted ids | |
| `commit` | order id, record dict, event, `expected_version`, optional `request` (written in the same transaction; used by seal) | the stored record (`version+1`) | `ORDER_NOT_FOUND`, `StoreConflict` (internal, see R5), `ALREADY_DISPATCHED` (second approval/attempt), `STORE_IMMUTABLE`, `STORE_BUSY`, `STORE_WRITE_FAILED` |
| `append_event` | order id, event, `expected_version` | the stored event (with `seq`) | `ORDER_NOT_FOUND`, `StoreConflict`, `STORE_BUSY` |
| `clear_marker` | order id, `expected_version` | none; clears the launch marker, no event, no `version` change | `ORDER_NOT_FOUND`, `StoreConflict`, `STORE_BUSY` |
| `read_events` | order id | events in `seq` order | `ORDER_NOT_FOUND` |
| `read_request` | order id | request dict | `ORDER_NOT_FOUND`, `HASH_MISMATCH` when the stored body is not valid JSON or not an object |

| `count_created` | `start`, `end`, optional `repo` | int | `INVALID_FILTER` |
| `count_by_status` | none | `{status: int}` | |
| `unapproved_dispatches` | none | sorted list of order ids | |
| `repeated_dispatches` | none | sorted list of order ids | |
| `export_events` | stream, optional order id | none | `ORDER_NOT_FOUND` |

Rules for every operation:

- Each write (`create_order`, `commit`, `append_event`, `clear_marker`) is one all-or-nothing,
  durable step; a refusal changes no row (FR-017).
- `commit` writes the order change and its one event together; there is no separate event call
  after it, and no `reconcile` or `lock`. `commit` sets the launch marker only for a `dispatched`
  event and replaces a response only for a `late_handle` event. The PR 1 file store also offers
  `write_request` as the seam; the new store does not.
- The store never returns or stores runner text.
- A busy store (wait exceeded) is `STORE_BUSY` and writes nothing, not even `dispatch_refused`.

## Event line (export and `read_events`)

Keys, in this order: `order_id`, `seq`, `version`, `type`, `actor`, `reason`, `from_status`,
`to_status`, `at`, plus `request_hash` and `approval_source` on `dispatched` events. The same
fields `get_events` returns in 001, minus `recovered`.
