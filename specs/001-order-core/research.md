# Research: Order Core (Seal and Dispatch)

Decisions that resolve the plan's Technical Context. Each one cites the exploration decision or
constitution principle it follows. Revised after the three-agent plan review (round 1).

## R1. Language, dependencies and scaffolding

- **Decision**: Python 3.12 or newer, standard library only at runtime. `pytest` is the only dev
  dependency, in a `dev` dependency group managed by `uv`, with `uv.lock` committed and public
  indexes only. `pyproject.toml` sets `requires-python = ">=3.12"`, `[tool.uv] package = false`
  and `[tool.pytest.ini_options] pythonpath = ["src", "."]`, so there is no build backend and no
  installable distribution, which also means no console script can exist. `tests/conftest.py`
  holds shared fixtures; `tests/fakes/` is a package. A `.gitignore` covers `__pycache__`,
  `.venv` and `.pytest_cache`. There is no CI yet: "main stays green" is enforced by running
  `uv run pytest -q` before each layer is submitted, and a `test` task is added to `Taskfile.yml`.
- **Rationale**: 04 names Python; the core needs only hashing, JSON, file locking and atomic
  rename (constitution VIII). Skipping a build backend avoids a build-time dependency.
- **Alternatives**: a `[build-system]` with hatchling (rejected: an extra dependency for no gain
  while there is nothing to install); a CI workflow (deferred: a follow-up once code exists).

## R2. Request hash

- **Decision**: SHA-256 over exactly
  `json.dumps(fields, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode("utf-8")`,
  stored as `sha256:<hex>`. Sealed values may be only strings, integers, booleans, null, lists and
  objects with string keys. A float, NaN, or non-string key anywhere in a sealed field is refused
  at seal with `INVALID_FIELD` naming the field path. Booleans and integers are distinct JSON
  types, so `true` and `1` hash differently by construction.
- **Rationale**: FR-003. Pinning the exact call lets the gateway or a reimplementation produce the
  same bytes.

## R3. Store layout, atomicity and path safety

- **Decision**: one directory per order under the store root:
  - `request.json` the sealed request and hash,
  - `order.json` the mutable record, changed only by atomic replace of the whole file (the commit
    point of every transition),
  - `events.jsonl` append-only, one fsynced line per event,
  - `order.lock` an empty file for `fcntl.flock`.
- **Path safety**: every operation first checks `order_id` against `^ord_[0-9a-f]{16}$`; a
  mismatch is `ORDER_NOT_FOUND` with nothing touched (blocks `../` traversal). The root and each
  order directory are opened with `os.open(..., O_DIRECTORY | O_NOFOLLOW)`, and every file open,
  `os.replace(..., src_dir_fd=, dst_dir_fd=)` and directory fsync goes through those descriptors,
  so there is no check-then-use window. A symlink anywhere is `UNSAFE_STORE_PATH`. Directories are
  0700, files 0600.
- **Locking**: each lock acquisition opens a fresh descriptor on `order.lock` (flock excludes per
  open file description, so threads in one process are also excluded).
- **Creation**: ids are `ord_` + `secrets.token_hex(8)` from an injectable id source. An order is
  built in a temporary directory `.tmp-<random>` (with `order.json` and the `created` event) and
  renamed into place; the final name must not exist (collision raises and retries with a new id).
  Readers ignore `.tmp-*` directories and any order directory without `order.json`.
- **Enumeration**: `list_orders` walks the root through its directory descriptor, skipping
  entries that are not valid ids, not directories, or symlinks.
- **Rationale**: FR-014 and review findings on traversal, TOCTOU and partial creation.

## R4. Events follow the commit; reconcile

- **Decision**: exactly one event per commit. Every `order.json` replace increments `version` and
  writes, in the same replace, `last_commit: {type, actor, reason, from_status, to_status}`
  describing the event that belongs to it; the event carries that `version`. Events that change
  state without a status change (`launch_outcome_unknown`, which clears the marker; `late_handle`,
  which stores a response) are commits too. `resolution_inconclusive` and `dispatch_refused`
  change nothing in `order.json`, so they are event-only and carry the current version. A transition replaces `order.json` first, then
  appends its event, both under the order lock.
- **Reconcile** runs only inside mutating operations, under the lock, after the lock is taken: if
  `order.json.version` is greater than the last event's `version`, it appends the one missing event,
  rebuilt exactly from `order.json.last_commit` (original type, actor and reason) with
  `recovered: true`. A recovered `dispatched` event takes `request_hash` and
  `approval_source` from `order.json.approval`, so it satisfies the same SC-002 join. Read operations (`get_order`, `get_events`, `list_orders`) never
  write.
- **Torn last line**: a final line without a terminating newline is a crash during append. Readers
  ignore it; the next append under the lock truncates it before writing. This is the only allowed
  repair of the log.
- **`seq`** is assigned under the lock, so concurrent refusals get distinct, ordered numbers.
- **Rationale**: events are append-only so they cannot join the atomic replace; committing state
  first means no event exists for a transition that did not happen. A version number makes the
  missing-event check exact.

## R5. Dispatch sequence, the in-flight marker and late handles

- **Decision**: under the order lock: reconcile; check actor, then FR-019 order; check the sealed
  `runner_id` is registered (`UNKNOWN_RUNNER`, before any commit, so no approval is consumed);
  recompute the hash; replace `order.json` with the approval, attempt consumed, status `launching`
  and an in-flight marker `launch_attempt: {pid, process_token, started_at}` (the token is a random
  value held in the dispatching process's memory, so a reused pid is not mistaken for it); append one `dispatched` event
  carrying `request_hash` and `approval_source`; release the lock; call `runner.launch` once; take
  the lock again and:
  - status still `launching` → store the handle, clear the marker, move to `running`, append
    `launched`;
  - status `running` with the same handle already stored (resolve found it first) → clear the
    marker if present; no event;
  - otherwise (status not `launching`, and the stored response is absent or differs, for example
    after `failed` or `cancelled`) → store the handle in `response` without a transition and
    append `late_handle` (actor `core`). Never relaunch.
  - `launch` raised anything → keep `launching`, clear the marker, and append
    `launch_outcome_unknown` in the same commit, so `resolve` may call `lookup` from then on.
- **Resolve and the marker**: the marker exists only while a `launch` call may still be running;
  it is cleared whenever `launch` returns, with a handle or an exception. While a marker is present,
  `resolve` returns inconclusive (stays `launching`, appends `resolution_inconclusive`) if the
  marker's process is alive or the marker is younger than a grace period (default 60 seconds,
  injectable). A dead pid with a young marker still waits out the grace period; because pids are
  reused, the grace period is the real bound. Crash tests pass `launch_grace=0`. A marker whose process is dead and older than the grace period was left by a
  dispatcher that crashed mid-call (FR-021 crash points 2 and 3), and `resolve` calls `lookup`.
  With no marker, `resolve` calls `lookup` directly.
- **Crash points (FR-021)**: before the first replace (still `sealed`, nothing consumed); after it
  but before the runner call (`launching`, marker's process dead, resolved by lookup); after the
  runner call but before the handle is stored (same).
- **Rationale**: FR-007, FR-010, FR-021 and the review finding that resolve could mark a live
  launch `failed`. Holding no lock during the runner call keeps reads and cancel responsive.
- **Adapter guidance for later runners**: a real runner MUST make a launch findable by `order_id`
  as soon as `launch` returns, preferably before the run has side effects, so `lookup` is
  trustworthy.

## R6. Runner interface, exception mapping and the fake

- **Decision**: a `Runner` protocol with `launch(order_id, launch_description) -> handle` and
  `lookup(order_id) -> handle | None`. The core catches `Exception` (not `BaseException`, so
  `KeyboardInterrupt` and `SystemExit` still propagate) from `launch` as an unknown outcome and from
  `lookup` as an inconclusive lookup. Inside the `except` block it records only the outcome; any
  `FactoryError` is raised after the block ends, so the runner's exception is reachable through
  neither `__cause__` nor `__context__`. Tests assert the marker string is absent from the store,
  the error, and both chain attributes.
- **Fake runner**: test support in `tests/fakes/runner.py`. It appends each call as a JSON line to a
  log file under the test's temporary directory (so counts survive a crashed child process), can
  be set to raise an arbitrary exception carrying a marker string, to block until released, or to
  `os._exit` after recording a launch.
- **Rationale**: constitution IV, V, VII; FR-015; SC-002 needs a durable launch log.

## R7. Secret scan

- **Decision**: a fixed table of compiled patterns (FR-016). The scanner walks every string leaf of
  the scanned fields, line by line, and names the location by path and line:
  `brief:3`, `memories[2]:5`, `launch_description.args.env.TOKEN:1`,
  `deliverable_predicate.verify[0].cmd:1`, `repo:1`. The error carries the location and the
  pattern name, never the value. `repo` is added to the scanned fields because a URL can embed a
  token (`https://x-access-token:ghp_...@github.com/...`); this is a spec amendment to FR-016.
- **Rationale**: testable with the caught and not-caught table.

## R8. Construction, actors, clock and ids

- **Decision**: the core is an object, `OrderCore(store_root, runners, *, clock=..., ids=...,
  launch_grace=...)`, where `runners` maps `runner_id` to a `Runner`. Seal checks `runner_id`
  against that mapping; dispatch re-checks it. Clock and id source are injectable so tests assert
  exact timestamps and ids and crash tests are reproducible.
- **Actors**: the closed set `model`, `operator`, `core` and the operation-to-allowed-actor table
  live in `lifecycle.py` beside the transition table. Every operation checks the actor first
  (`INVALID_ACTOR`). Dispatch by a non-`operator` actor on an existing order appends one
  `dispatch_refused` event (actor `core`, reason `INVALID_ACTOR`), because a model trying to
  approve is exactly what the audit must show.
- **Rationale**: review findings on the composition seam and on determinism (constitution IV).

## R9. Lifecycle documentation check

- **Decision**: the transition table lives once in `lifecycle.py` as data, with a `transition()`
  function that the core uses and that tests call directly for the disallowed pairs. A test
  renders the table to Markdown and compares it with the block between markers in
  `docs/lifecycle.md`.
- **Rationale**: SC-006; 02 ("one table drives both the code and the docs").

## R10. Crash injection and the entry-point detector

- **Decision**: crash tests run the core in a child process (`multiprocessing` with `spawn`).
  The child's target is a module-level helper in `tests/` that installs the patch itself (a
  parent's monkeypatch does not reach a spawned child), replacing the store's replace or append
  function, or setting the fake runner's exit switch, to call `os._exit` at the chosen point,
  and only then builds `OrderCore`. The parent then opens the store, runs
  `resolve` and checks the fake's durable log. No crash hook exists in production code.
- **Entry points**: a detector function `find_entry_points(project_dir)` reports
  `[project.scripts]`, `[project.gui-scripts]`, `[project.entry-points]`, any `__main__.py`, and
  imports of known server or MCP modules, found by parsing each module's import statements with
  `ast` (so the detector's own list of module names, held as strings, never matches itself). It is tested first against synthetic bad trees (real
  RED), then run against the repository.
- **Rationale**: review findings that these tests were otherwise unwritable or vacuous.
