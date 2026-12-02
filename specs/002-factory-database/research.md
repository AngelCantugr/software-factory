# Research: Factory Database (Order Store Migration)

Decisions that resolve the plan's Technical Context. Each one cites the spec requirement or
exploration decision it follows. Items marked `[unverified]` are checked by a named task, not
assumed.

## R1. Engine and dependencies

- **Decision**: the standard library's `sqlite3`, no new runtime dependency. The dev environment has
  SQLite 3.53.1. The code needs WAL, partial triggers and `CHECK` constraints only, so SQLite 3.38 or newer is required (built-in JSON functions for question (c)); a test asserts the running version. `requests.body` has no JSON `CHECK`, so a tampered non-object body can be planted and question (c) does not raise on it.
- **Rationale**: exploration D-001; constitution VIII (stay small). Postgres (E-003) and a file
  store plus projection (E-004) were dropped there with reasons.
- **Alternatives**: an ORM or `apsw` (rejected: a dependency for no gain at hundreds of orders).

## R2. Connection settings

- **Decision**: every connection runs `PRAGMA journal_mode=WAL`, `synchronous=FULL`,
  `foreign_keys=ON`, `trusted_schema=OFF`, `busy_timeout=<wait_ms>`, and on macOS (`sys.platform == 'darwin'`) `fullfsync=ON` and `checkpoint_fullfsync=ON` (plain `fsync` there does not flush the drive cache); a test reads every pragma back, with `isolation_level=None`
  (explicit `BEGIN IMMEDIATE`/`COMMIT`). One connection per thread, kept in a thread-local; a
  connection is never shared across threads or inherited across `fork`. `SqliteStore` has `close()` and is a context manager (close checkpoints the WAL). Every multi-table read (`read_order`, the questions, `export_events`) runs in one `BEGIN DEFERRED` read transaction so it cannot tear.
- **Rationale**: FR-002 needs durability when the call returns. `synchronous=NORMAL` in WAL mode can
  lose the most recent commits on power loss, so it is not allowed. The tests can only kill the
  process (`os._exit`), which `NORMAL` also survives; the setting is a property reviewed in code
  and asserted by a test reading the pragma back.
- **Alternatives**: rollback-journal mode (rejected: readers block writers, slower, no gain).

## R3. Opening safely (FR-010, FR-011, SC-008)

- **Decision**: open in this order, writing nothing until every check passes:
  1. Open the store root with the existing `O_NOFOLLOW` directory-descriptor walk (kept from
     001's `Store._open_root`); a symlink anywhere is `UNSAFE_STORE_PATH`.
  2. `lstat` `factory.db`, `factory.db-journal`, `factory.db-wal` and `factory.db-shm` relative to that descriptor:
     a symlink or a mode with any group/other bit is `UNSAFE_STORE_PATH`.
  3. If `factory.db` is absent, create it with `O_CREAT|O_EXCL|O_NOFOLLOW`, mode `0600`, then
     initialise (R4). If it exists with size 0, initialise it. Otherwise read its first 100 bytes
     through the descriptor and check: the 16-byte magic `SQLite format 3\0`, then
     `application_id` (offset 68) equals the factory constant, else `STORE_CORRUPT`; then
     `user_version` (offset 60) greater than the supported version is
     `STORE_SCHEMA_UNSUPPORTED`.
  4. Only then connect with `sqlite3.connect(file:...?mode=rw, uri=True)`. After connecting, `lstat` the path again and compare `(st_dev, st_ino)` with the descriptor opened in step 3; a mismatch is `UNSAFE_STORE_PATH`. Then, under `BEGIN EXCLUSIVE`, re-read `application_id`, `user_version` and `sqlite_master`: an empty store (no tables, ids zero, which is what a hot journal rolls back to) is initialised (R4); ids present with the tables missing is `STORE_CORRUPT`.
- **Accepted window**: Python 3.12 exposes no `SQLITE_OPEN_NOFOLLOW`, so SQLite's own open and later `-wal`/`-shm` creation go by path. A same-user process that swaps a symlink in between is not stopped; the post-connect identity check narrows it. Accepted for a single-operator machine and recorded in the plan's Complexity Tracking.
- **Rationale**: SC-008 requires a refused open to leave the main file byte-identical and create no
  `-wal`/`-shm`; reading the header ourselves avoids connecting at all. Because a header read
  could miss data still in the WAL, initialisation (R4) makes the header authoritative from the
  first durable moment, and any later schema bump MUST checkpoint (R12).
- **Verified by spikes (2026-12-02, SQLite 3.53.1, ext4)**:
  - *T-header*: bytes 60 and 68 are current when read without connecting after initialisation and after a close. After an ordinary WAL write they stay current for the values init set. A later `user_version` bump made while connections are open stays in the WAL and is not visible in the main file until a checkpoint (the header read showed the old value until `close()`), so R12's rule stands: a schema bump MUST checkpoint.
  - *T-perm*: with umask 022 and with umask 000, `-wal` and `-shm` came up `0600`, copied from the main file. The store still `chmod`s any broad side file after connecting, by path (a test pins it under umask 0).
  - *Hot journal*: a killed first transaction can leave the main file with an unwritten header and a non-empty `-journal`. The pre-connect header check is therefore skipped when a non-empty journal exists, and the decision is made after connecting (step 4).
  - *POSIX locks*: closing any descriptor of a file drops the locks SQLite holds on it in the same process. The store never opens `-wal` or `-shm` (path `chmod` only; a first version that did crashed a racing process with SIGBUS). The one remaining open of `factory.db` is the header read in `__init__`; opening a second store on the same file in a process that has a transaction in flight on another thread can drop that transaction's lock, so stores are opened before work starts (the core opens one at construction).
## R4. Initialisation

- **Decision**: a new or zero-length file is initialised in one transaction in rollback-journal
  mode: create the tables, indexes and triggers of the data model, set `application_id` and
  `user_version=1`, commit; then `PRAGMA journal_mode=WAL`. A crash before the commit leaves a file
  with no factory marker and no tables, which the next open sees as zero-length (SQLite writes the
  header only at commit) or rolls back via the hot journal, then initialises again.
- **Initialisation is idempotent under contention**: it takes `BEGIN EXCLUSIVE`, re-checks `sqlite_master`, and uses `CREATE ... IF NOT EXISTS`, so two processes opening a fresh root both succeed. A file with size > 0 and no tables is initialised only when its ids are zero (R3 step 4).
- **Rationale**: header authoritative from the first commit (R3), and no half-initialised store.

## R5. Concurrency without `flock` (FR-007, FR-008)

- **Decision**: replace 001's per-order `flock` with optimistic concurrency on the order's
  `version`. `commit` and `append_event` run inside `BEGIN IMMEDIATE`; `commit` carries
  `expected_version`, updates `orders` with `WHERE version = expected_version`, and a mismatch
  raises an internal `StoreConflict` (not a reason code). The core's read-check-commit sequence is
  wrapped in one retry helper: on `StoreConflict` it re-reads and re-checks from the top, up to 5
  times under one deadline of `wait_seconds`, then refuses with `STORE_BUSY`; the number of
  retries is counted in a counter tests can read. `append_event` carries `expected_version` too,
  so an event-only append (`dispatch_refused`, `resolution_inconclusive`) is checked against the
  version the caller read, and a loser whose view went stale re-reads and refuses again. Dispatch's
  two phases are wrapped separately and the helper never wraps `runner.launch`; if phase 2 cannot
  store the handle (busy or conflict exhausted) the caller gets `LAUNCH_OUTCOME_UNKNOWN`, the order
  stays `launching` and `resolve` finds it. `StoreConflict` lives in `errors.py`. A loser of a dispatch race therefore re-reads
  `launching` and refuses `ALREADY_DISPATCHED`, the same outcome as 001.
- **Rationale**: a lock that spans several commits would make FR-002's "durable when the call
  returns" false for the first commit. The `UNIQUE`/primary-key constraints of R7 stay the last
  line of defence if a check is ever missed.
- **Alternatives**: hold `BEGIN IMMEDIATE` across the whole operation (rejected: one big
  transaction defers durability and holds the writer lock across runner-free but multi-commit
  regions); an `order_locks` table (rejected: a lock that survives a crash needs a lease, which is
  more machinery than a version check).
- **Risk**: the retry loop touches every core operation. Mitigated by doing it in the seam layer
  (PR 1) on the file store first: core stops calling `lock`, the file store's `commit` and `append_event` check `expected_version` under their own flock, and `reconcile` and `last_commit` stay inside the file store until PR 4 (`last_commit` derived from the event argument). A test forces a `StoreConflict` and asserts exactly one retry.

## R6. Immutability by trigger (FR-004, FR-005)

- **Decision**: `BEFORE UPDATE` and `BEFORE DELETE` triggers on `events` raise
  `RAISE(ABORT, 'STORE_IMMUTABLE')`; `BEFORE UPDATE`/`DELETE` on `requests` raise the same when the
  owning order's status is not `draft`; `BEFORE DELETE` on `orders`, `approvals`, `attempts` and
  `responses` raise it too. The store maps an `IntegrityError` whose message starts with a known
  token (`STORE_IMMUTABLE`) to the reason code; any other `IntegrityError` is mapped by constraint
  (R7); `OperationalError` for a full disk or read-only file is `STORE_WRITE_FAILED`; nothing is
  surfaced as free text. No write uses `REPLACE` (it skips `DELETE` triggers); `BEFORE INSERT`
  guards on `requests` (order not `draft`) close that route, and a test tries `REPLACE` on `events` and `requests` through a raw connection.
- **Rationale**: defence in depth. Honest limit, stated in the exploration: anyone who can open the
  file can drop a trigger, exactly as anyone could edit `events.jsonl` before. A hash chain that
  would detect that is deferred (D-003).

## R7. One approval, one attempt, frozen response (FR-006)

- **Decision**: `approvals(order_id PRIMARY KEY)`, `attempts(order_id PRIMARY KEY)`,
  `responses(order_id PRIMARY KEY)`; a primary-key violation maps to `ALREADY_DISPATCHED` for
  approvals and attempts. A `responses` row is replaced only by a `commit` whose event type is `late_handle`, which stores the earlier handle in that event's `extra` (001 behaviour, `test_dispatch_launch.py`); the store enforces the rule in code, not in a trigger. `commit` maps the record dict onto the side tables as: a row equal to the stored one is a no-op, a new row is inserted, a different `approvals` or `attempts` row is refused with `ALREADY_DISPATCHED`, a different `responses` row is allowed only on `late_handle`, and the attempt's marker is written only by the `dispatched` commit. A test commits launching, then running, then cancelled.
- **Marker clearing**: `clear_marker(order_id, expected_version)` is the one write with no event and no `version` change; it only sets `attempts.marker` to NULL.
- **Seal**: `commit(..., request=...)` writes the sealed request in the same transaction as the seal; `write_request` exists only on the file store as the PR 1 seam.
- **Rationale**: consume-once becomes structural, so it holds even if a core check is skipped.

## R8. Time and ranges (FR-012)

- **Decision**: `orders` stores `created_at` as the core's ISO 8601 string (what `get_order`
  returns) and `created_ts`, integer microseconds since the epoch, computed by the store from the
  aware datetime. Range questions compare `created_ts`. Bounds are parsed with
  `datetime.fromisoformat`, require an explicit offset, and are normalised to UTC; `[start, end)`
  is `created_ts >= start AND created_ts < end`.
- **Rationale**: ISO strings with and without a fractional part do not compare reliably as text.

## R9. Events (FR-004, FR-013)

- **Decision**: `events(order_id, seq, version, type, actor, reason, from_status, to_status, at,
  request_hash, approval_source, extra)`, primary key `(order_id, seq)`. `seq` is
  `COALESCE(MAX(seq),0)+1` computed inside the `BEGIN IMMEDIATE` transaction, so it is gap-free and
  unique. `recovered` is dropped. The event types are 001's, including `draft_updated`, which 001's list omitted; the column is not a closed `CHECK`. `get_events` and the export return the columns of 001's event
  fields (`specs/001-order-core/contracts/core-api.md`) in that key order; `extra` holds nothing in
  this feature and is a reserved JSON column for later event types.
- **Rationale**: columns make questions (c) and (d) of FR-012 plain SQL.

## R10. Crash tests

- **Decision**: crash points are tested as in 001 (research R10 there): a `spawn` child runs one
  operation and exits with `os._exit` at a named point injected through a `fault` callable the
  store accepts and calls before and after each commit; the parent reopens the store and checks the
  invariants of SC-001. Dispatch keeps its three points; every other write operation is killed
  immediately before and after its commit. Process-level kill does not model power loss; that is
  stated, and R2's `synchronous=FULL` is reviewed rather than tested.
- **Reaching the hook through the core**: `OrderCore(..., store_options=None)` forwards `wait_seconds` and `fault` to the store; crash helpers pass them in the spawn child (the 001 helpers patched `os.replace`, which goes away). Kill points: every write operation before and after its commit, `clear_marker` before and after, and initialisation before and after its commit.
- **Tamper and plant helper**: `tests/support/raw_db.py` opens a raw `sqlite3` connection, drops the named trigger on its own copy, and edits a sealed request or plants a `dispatched` event, so SC-004 and SC-007 can run.
- **Load**: SC-002 raises `wait_seconds` for its test and asserts the set of acceptable refusals.
- **Rationale**: SC-001, SC-002.

## R11. Reason codes added

- **Decision**: `STORE_IMMUTABLE`, `STORE_BUSY`, `STORE_SCHEMA_UNSUPPORTED`, `STORE_CORRUPT`,
  `STORE_WRITE_FAILED`, added to the one enumeration, in PR 2, together with `test_errors.py`'s exact-list assertion (the declared edit in FR-014(c)) and 001's data-model enumeration (001 data-model); no 001 code changes meaning. `INVALID_FIELD`
  covers a non-positive `wait_seconds`.

## R12. Migration and removal (FR-014, FR-015)

- **Decision**: no importer (spec Assumptions; Q-003). Five layers, each mergeable on its own: the
  seam on the file store, the new store beside it, the questions and export, the switch-over
  (core uses `SqliteStore`; the file store is no longer referenced but still present), and the
  deletion of the file store, `reconcile`, `last_commit` and `recovered`. If the switch-over layer
  has to be reverted, main keeps the seam and the unused new store. Tests are
  partitioned as FR-014 says; `test_sc_coverage.py` is updated in the same layer that changes the
  tests it names, with its keys namespaced (`001/SC-001`, `002/SC-001`) because both features number
  their criteria from 1. Id source: the core is the only one (as in 001); the store refuses a
  duplicate id with an internal `IdCollision` and the core draws again; `create_order(record,
  event)` writes the order at version 1 with the `created` event at version 1.
- **Schema bumps later**: forward-only, one transaction, ending with a WAL checkpoint so the header
  fields of R3 are current. Not built here.

## R13. Backups and platforms

- **Decision**: out of scope here (spec). Noted for the gateway feature: a copy of `factory.db`
  alone is not a consistent backup while a writer runs; use SQLite's backup API or `VACUUM INTO`.
  macOS and Linux only; the store root must be on a local disk (WAL needs shared memory).
