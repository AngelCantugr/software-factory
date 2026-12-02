# Tasks: Order Core (Seal and Dispatch)

**Input**: Design documents from `specs/001-order-core/` (plan.md, spec.md, data-model.md,
contracts/core-api.md, research.md, quickstart.md)

Tasks are grouped by PR layer, bottom to top. Each PR section is independently mergeable. Every
`[RED]` task writes one failing test for one behavior and cites its FR or SC; its `[GREEN]` task
implements only that. `[SKIP-TDD: test-only regression guard]` tasks add a test for behavior an
earlier pair already built, so the test passes on first run by design. If a guard fails, fix the
behavior in the layer that owns it and record it as a bug in that layer's PR description.

## Driving the stack

- Branches, bottom to top: `001-order-core-1-foundation`, `001-order-core-2-store`,
  `001-order-core-3-seal`, `001-order-core-4-dispatch`, `001-order-core-5-order-book`.
- Create them once with `gh stack init <b1> ... <b5>` from **one** worktree; do not create a
  worktree per layer.
- Before switching layers, confirm `git status --porcelain` prints nothing. Navigate by branch name.
- When a layer's tasks are done, run `uv run pytest -q` (or `task test`; there is no CI yet), then
  `gh stack submit --auto --open`. After any layer merges, run `gh stack sync --prune`.
- States a lower layer cannot yet produce (cancelled, running, failed) are seeded through
  `store.commit()` from PR 2; PR 5 adds the end-to-end cancel-then-dispatch test.

## PR 1: Foundation

Scaffolding, reason codes, the lifecycle and actor tables, the lifecycle doc check and the
entry-point guard. Depends on nothing. Owns FR-011, FR-018, FR-020 (actor table), SC-006.

- [x] T001 [SKIP-TDD: project scaffolding and test configuration, no product behavior] Create
      pyproject.toml (requires-python >=3.12, [tool.uv] package=false, pytest pythonpath ["src",
      "."], dev group with pytest, no [project.scripts]), run `uv lock`, add .gitignore
      (__pycache__, .venv, .pytest_cache), src/software_factory/__init__.py,
      tests/fakes/__init__.py, a `test` task in Taskfile.yml running `uv run pytest -q`, and
      tests/conftest.py, which owns the shared fixtures every later layer uses (a tmp store root, a
      fixed clock, a fixed id source) and a session hook that fails the run when any test is skipped
      — pyproject.toml, uv.lock, .gitignore, src/software_factory/__init__.py, tests/conftest.py,
      tests/fakes/__init__.py, Taskfile.yml (research R1, constitution VII)

### Reason codes

- [x] T002 [RED] Write failing test: FactoryError carries a reason code from the one enumeration
      (MISSING_FIELD, INVALID_FIELD, UNKNOWN_RUNNER, SECRET_IN_BRIEF, ORDER_SEALED, ORDER_NOT_FOUND,
      ORDER_CANCELLED, NOT_SEALED, ALREADY_DISPATCHED, HASH_MISMATCH, APPROVAL_REQUIRED,
      INVALID_TRANSITION, INVALID_FILTER, INVALID_ACTOR, UNSAFE_STORE_PATH, LAUNCH_NOT_FOUND,
      LAUNCH_OUTCOME_UNKNOWN) plus two optional structured attributes, `field` (a sealed field path
      such as launch_description.model) and `location` (path and line such as brief:3), and accepts
      no other free-text argument —
      tests/unit/test_errors.py::test_reason_codes_exact_and_error_is_structured (SC-004, FR-015)
- [x] T003 [GREEN] Implement: FactoryError with code, field and location, and the ReasonCode
      enumeration — src/software_factory/errors.py (SC-004, FR-015) (pairs: T002)

### Lifecycle table

- [x] T004 [RED] Write failing test: every allowed (from, to) pair in the FR-011 table is accepted
      by `transition()` and returns the new status —
      tests/unit/test_lifecycle_transitions.py::test_allowed_pairs_accepted (FR-011)
- [x] T005 [GREEN] Implement: the transition table as data and `transition()` for allowed pairs —
      src/software_factory/lifecycle.py (FR-011) (pairs: T004)
- [x] T006 [RED] Write failing test: pairs outside the table (draft->running, draft->cancelled,
      launching->cancelled, failed->landed, cancelled->landed) raise INVALID_TRANSITION —
      tests/unit/test_lifecycle_transitions.py::test_disallowed_pairs_refused (FR-011)
- [x] T007 [GREEN] Implement: refuse every pair not in the table with INVALID_TRANSITION —
      src/software_factory/lifecycle.py (FR-011) (pairs: T006)

### Actor rules

- [x] T008 [RED] Write failing test: the closed actor set is model, operator, core; the
      operation-to-allowed-actor table matches data-model.md; a missing or other actor raises
      INVALID_ACTOR — tests/unit/test_actors.py::test_actor_table_and_invalid_actor (FR-020)
- [x] T009 [GREEN] Implement: the actor set, the operation-to-actor table and `check_actor()` —
      src/software_factory/lifecycle.py (FR-020) (pairs: T008)
- [x] T162 [SKIP-TDD: test-only regression guard, no new behavior] Write tests/unit/test_actors.py::test_non_string_actor_refused: check_actor refuses a non-string or unhashable actor (an int, a list, a dict) with INVALID_ACTOR rather than raising TypeError (FR-020) (from: T009)

### Lifecycle documentation

- [x] T010 [RED] Write failing test: the Markdown rendered from the transition table equals the
      block between the generated markers in docs/lifecycle.md —
      tests/contract/test_lifecycle_doc.py::test_doc_matches_table (SC-006)
- [x] T011 [GREEN] Implement: `render_markdown()` and docs/lifecycle.md with generated-block markers
      — src/software_factory/lifecycle.py, docs/lifecycle.md (SC-006) (pairs: T010)

### Entry-point guard

- [x] T012 [RED] Write failing test: `find_entry_points()` reports [project.scripts],
      [project.gui-scripts] and [project.entry-points] found in a synthetic pyproject.toml —
      tests/unit/test_entry_points.py::test_detects_config_entry_points (FR-018)
- [x] T013 [GREEN] Implement: config entry-point detection — src/software_factory/entry_points.py
      (FR-018) (pairs: T012)
- [x] T014 [RED] Write failing test: `find_entry_points()` reports a __main__.py in a synthetic
      package tree — tests/unit/test_entry_points.py::test_detects_main_module (FR-018)
- [x] T015 [GREEN] Implement: __main__.py detection — src/software_factory/entry_points.py (FR-018)
      (pairs: T014)
- [x] T016 [RED] Write failing test: `find_entry_points()` reports an import of a server or MCP
      module found by parsing imports with `ast`, and does not flag its own list of module names
      held as strings — tests/unit/test_entry_points.py::test_detects_server_imports_not_own_strings
      (FR-018)
- [x] T017 [GREEN] Implement: AST-based import detection — src/software_factory/entry_points.py
      (FR-018) (pairs: T016)
- [x] T018 [RED] Write failing test: scanning the repository root ignores .venv, .git and tests/
      fixtures and reports a clean repo —
      tests/contract/test_no_entry_points.py::test_repo_has_no_entry_points (FR-018)
- [x] T019 [GREEN] Implement: repo scan that skips vendored and fixture directories —
      src/software_factory/entry_points.py (FR-018) (pairs: T018)
- [x] T163 [SKIP-TDD: test-only regression guard, no new behavior] Write tests/unit/test_entry_points.py::test_unparseable_python_file_is_skipped: find_entry_points() skips a .py file with a syntax error or undecodable bytes and still reports entry points in the other files (FR-018) (from: T019)
- [x] T164 [RED] Write failing test: find_entry_points() reports a from-import that names a server submodule (from http import server, from xmlrpc import server) — tests/unit/test_entry_points.py::test_detects_server_submodule_from_import (FR-018) (from: T017)
- [x] T165 [GREEN] Implement: check the qualified module.name of each alias in a from-import against the server modules — src/software_factory/entry_points.py (FR-018) (from: T017) (pairs: T164)
- [x] T166 [SKIP-TDD: test-only regression guard, no new behavior] Write tests/unit/test_entry_points.py::test_relative_from_import_is_ignored: a relative from-import (from .mcp import x, from . import server) inside the scanned project is not reported as a server import (FR-018) (from: T165)

## PR 2: Store and events

The per-order store: id validation and creation, directory-descriptor I/O, append-only events, lock,
the commit API and reconcile. Depends on PR 1. Owns FR-012 and FR-014. Crash tests here run in a
spawn child whose module-level helper monkeypatches the store's replace or append to call os._exit
at the chosen point (research R10).


### Path safety and creation

- [x] T020 [RED] Write failing test: order ids not matching ^ord_[0-9a-f]{16}$ (including ../x and
      absolute paths) raise ORDER_NOT_FOUND before any file is touched —
      tests/unit/test_store.py::test_invalid_order_id_is_not_found (FR-014)
- [x] T021 [GREEN] Implement: order id validation — src/software_factory/store.py (FR-014)
      (pairs: T020)
- [x] T022 [RED] Write failing test: a generated id is ord_ plus 16 lowercase hex characters from
      the injected id source — tests/unit/test_store.py::test_generated_id_format (FR-001)
- [x] T023 [GREEN] Implement: id generation through the injectable source —
      src/software_factory/store.py (FR-001) (pairs: T022)
- [x] T024 [RED] Write failing test: a symlinked store root raises UNSAFE_STORE_PATH, and a new root
      is created with mode 0700 —
      tests/unit/test_store.py::test_symlinked_root_refused_and_root_mode (FR-014)
- [x] T025 [GREEN] Implement: open the root with O_DIRECTORY|O_NOFOLLOW and create it 0700 —
      src/software_factory/store.py (FR-014) (pairs: T024)
- [x] T026 [RED] Write failing test: an order is built in a .tmp-<random> directory and renamed into
      place, and an id collision retries with a new id instead of merging —
      tests/unit/test_store.py::test_create_renames_into_place_and_collision_retries (FR-014)
- [x] T027 [GREEN] Implement: temp-directory build, exclusive rename and collision retry —
      src/software_factory/store.py (FR-014) (pairs: T026)
- [x] T028 [RED] Write failing test: enumeration skips .tmp-* directories, directories without
      order.json, symlinks and invalid ids —
      tests/unit/test_store.py::test_enumeration_skips_unsafe_entries (FR-013, FR-014)
- [x] T029 [GREEN] Implement: safe enumeration of order ids — src/software_factory/store.py (FR-013,
      FR-014) (pairs: T028)
- [x] T030 [RED] Write failing test: files are created mode 0600 and a symlinked order directory or
      file raises UNSAFE_STORE_PATH —
      tests/unit/test_store.py::test_files_owner_only_and_symlinks_refused (FR-014)
- [x] T031 [GREEN] Implement: directory-descriptor file opens with O_NOFOLLOW and 0600 modes —
      src/software_factory/store.py (FR-014) (pairs: T030)

### Events

- [x] T032 [RED] Write failing test: `store.append_event()` writes one fsynced JSON line per event,
      with seq increasing from 1 and the order.json version recorded —
      tests/unit/test_store.py::test_append_event_assigns_sequential_seq (FR-012)
- [x] T033 [GREEN] Implement: append-only events.jsonl with sequential seq —
      src/software_factory/store.py (FR-012) (pairs: T032)
- [x] T034 [RED] Write failing test: readers ignore a final line with no terminating newline —
      tests/unit/test_store.py::test_torn_last_line_ignored_by_readers (FR-012)
- [x] T035 [GREEN] Implement: reader that drops an unterminated last line —
      src/software_factory/store.py (FR-012) (pairs: T034)
- [x] T036 [RED] Write failing test: the next append truncates a torn last line before writing —
      tests/unit/test_store.py::test_append_truncates_torn_line (FR-012)
- [x] T037 [GREEN] Implement: torn-line truncation on append — src/software_factory/store.py
      (FR-012) (pairs: T036)

### Lock and commit

- [x] T038 [RED] Write failing test: 100 threads appending to one order's events concurrently get
      distinct, gap-free seq numbers, because append runs under a per-order flock that opens a fresh
      descriptor on order.lock per acquisition —
      tests/integration/test_store_atomicity.py::test_concurrent_appends_distinct_seq (FR-008,
      FR-012, FR-014)
- [x] T039 [GREEN] Implement: per-order `store.lock()` context manager with a fresh descriptor per
      acquisition, and seq assignment inside it — src/software_factory/store.py (FR-008, FR-012,
      FR-014) (pairs: T038)
- [x] T040 [RED] Write failing test: a spawn child that exits inside `store.commit()` before
      os.replace leaves order.json with its old content —
      tests/integration/test_store_atomicity.py::test_crash_before_replace_keeps_old_state (FR-014,
      SC-005)
- [x] T041 [GREEN] Implement: `store.commit()` atomic replace: temp file in the same directory,
      fsync, replace via directory descriptors, directory fsync — src/software_factory/store.py
      (FR-014, SC-005) (pairs: T040)
- [x] T042 [RED] Write failing test: `store.commit(order_id, record, last_commit)` writes version+1
      and the given last_commit {type, actor, reason, from_status, to_status} in the same replace,
      and a spawn child that exits right after os.replace leaves that new content; later layers seed
      test states through this same call —
      tests/integration/test_store_atomicity.py::test_commit_writes_version_and_last_commit (FR-012,
      FR-014, SC-005)
- [x] T043 [GREEN] Implement: version increment and last_commit inside the commit replace —
      src/software_factory/store.py (FR-012, FR-014, SC-005) (pairs: T042)
- [x] T167 [SKIP-TDD: test-only regression guard, no new behavior] Write tests/integration/test_store_atomicity.py::test_nested_lock_and_commit_contract: in one thread, lock() held while calling append_event and commit on the same order does not deadlock, while a second thread trying lock() on that order blocks until the first releases; commit returns the written record (version and last_commit); and commit on a missing order raises ORDER_NOT_FOUND (FR-014) (from: T039)

### Reconcile

- [x] T044 [RED] Write failing test: `store.reconcile()` appends exactly one missing event rebuilt
      from order.json.last_commit with its original type, actor and reason and recovered=true, and a
      recovered dispatched event takes request_hash and approval_source from order.json.approval —
      tests/unit/test_store.py::test_reconcile_rebuilds_missing_event_from_last_commit (FR-012,
      SC-005)
- [x] T045 [GREEN] Implement: reconcile from last_commit and approval —
      src/software_factory/store.py (FR-012, SC-005) (pairs: T044)
- [x] T046 [RED] Write failing test: reconcile appends nothing when the last event's version equals
      order.json.version, and the store's read functions never write —
      tests/unit/test_store.py::test_reconcile_noop_and_reads_never_write (FR-012)
- [x] T047 [GREEN] Implement: version comparison and write-free read functions —
      src/software_factory/store.py (FR-012) (pairs: T046)
- [x] T168 [SKIP-TDD: test-only regression guard, no new behavior] Write tests/unit/test_store.py::test_reconcile_timestamp_and_missing_fields: with a Store built on the fixed_clock fixture, a recovered event takes at from the record updated_at when present and from the injected clock otherwise; reconcile on an order whose record lacks last_commit, or a dispatched last_commit with no approval, raises MISSING_FIELD and appends nothing (FR-012) (from: T045)
- [x] T169 [RED] Write failing test: a store root reached through a symlinked ancestor (<link>/nested) or given as a symlink with a trailing slash (<link>/) raises UNSAFE_STORE_PATH and creates nothing in the symlink target — tests/unit/test_store.py::test_symlinked_root_ancestor_refused (FR-014) (from: T025)
- [x] T170 [GREEN] Implement: open the store root component by component through directory descriptors with O_NOFOLLOW, creating missing parents the same way — src/software_factory/store.py (FR-014) (from: T025) (pairs: T169)
- [x] T171 [RED] Write failing test: the first append_event on an order fsyncs the order directory after creating events.jsonl, so the new file name is durable — tests/unit/test_store.py::test_first_append_fsyncs_order_directory (FR-012, FR-014) (from: T033)
- [x] T172 [GREEN] Implement: fsync the order directory when append_event creates events.jsonl — src/software_factory/store.py (FR-012, FR-014) (from: T033) (pairs: T171)
- [x] T173 [RED] Write failing test: creating a missing store root (or missing ancestors) fsyncs each parent directory after creating its child, so the new root entry survives a host crash — tests/unit/test_store.py::test_created_root_components_fsync_parent (FR-012, FR-014) (from: T025)
- [x] T174 [GREEN] Implement: fsync the parent directory descriptor after each directory _open_root creates — src/software_factory/store.py (FR-012, FR-014) (from: T025) (pairs: T173)
- [x] T178 [RED] Write failing test: a read_events that overlaps the first append after a crash left a torn final line never returns a partial or merged event: with the reader paused after its first read of the torn file, the append repairs the tail and writes the event, and the reader then returns either the events before the repair or the complete log, never a fragment spliced with the new bytes — tests/integration/test_store_atomicity.py::test_read_events_never_sees_spliced_torn_tail (FR-012, FR-014) (from: T033)
- [x] T179 [GREEN] Implement: the appender holds an exclusive flock on the events file while it repairs a torn tail and appends, and read_events takes a shared flock on the descriptor it already opened, which still creates and modifies nothing — src/software_factory/store.py (FR-012, FR-014) (from: T033) (pairs: T178)

## PR 3: Create and seal

Canonical hashing, the secret scan, the Runner interface, OrderCore construction, draft operations
and sealing. Depends on PRs 1 and 2. Owns FR-001 to FR-004 and FR-016, SC-003.

- [x] T048 [SKIP-TDD: interface declaration only, no behavior] Declare the Runner protocol (launch,
      lookup) in runner.py and add a trivial stub Runner fixture to tests/conftest.py beside the
      fixtures from the scaffolding task — src/software_factory/runner.py, tests/conftest.py
      (research R6)

### Hashing

- [x] T049 [RED] Write failing test: the hash is SHA-256 over exactly json.dumps(fields,
      sort_keys=True, separators=(',', ':'), ensure_ascii=False, allow_nan=False) encoded as UTF-8,
      stored as sha256:<hex>, and changing any single sealed field (one parametrized case per field,
      including launch_description.model) changes it —
      tests/unit/test_hashing.py::test_canonical_encoding_and_every_field_covered (FR-003, SC-003)
- [x] T050 [GREEN] Implement: canonical encoding and request hash over every sealed field —
      src/software_factory/hashing.py (FR-003, SC-003) (pairs: T049)
- [x] T051 [RED] Write failing test: a float, NaN or non-string key anywhere in a sealed field
      raises INVALID_FIELD with err.field naming the path, and true and 1 hash differently —
      tests/unit/test_hashing.py::test_non_canonical_values_refused (FR-003, FR-002)
- [x] T052 [GREEN] Implement: sealed-value type check — src/software_factory/hashing.py (FR-003,
      FR-002) (pairs: T051)

### Secret scan

- [x] T053 [RED] Write failing test: each FR-016 pattern (private key header, ghp_/github_pat_
      token, sk- key, AKIA key id) is caught and its not-caught example passes —
      tests/unit/test_secret_scan.py::test_patterns_caught_and_not_caught (FR-016)
- [x] T054 [GREEN] Implement: the fixed pattern table and line scanner —
      src/software_factory/secrets_scan.py (FR-016) (pairs: T053)
- [x] T055 [RED] Write failing test: err.location names path and line (brief:3, memories[2]:5,
      launch_description.args.env.TOKEN:1, deliverable_predicate.verify[0].cmd:1, repo:1) and every
      string leaf is walked — tests/unit/test_secret_scan.py::test_locations_and_leaf_walk (FR-016)
- [x] T056 [GREEN] Implement: string-leaf walk with path naming —
      src/software_factory/secrets_scan.py (FR-016) (pairs: T055)
- [x] T057 [RED] Write failing test: the raised error and its string contain the location and
      pattern name but never the matched value —
      tests/unit/test_secret_scan.py::test_error_never_contains_value (FR-016, FR-015)
- [x] T058 [GREEN] Implement: value-free SECRET_IN_BRIEF error —
      src/software_factory/secrets_scan.py (FR-016, FR-015) (pairs: T057)

### Create and draft

- [x] T059 [RED] Write failing test: OrderCore(store_root, runners, clock=, ids=) `create_order`
      returns an ord_ id, status draft, with one created event whose actor is the caller's —
      tests/unit/test_create.py::test_create_order_draft_and_created_event (FR-001, FR-012, FR-020)
- [x] T060 [GREEN] Implement: OrderCore construction and create_order — src/software_factory/core.py
      (FR-001, FR-012, FR-020) (pairs: T059)
- [x] T061 [RED] Write failing test: create_order and update_draft refuse a field name outside
      FR-001 (including approval) with INVALID_FIELD and write nothing —
      tests/unit/test_create.py::test_unknown_draft_field_refused (FR-001, FR-009)
- [x] T062 [GREEN] Implement: FR-001 field allow-list — src/software_factory/core.py (FR-001,
      FR-009) (pairs: T061)
- [x] T063 [RED] Write failing test: create_order and update_draft refuse a missing actor or actor
      core with INVALID_ACTOR — tests/unit/test_create.py::test_draft_operations_check_actor
      (FR-020)
- [x] T064 [GREEN] Implement: actor check on draft operations — src/software_factory/core.py
      (FR-020) (pairs: T063)
- [x] T065 [RED] Write failing test: update_draft changes a draft's fields, and on any non-draft
      order is refused with ORDER_SEALED with the stored order unchanged —
      tests/unit/test_create.py::test_update_draft_and_sealed_refused (FR-004)
- [x] T066 [GREEN] Implement: update_draft with the sealed-field refusal —
      src/software_factory/core.py (FR-004) (pairs: T065)
- [x] T175 [RED] Write failing test: if create_order is interrupted after the order directory is created but before its created event is appended (Store.commit or Store.append_event raising), the stored order can be completed by Store.reconcile, which yields exactly one created event (actor and draft status intact) and an order that carries its order_id and last_commit — tests/unit/test_create.py::test_create_order_interrupted_is_recoverable (FR-012, FR-014) (from: T060)
- [x] T176 [GREEN] Implement: create_order writes its order_id and last_commit into the record it creates, so every interruption leaves an order that reconcile can finish — src/software_factory/core.py (FR-012, FR-014) (from: T060) (pairs: T175)
- [x] T177 [SKIP-TDD: test-only regression guard for the collision redraw and attempt cap that T176 added; the behavior already exists, so there is no RED step] Add test: create_order redraws when its first id collides with an existing order (the returned id is the next one, the stored order_id equals its directory name, no .tmp or orphan directory remains), and raises UNSAFE_STORE_PATH once an id source that always collides has been drawn from 8 times — tests/unit/test_create.py::test_create_order_id_collision_redraw_and_cap (FR-012) (from: T060)

### Seal

- [x] T067 [RED] Write failing test: sealing a complete draft that has empty memories ([]) and empty
      conventions ("") sets status sealed, target branch factory/<order-id>, a request hash over
      every sealed field, writes request.json and appends one sealed event whose actor is the
      caller's — tests/unit/test_seal.py::test_seal_complete_draft (FR-003, FR-020, US1)
- [x] T068 [GREEN] Implement: seal_order success path — src/software_factory/core.py (FR-003,
      FR-020, US1) (pairs: T067)
- [x] T069 [RED] Write failing test: seal_order with a missing actor or actor core raises
      INVALID_ACTOR and writes nothing — tests/unit/test_seal.py::test_seal_checks_actor (FR-020)
- [x] T070 [GREEN] Implement: actor check first in seal_order — src/software_factory/core.py
      (FR-020) (pairs: T069)
### Seal field checks

- [x] T071 [RED] Write failing test: a draft missing exactly one required field raises MISSING_FIELD
      with err.field naming it, one parametrized case per field (intent, brief, repo, base_sha,
      runner_id, launch_description, launch_description.model, deliverable_predicate), status stays
      draft, no event — tests/unit/test_seal.py::test_missing_field_refused (FR-002)
- [x] T072 [GREEN] Implement: required-field check in the specified order —
      src/software_factory/core.py (FR-002) (pairs: T071)
- [x] T073 [RED] Write failing test: a base SHA that is not exactly 40 hexadecimal characters raises
      INVALID_FIELD with err.field base_sha — tests/unit/test_seal.py::test_bad_base_sha_refused
      (FR-002)
- [x] T074 [GREEN] Implement: base SHA format check — src/software_factory/core.py (FR-002)
      (pairs: T073)
- [x] T075 [RED] Write failing test: a runner_id not in the runners mapping raises UNKNOWN_RUNNER —
      tests/unit/test_seal.py::test_unknown_runner_refused (FR-002)
- [x] T076 [GREEN] Implement: runner registry check — src/software_factory/core.py (FR-002)
      (pairs: T075)
- [x] T077 [RED] Write failing test: a secret in any scanned field (brief, intent, repo,
      conventions, a memory, launch_description, a verify command) raises SECRET_IN_BRIEF —
      tests/unit/test_seal.py::test_secret_in_any_scanned_field_refused (FR-016)
- [x] T078 [GREEN] Implement: run the scan across every scanned field at seal —
      src/software_factory/core.py (FR-016) (pairs: T077)
- [x] T079 [RED] Write failing test: when several field conditions apply the first in MISSING_FIELD,
      INVALID_FIELD, UNKNOWN_RUNNER, SECRET_IN_BRIEF order wins (a bad SHA plus a secret gives
      INVALID_FIELD) — tests/unit/test_seal.py::test_seal_check_order (FR-002)
- [x] T080 [GREEN] Implement: seal check ordering — src/software_factory/core.py (FR-002)
      (pairs: T079)
- [x] T180 [SKIP-TDD: test-only regression guard for the check_sealed_values call and the non-string runner_id refusal that T072-T076 added; the behavior already exists, so there is no RED step] Add test: seal_order refuses a draft whose sealed values hold a float, NaN or non-string key with INVALID_FIELD naming the path (for example launch_description.args.temperature), and a non-string runner_id with UNKNOWN_RUNNER, leaving the store unchanged — tests/unit/test_seal.py::test_seal_refuses_unsealable_values_and_non_string_runner (FR-002) (from: T074)
### Seal state and crash safety

- [x] T081 [RED] Write failing test: sealing an order that is not draft raises INVALID_TRANSITION
      and changes nothing, even when its fields would also fail MISSING_FIELD, because the state
      check runs before field checks —
      tests/unit/test_seal.py::test_seal_non_draft_refused_before_field_checks (FR-011, FR-002)
- [x] T082 [GREEN] Implement: seal state check ahead of field checks — src/software_factory/core.py
      (FR-011, FR-002) (pairs: T081)
- [ ] T083 [RED] Write failing test: a crash after request.json is written but before order.json
      commits leaves a draft that a retried seal completes, overwriting the leftover request.json —
      tests/integration/test_seal_crash.py::test_crash_between_request_and_order_files (FR-014,
      SC-005)
- [ ] T084 [GREEN] Implement: seal writes request.json by atomic replace, then commits order.json;
      request.json is authoritative only when status is not draft — src/software_factory/core.py
      (FR-014, SC-005) (pairs: T083)
- [x] T181 [SKIP-TDD: test-only regression guard for seal crash safety: the seal already writes request.json by atomic replace and then commits order.json, so the RED test written for the abandoned pair passed against the existing code; the test is kept as a guard] Add test: a crash after request.json is written but before order.json commits leaves a draft that a retried seal completes, overwriting the leftover request.json — tests/integration/test_seal_crash.py::test_crash_between_request_and_order_files (FR-014, SC-005) (from: T083)

## PR 4: Dispatch and resolve

The fake runner, dispatch with its refusal order, the in-flight marker, resolve, runner exception
mapping, crash points, concurrency and the approval-surface guard. Depends on PRs 1 to 3. States
that later layers or failures produce (cancelled, running, failed) are seeded with `store.commit()`
from PR 2. Owns FR-005 to FR-010, FR-015, FR-019, FR-021, SC-001, SC-002 and SC-005.


### Fake runner

- [x] T085 [RED] Write failing test: the fake runner appends every launch and lookup call to a JSONL
      file under the test directory, reports per-order per-method counts from that file, and can
      raise an arbitrary exception, block until released, or os._exit after recording a launch —
      tests/unit/test_fake_runner.py::test_fake_logs_durably_and_switches_work (FR-008, SC-002)
- [x] T086 [GREEN] Implement: the fake runner with a durable call log and failure switches —
      tests/fakes/runner.py (FR-008, SC-002) (pairs: T085)
- [x] T182 [SKIP-TDD: test-only regression guard for a mutation gap reported on the fake runner, no new behavior] Write a test-only regression guard: asking a fake runner for a launch or lookup count before any call has created its log file returns 0 — tests/unit/test_fake_runner.py::test_counts_are_zero_before_any_call (FR-008, SC-002) (from: T086)

### Dispatch refusal order

- [x] T087 [RED] Write failing test: dispatch by actor operator on an unknown or malformed order id
      raises ORDER_NOT_FOUND and writes nothing, not even an event —
      tests/unit/test_dispatch_checks.py::test_unknown_order_writes_nothing (FR-019, FR-012)
- [x] T088 [GREEN] Implement: dispatch skeleton with the ORDER_NOT_FOUND check —
      src/software_factory/core.py (FR-019, FR-012) (pairs: T087)
- [x] T089 [RED] Write failing test: dispatch by actor model on an existing order raises
      INVALID_ACTOR, launches nothing, and appends one dispatch_refused event with actor core and
      reason INVALID_ACTOR; on an unknown id actor model also gets INVALID_ACTOR (actor first, per
      the contract) and nothing is written —
      tests/unit/test_dispatch_checks.py::test_non_operator_dispatch_audited (FR-020, FR-009)
- [x] T090 [GREEN] Implement: actor check with the dispatch_refused audit event —
      src/software_factory/core.py (FR-020, FR-009) (pairs: T089)
- [x] T091 [RED] Write failing test: dispatch of an order seeded as cancelled raises ORDER_CANCELLED
      — tests/unit/test_dispatch_checks.py::test_cancelled_order_refused (FR-019, FR-017)
- [x] T092 [GREEN] Implement: ORDER_CANCELLED check — src/software_factory/core.py (FR-019, FR-017)
      (pairs: T091)
- [x] T093 [RED] Write failing test: dispatch of a draft raises NOT_SEALED, and a draft with no
      approval signal still raises NOT_SEALED —
      tests/unit/test_dispatch_checks.py::test_draft_refused_not_sealed (FR-019)
- [x] T094 [GREEN] Implement: NOT_SEALED check — src/software_factory/core.py (FR-019) (pairs: T093)
- [x] T095 [RED] Write failing test: dispatch of an order seeded in launching, running or failed
      (with a valid approval) raises ALREADY_DISPATCHED, never NOT_SEALED, and the runner launch
      count stays unchanged — tests/unit/test_dispatch_checks.py::test_consumed_attempt_refused
      (FR-008, FR-019, US3)
- [x] T096 [GREEN] Implement: ALREADY_DISPATCHED check on a consumed attempt —
      src/software_factory/core.py (FR-008, FR-019, US3) (pairs: T095)
- [x] T097 [RED] Write failing test: dispatch of a sealed order whose runner_id is no longer
      registered raises UNKNOWN_RUNNER before any commit, so no approval is consumed —
      tests/unit/test_dispatch_checks.py::test_unregistered_runner_refused_before_commit (FR-019)
- [x] T098 [GREEN] Implement: runner re-check before commit — src/software_factory/core.py (FR-019)
      (pairs: T097)
- [x] T099 [RED] Write failing test: altering only the stored model on disk after sealing makes
      dispatch with the original hash raise HASH_MISMATCH, with nothing launched and status still
      sealed — tests/integration/test_tamper.py::test_tampered_model_refused (FR-006, US1)
- [x] T100 [GREEN] Implement: hash recompute from stored sealed fields —
      src/software_factory/core.py (FR-006, US1) (pairs: T099)
- [x] T101 [RED] Write failing test: no approval signal, a malformed one, an empty one and one for a
      different hash each raise APPROVAL_REQUIRED, launch nothing and record no approval —
      tests/unit/test_dispatch_checks.py::test_each_bad_approval_signal_refused (FR-005)
- [x] T102 [GREEN] Implement: approval signal check — src/software_factory/core.py (FR-005)
      (pairs: T101)
- [x] T103 [RED] Write failing test: a refused dispatch of an existing order appends exactly one
      dispatch_refused event with actor core and leaves request.json and order.json byte-identical —
      tests/unit/test_dispatch_checks.py::test_refused_dispatch_event_and_unchanged_state (FR-012,
      SC-004)
- [x] T104 [GREEN] Implement: one audit event per refused dispatch, no state change —
      src/software_factory/core.py (FR-012, SC-004) (pairs: T103)
- [x] T105 [SKIP-TDD: test-only regression guard, no new behavior] Write
      tests/unit/test_dispatch_checks.py::test_refusal_precedence_combinations: one parametrized
      case per adjacent pair in the FR-019 order where both conditions hold (cancelled plus wrong
      hash gives ORDER_CANCELLED; draft plus no approval gives NOT_SEALED; consumed plus wrong hash
      gives ALREADY_DISPATCHED; wrong hash plus no approval gives HASH_MISMATCH; unknown id with
      actor model gives INVALID_ACTOR, because the actor is checked first, with no event written) —
      tests/unit/test_dispatch_checks.py (FR-019)
- [x] T183 [SKIP-TDD: test-only regression guard for mutation gaps reported on dispatch, no new behavior] Write a test-only regression guard: dispatch of a sealed order whose request.json is unreadable, is not a JSON object, contains NaN or Infinity, or holds a non-string runner_id is refused with HASH_MISMATCH or UNKNOWN_RUNNER as the check order dictates, appends exactly one dispatch_refused event, and launches nothing — tests/unit/test_dispatch_checks.py::test_corrupt_stored_request_refused_and_audited (FR-006, FR-012) (from: T100)
- [x] T184 [SKIP-TDD: test-only regression guard for mutation gaps reported on dispatch, no new behavior] Write a test-only regression guard: the dispatch_refused event of a refused dispatch carries the order version and a timestamp from the injected clock — tests/unit/test_dispatch_checks.py::test_refusal_event_records_version_and_time (FR-006, FR-012) (from: T100)

### Dispatch and launch

- [x] T106 [RED] Write failing test: a single dispatch with an operator approval for the sealed hash
      records the approval (source operator_signal), consumes the attempt, moves sealed to launching
      to running with the handle, gives the runner exactly one launch with the sealed launch
      description, and appends a dispatched then a launched event, both with actor operator —
      tests/integration/test_dispatch_launch.py::test_successful_dispatch (FR-005, FR-007, FR-010,
      FR-020, US2)
- [x] T107 [GREEN] Implement: the commit, single runner launch and handle store for one caller
      (event type and actor only; locking and the hash fields on the event are driven by the
      concurrency and join tests below) — src/software_factory/core.py (FR-005, FR-007, FR-010,
      FR-020, US2) (pairs: T106)
- [x] T108 [RED] Write failing test: the launching commit writes launch_attempt {pid, process_token,
      started_at}, and storing the handle clears it —
      tests/integration/test_dispatch_launch.py::test_in_flight_marker_lifecycle (FR-010, FR-021)
- [x] T109 [GREEN] Implement: in-flight marker set at commit and cleared when launch returns —
      src/software_factory/core.py (FR-010, FR-021) (pairs: T108)
- [x] T110 [RED] Write failing test: a launch that raises leaves the order launching with the marker
      cleared and one launch_outcome_unknown event, and the attempt stays consumed —
      tests/integration/test_dispatch_launch.py::test_launch_exception_leaves_launching (FR-010,
      US3)
- [x] T111 [GREEN] Implement: catch Exception from launch as an unknown outcome —
      src/software_factory/core.py (FR-010, US3) (pairs: T110)
- [x] T112 [RED] Write failing test: when the order is running with the same handle already stored,
      the returning dispatch clears the marker and appends no event —
      tests/integration/test_dispatch_launch.py::test_same_handle_already_stored_is_noop (FR-010)
- [x] T113 [GREEN] Implement: same-handle no-op in the second lock phase —
      src/software_factory/core.py (FR-010) (pairs: T112)
- [x] T114 [RED] Write failing test: when the order is no longer launching and the stored response
      is absent or different (for example failed), the handle is stored without a transition and one
      late_handle event (actor core) is appended, with no relaunch —
      tests/integration/test_dispatch_launch.py::test_late_handle_recorded_without_transition
      (FR-010, FR-008)
- [x] T115 [GREEN] Implement: late_handle branch — src/software_factory/core.py (FR-010, FR-008)
      (pairs: T114)
- [x] T116 [RED] Write failing test: when order.json's version is ahead of its last event (seeded
      with store.commit and no event), the next seal_order or dispatch on that order runs
      store.reconcile right after taking the lock and before any refusal check, so the recovered
      event precedes the operation's own event (and a refused call still appends the recovered
      event) — tests/integration/test_dispatch_launch.py::test_mutating_operations_reconcile_first
      (FR-012, SC-005)
- [x] T117 [GREEN] Implement: call store.reconcile under the order lock at the start of seal_order
      and dispatch (resolve below and cancel_order in PR 5 follow the same rule) —
      src/software_factory/core.py (FR-012, SC-005) (pairs: T116)
- [x] T118 [RED] Write failing test: 100 concurrent dispatch calls on one sealed order give exactly
      one launch and 99 ALREADY_DISPATCHED refusals —
      tests/integration/test_dispatch_concurrency.py::test_hundred_concurrent_dispatches_one_launch
      (FR-008, SC-001)
- [x] T119 [GREEN] Implement: take the order lock around check-and-commit in dispatch —
      src/software_factory/core.py (FR-008, SC-001) (pairs: T118)
- [x] T120 [RED] Write failing test: every launch in the fake runner's log has a dispatched event
      whose request_hash equals request.json's and whose approval_source is operator_signal, and no
      launch lacks one —
      tests/integration/test_dispatch_concurrency.py::test_launch_log_joins_dispatched_events
      (SC-002)
- [x] T121 [GREEN] Implement: dispatched event fields request_hash and approval_source —
      src/software_factory/core.py (SC-002) (pairs: T120)
- [x] T185 [SKIP-TDD: test-only regression guard for mutation gaps reported on dispatch launch, no new behavior] Write a test-only regression guard: a successful dispatch returns the status running, so a caller can read the outcome without a second lookup — tests/integration/test_dispatch_launch.py::test_dispatch_returns_running_status (FR-007, FR-010) (from: T107)
- [x] T186 [SKIP-TDD: test-only regression guard for mutation gaps reported on dispatch launch, no new behavior] Write a test-only regression guard: when the runner raises during launch, dispatch raises LAUNCH_OUTCOME_UNKNOWN whose cause, context and args do not carry the runner exception text, and when the order has meanwhile left launching (for example cancelled) the marker is cleared with no event while the same error is raised — tests/integration/test_dispatch_launch.py::test_unknown_outcome_error_is_clean_and_covers_non_launching (FR-012, FR-010) (from: T111)
- [x] T187 [SKIP-TDD: test-only regression guard for mutation gaps reported on dispatch launch, no new behavior] Write a test-only regression guard: while a launch is blocked inside the runner, a second dispatch of the same order from another thread is refused with ALREADY_DISPATCHED before the runner is released, which shows the order lock is not held across the runner call — tests/integration/test_dispatch_concurrency.py::test_second_dispatch_refused_while_launch_in_flight (FR-008, FR-010) (from: T119)

### Resolve

- [x] T122 [RED] Write failing test: after a launch raised in-process, resolve (actor core) on the
      launching order whose lookup finds the launch moves it to running, with no new launch —
      tests/integration/test_resolve.py::test_resolve_found_goes_running (FR-010, US3)
- [x] T123 [GREEN] Implement: resolve operation using lookup only — src/software_factory/core.py
      (FR-010, US3) (pairs: T122)
- [x] T124 [RED] Write failing test: after a launch raised in-process, resolve when lookup returns
      None moves the order to failed with reason LAUNCH_NOT_FOUND, with no new launch —
      tests/integration/test_resolve.py::test_resolve_not_found_goes_failed (FR-010, US3)
- [x] T125 [GREEN] Implement: LAUNCH_NOT_FOUND transition — src/software_factory/core.py (FR-010,
      US3) (pairs: T124)
- [x] T126 [RED] Write failing test: resolve when lookup raises keeps launching and appends one
      resolution_inconclusive event, with the launch count unchanged —
      tests/integration/test_resolve.py::test_lookup_error_is_inconclusive (FR-010, US3)
- [x] T127 [GREEN] Implement: catch Exception from lookup as inconclusive —
      src/software_factory/core.py (FR-010, US3) (pairs: T126)
- [x] T128 [RED] Write failing test: resolve on an order not in launching raises INVALID_TRANSITION,
      a non-core actor raises INVALID_ACTOR, and resolve runs store.reconcile right after taking the
      lock like seal_order and dispatch —
      tests/integration/test_resolve.py::test_resolve_wrong_state_and_actor (FR-010, FR-020)
- [x] T129 [GREEN] Implement: resolve state and actor checks and the reconcile call —
      src/software_factory/core.py (FR-010, FR-020) (pairs: T128)
- [x] T130 [RED] Write failing test: while a dispatch is blocked inside launch (fake's block
      switch), resolve returns inconclusive, keeps launching, appends resolution_inconclusive and
      never calls lookup —
      tests/integration/test_resolve.py::test_live_marker_makes_resolve_inconclusive (FR-010,
      FR-021)
- [x] T131 [GREEN] Implement: marker present means inconclusive — src/software_factory/core.py
      (FR-010, FR-021) (pairs: T130)
- [x] T132 [RED] Write failing test: parametrized by crash point: a spawn child that os._exits after
      the launching commit but before launch (point 2) ends failed, and one that exits after launch
      but before the handle is stored (point 3) ends running; in both the marker's process is dead,
      resolve with launch_grace=0 calls lookup, and the fake's log never shows a second launch —
      tests/integration/test_crash_points.py::test_dead_marker_resolved_by_lookup (FR-021, FR-010,
      SC-005)
- [x] T133 [GREEN] Implement: dead-process detection on the marker (pid plus process_token); no age
      check yet, which the next pair adds — src/software_factory/core.py (FR-021, FR-010, SC-005)
      (pairs: T132)
- [x] T134 [RED] Write failing test: a marker whose process is dead but which is younger than
      launch_grace (fixed clock, default 60 seconds) still makes resolve inconclusive without
      calling lookup; once the clock passes the grace period, resolve calls lookup —
      tests/integration/test_resolve.py::test_dead_but_young_marker_waits_out_grace (FR-010, FR-021)
- [x] T135 [GREEN] Implement: grace-period bound on the marker age — src/software_factory/core.py
      (FR-010, FR-021) (pairs: T134)
- [x] T188 [SKIP-TDD: test-only regression guard for mutation gaps reported on resolve, no new behavior] Write a test-only regression guard: resolve that finds the launch and resolve that does not both leave the order with no in-flight marker — tests/integration/test_resolve.py::test_resolve_clears_the_marker (FR-010, FR-021) (from: T123)
- [x] T189 [SKIP-TDD: test-only regression guard for mutation gaps reported on resolve, no new behavior] Write a test-only regression guard: when the order changes while resolve is inside lookup (for example it is cancelled), resolve does not overwrite the new state and returns the current status with no extra event — tests/integration/test_resolve.py::test_order_changed_during_lookup_is_not_overwritten (FR-010, FR-021) (from: T129)
- [x] T190 [SKIP-TDD: test-only regression guard for mutation gaps reported on resolve, no new behavior] Write a test-only regression guard: a marker carrying this process id but a token that no launch in this process registered is treated as dead, and a marker carrying a live foreign process id with an old started_at still counts as live, so resolve calls lookup in the first case and stays inconclusive without lookup in the second — tests/integration/test_resolve.py::test_marker_liveness_pid_and_token (FR-010, FR-021) (from: T133)

### Runner text

- [ ] T136 [RED] Write failing test: a launch exception carrying a marker string leaves that string
      absent from the store files, the returned error, err.__cause__ and err.__context__ —
      tests/integration/test_runner_text.py::test_launch_exception_text_never_stored (FR-015)
- [ ] T137 [GREEN] Implement: record the outcome inside except, raise after the block —
      src/software_factory/core.py (FR-015) (pairs: T136)
- [ ] T138 [RED] Write failing test: a lookup exception carrying a marker string leaves that string
      absent from the store files and from both error chain attributes —
      tests/integration/test_runner_text.py::test_lookup_exception_text_never_stored (FR-015)
- [ ] T139 [GREEN] Implement: same handling for lookup — src/software_factory/core.py (FR-015)
      (pairs: T138)
- [x] T191 [SKIP-TDD: test-only regression guard for behavior that already holds, kept after the paired test passed on arrival] Write a test-only regression guard: a launch exception carrying a marker string leaves that string absent from every file in the store, from the raised error message, arguments and representation, and from its cause and context — tests/integration/test_runner_text.py::test_launch_exception_text_never_stored (FR-015) (from: T136)
- [x] T192 [SKIP-TDD: test-only regression guard for behavior that already holds, kept after the paired test passed on arrival] Write a test-only regression guard: a lookup exception carrying a marker string leaves resolve inconclusive with that string absent from the return value, every event, the order file and the whole store, and from any raised error and its cause and context — tests/integration/test_runner_text.py::test_lookup_exception_text_never_stored (FR-015) (from: T138)

### Regression guards

- [x] T140 [SKIP-TDD: test-only regression guard, no new behavior] Write
      tests/integration/test_crash_points.py::test_crash_before_commit: a spawn child that exits
      before the first order.json replace leaves the order sealed, the attempt unconsumed and no
      launch in the fake's log (crash point 1) — tests/integration/test_crash_points.py (FR-021,
      SC-005)
- [x] T141 [SKIP-TDD: test-only regression guard, no new behavior] Write
      tests/integration/test_crash_points.py::test_recovered_dispatched_event_passes_join: after a
      child exits between the dispatch commit and its event, the next mutating call's reconcile
      appends a recovered dispatched event that passes the same SC-002 join —
      tests/integration/test_crash_points.py (SC-002, FR-012)
- [x] T142 [SKIP-TDD: test-only regression guard, no new behavior] Write
      tests/contract/test_approval_surface.py::test_only_dispatch_accepts_approval: enumerating
      OrderCore's public methods finds an approval parameter only on dispatch, so a method added
      later is covered automatically — tests/contract/test_approval_surface.py (FR-009)

## PR 5: Order book and cancel

Reads, listing, cancel and the refusal sweep. Depends on PRs 1 to 4. Owns FR-013, FR-017 and SC-004.


### Reads and listing

- [x] T143 [RED] Write failing test: get_order returns only fixed fields (id, repo, status,
      timestamps, reason) and an unknown id raises ORDER_NOT_FOUND —
      tests/unit/test_order_book.py::test_get_order_fixed_fields (FR-015, FR-013)
- [x] T144 [GREEN] Implement: get_order — src/software_factory/core.py (FR-015, FR-013)
      (pairs: T143)
- [x] T145 [RED] Write failing test: get_events returns an order's events in seq order, unchanged by
      later transitions — tests/unit/test_order_book.py::test_get_events_ordered_and_append_only
      (FR-012)
- [x] T146 [GREEN] Implement: get_events — src/software_factory/core.py (FR-012) (pairs: T145)
- [x] T147 [RED] Write failing test: orders for repos A and B list with id, repo, status and
      updated_at, filtered by status running and by repo A —
      tests/unit/test_order_book.py::test_list_across_repos_with_filters (FR-013, US4)
- [x] T148 [GREEN] Implement: list_orders with status and repo filters —
      src/software_factory/core.py (FR-013, US4) (pairs: T147)
- [x] T149 [RED] Write failing test: a repo with no orders returns an empty list, an unknown status
      raises INVALID_FILTER, and incomplete directories are not listed —
      tests/unit/test_order_book.py::test_list_edge_cases (FR-013)
- [x] T150 [GREEN] Implement: empty and invalid filter handling — src/software_factory/core.py
      (FR-013) (pairs: T149)
- [x] T151 [RED] Write failing test: get_order, get_events and list_orders each raise INVALID_ACTOR
      for a missing or unknown actor and accept model, operator and core —
      tests/unit/test_order_book.py::test_reads_check_actor (FR-020)
- [x] T152 [GREEN] Implement: actor check on read operations — src/software_factory/core.py (FR-020)
      (pairs: T151)
- [x] T193 [SKIP-TDD: test-only regression guard for mutation gaps reported on the order-book reads, no new behavior] Write a test-only regression guard: get_events on an unknown order id raises ORDER_NOT_FOUND, and the three read operations leave the whole store tree byte-identical even when the order has an unlogged commit that a mutating call would reconcile — tests/unit/test_order_book.py::test_get_events_unknown_id_and_reads_never_write (FR-012, FR-013) (from: T146)
- [x] T194 [SKIP-TDD: test-only regression guard for mutation gaps reported on the order-book reads, no new behavior] Write a test-only regression guard: list_orders skips an order that vanishes between listing and read but does not swallow any other error from reading an order — tests/unit/test_order_book.py::test_list_skips_only_vanished_orders (FR-012, FR-013) (from: T150)

### Cancel

- [x] T153 [RED] Write failing test: cancelling a sealed order and a running order each give status
      cancelled with one cancelled event whose actor is the caller's —
      tests/unit/test_order_book.py::test_cancel_sealed_and_running (FR-017, US4)
- [x] T154 [GREEN] Implement: cancel_order — src/software_factory/core.py (FR-017, US4)
      (pairs: T153)
- [x] T155 [RED] Write failing test: cancelling a draft, launching or terminal order raises
      INVALID_TRANSITION with no event, and a missing actor or actor core raises INVALID_ACTOR —
      tests/unit/test_order_book.py::test_cancel_other_states_and_actor_refused (FR-017, FR-011,
      FR-020)
- [x] T156 [GREEN] Implement: cancel state and actor checks — src/software_factory/core.py (FR-017,
      FR-011, FR-020) (pairs: T155)
- [x] T195 [SKIP-TDD: test-only regression guard for a mutation gap reported on cancel, no new behavior] Write a test-only regression guard: cancel_order on an unknown order id raises ORDER_NOT_FOUND and appends no event — tests/unit/test_order_book.py::test_cancel_unknown_order_refused (FR-017) (from: T154)

### Regression guards and verification

- [x] T157 [SKIP-TDD: test-only regression guard, no new behavior] Write
      tests/unit/test_order_book.py::test_reads_are_read_only: get_order, get_events and list_orders
      write nothing even when reconcile would have work to do — tests/unit/test_order_book.py
      (FR-012, FR-014)
- [x] T158 [SKIP-TDD: test-only regression guard, no new behavior] Write
      tests/integration/test_refusal_sweep.py::test_dispatch_after_cancel: dispatch after
      cancel_order raises ORDER_CANCELLED end to end — tests/integration/test_refusal_sweep.py
      (FR-017, FR-019)
- [x] T159 [SKIP-TDD: test-only regression guard, no new behavior] Write
      tests/integration/test_refusal_sweep.py::test_every_refusal_leaves_state_unchanged, one
      parametrized case per row of the contracts/core-api.md refusal table: ORDER_NOT_FOUND for
      every operation that takes an order id (update_draft, seal_order, dispatch, resolve,
      cancel_order, get_order, get_events); INVALID_ACTOR for every operation; ORDER_SEALED;
      MISSING_FIELD; INVALID_FIELD; UNKNOWN_RUNNER at seal and dispatch; SECRET_IN_BRIEF;
      ORDER_CANCELLED; NOT_SEALED; ALREADY_DISPATCHED; HASH_MISMATCH; APPROVAL_REQUIRED;
      INVALID_TRANSITION for seal, resolve and cancel; INVALID_FILTER. Every seeded state is already
      reconciled (last event version equals order.json version), so no recovered event can appear.
      Each asserts the named code, byte-identical request.json and order.json, and an event log that
      grows by one dispatch_refused event only for a dispatch refusal of an existing order —
      tests/integration/test_refusal_sweep.py (SC-004)
- [x] T160 [SKIP-TDD: test-only regression guard, no new behavior] Write
      tests/contract/test_sc_coverage.py::test_every_success_criterion_has_a_test: an explicit
      SC-to-test mapping held in the test module (SC-001 to SC-006, each to its test node ids) where
      every listed node id exists in the collected suite — tests/contract/test_sc_coverage.py
      (SC-001, SC-002, SC-003, SC-004, SC-005, SC-006)
- [x] T196 [RED] Write failing test: sealing an order whose required fields have the wrong type (a boolean intent, a number brief, a list repo, a boolean model, a boolean deliverable predicate) is refused with INVALID_FIELD naming that field and the order stays draft — tests/unit/test_seal.py::test_seal_rejects_wrong_typed_required_fields (FR-002) (from: T068)
- [x] T197 [GREEN] Implement: field-specific type checks for the required fields before sealing — src/software_factory/core.py (FR-002) (from: T068) (pairs: T196)
- [x] T198 [RED] Write failing test: create_order and update_draft refuse a non-string key anywhere inside a draft field with INVALID_FIELD before anything is written, so the key is never turned into text and sealed — tests/unit/test_create.py::test_draft_refuses_non_string_nested_keys (FR-001) (from: T061)
- [x] T199 [GREEN] Implement: nested key check on draft input in create_order and update_draft — src/software_factory/core.py (FR-001) (from: T062) (pairs: T198)
- [x] T200 [RED] Write failing test: when a draft update was committed but its event was never appended, the next update_draft recovers that event first, so event versions stay contiguous and the original actor is kept — tests/unit/test_create.py::test_update_draft_recovers_missing_event_first (FR-012) (from: T065)
- [x] T201 [GREEN] Implement: reconcile under the order lock before another draft commit — src/software_factory/core.py (FR-012) (from: T066) (pairs: T200)
- [x] T202 [RED] Write failing test: a launch marker whose pid is alive but whose recorded process start time differs from that process is treated as a dead launch by resolve, so a reused pid is not mistaken for the launcher — tests/integration/test_resolve.py::test_reused_pid_marker_is_not_alive (FR-021) (from: T127)
- [x] T203 [GREEN] Implement: record the launching process start time in the marker and compare it when checking the process — src/software_factory/core.py (FR-021) (from: T128) (pairs: T202)
- [x] T204 [RED] Write failing test: cancelling a draft that has an unlogged update commit raises INVALID_TRANSITION and appends no event, including the recovered one — tests/unit/test_order_book.py::test_refused_cancel_appends_no_recovered_event (FR-017) (from: T153)
- [x] T205 [GREEN] Implement: validate the cancel transition from the current status under the lock before reconciling — src/software_factory/core.py (FR-017) (from: T154) (pairs: T204)
- [x] T206 [SKIP-TDD: test-only regression guard for a crash reported on mixed key types, no new behavior] Write a test-only regression guard: a draft field dict that mixes integer and string keys is refused with INVALID_FIELD instead of crashing — tests/unit/test_create.py::test_draft_refuses_mixed_key_types (FR-001) (from: T198)
- [x] T207 [RED] Write failing test: the secret scan also reads strings inside tuples and dict keys, so a token in a tuple item or used as a nested key is refused with the secret refusal at a path naming that spot, and never echoes the value — tests/unit/test_secret_scan.py::test_tuples_and_dict_keys_are_scanned (FR-016) (from: T053)
- [x] T208 [GREEN] Implement: walk tuples and dict keys in the secret scan leaf walk — src/software_factory/secrets_scan.py (FR-016) (from: T054) (pairs: T207)
- [x] T209 [RED] Write failing test: ordinary hyphenated words that contain sk- inside a longer word (disk-, risk-, task- phrases of twenty or more characters) are not mistaken for an api key, while a real sk- key at the start of a line, after a space, an equals sign or a quote is still refused — tests/unit/test_secret_scan.py::test_hyphenated_words_are_not_api_keys (FR-016) (from: T053)
- [x] T210 [GREEN] Implement: require a non-alphanumeric boundary before the sk- api key pattern — src/software_factory/secrets_scan.py (FR-016) (from: T054) (pairs: T209)
- [x] T161 [VERIFY: check] the whole suite passes; the conftest hook fails the run on any skipped
      test (SC-001, SC-002, SC-003, SC-004, SC-005, SC-006)
      check: `uv run pytest -q`
      evidence: check exit=0 tree=862865b06e08b018c8efc97eee648df047b14997 log-sha256=3c31e0ee1dfa9fcc2c1ce607849b4b51ebde83202bd6484d023ce2c785ea8491 at=2026-12-02T19:36:44Z
