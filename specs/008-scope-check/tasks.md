# Tasks: Scope Check

**Input**: [spec.md](spec.md), [plan.md](plan.md), [research.md](research.md),
[data-model.md](data-model.md), [contracts/](contracts/), [quickstart.md](quickstart.md)

**Tests**: required, test-first (constitution VII). Every `[GREEN]` satisfies the one `[RED]` it
names. A `[RED]` is seen failing before its `[GREEN]` starts. No skip or xfail.

**Organization**: by the plan's five PR layers, bottom to top. `[US1]` to `[US5]` name the spec's
user stories. `[P]` marks a task that can run beside its neighbours.

**Every task**: run tests with `uv run pytest`. While layers 2 to 5 are in progress, any `sf` command
uses a scratch `SF_HOME` (quickstart.md), never the real store.

## PR 1: Scope rules (`008-scope-check-1-rules`)

Pure module `src/software_factory/scope.py`, no I/O. Carries the spec and plan documents.

### Allow list

- [x] T001 [RED] [US2] Write failing tests: `allow_paths_problem` refuses each FR-009 class (not a list; more than 100 entries; an entry that is not a string, is empty, is `.` or `./`, starts `./` or `/`, is not valid UTF-8 (a surrogate), holds `\`, `//`, a control character or NUL, has a `.`, `..` or `.git` component, or exceeds 255 bytes) and accepts a path that does not exist — `tests/unit/test_scope_rules.py::test_allow_paths_validation` (FR-009, SC-004)
- [x] T002 [GREEN] [US2] Implement `allow_paths_problem(value)` — `src/software_factory/scope.py` (FR-009) (pairs: T001)
- [x] T003 [RED] [US2] Write failing tests for `covers(allow_paths, path)`: exact entry; `dir/` prefix; near misses still offend (`tests` for a directory, a different case, a parent without `/`); `.claude/` does not cover the path `.claude` — `tests/unit/test_scope_rules.py::test_entry_covers_path` (FR-008, SC-003)
- [x] T004 [GREEN] [US2] Implement `covers(allow_paths, path)` (byte-exact, no other wildcard) — `src/software_factory/scope.py` (FR-008) (pairs: T003)

### Protected paths and removed tests

- [x] T005 [RED] [US1] Write failing tests: `offences` reports `protected_path_changed` for each FR-003 rule, matched ignoring case, for added, removed, modified, mode-only and type-changed entries, including a symlink or gitlink named `.claude`, `.github` itself as an entry, and the root-only names (the same name deeper does not offend) — `tests/unit/test_scope_rules.py::test_protected_paths` (FR-002, FR-003, SC-001)
- [x] T006 [GREEN] [US1] Implement the built-in protected rules in `offences(changes, argvs, existing, allow_paths)` returning `(path, reason)` pairs; add the frozen dataclass `Change(path: str, base_mode: str, head_mode: str)` (`000000` means absent; `path` decoded with `surrogateescape`) — `src/software_factory/scope.py`, `src/software_factory/verifier.py` (FR-003) (pairs: T005)
- [x] T007 [RED] [US1] Write failing tests: every FR-004(a) name at any depth, ignoring case (`tests/Conftest.py`, `pytest.toml`, `Taskfile.dist.yml`, `jest.config.*`); `pyproject.toml`, `package.json`, `Cargo.toml`, `go.mod`, `setup.cfg` do not offend — `tests/unit/test_scope_rules.py::test_verify_config_names` (FR-004, SC-001)
- [x] T008 [GREEN] [US1] Implement the closed name list — `src/software_factory/scope.py` (FR-004) (pairs: T007)
- [x] T009 [RED] [US1] Write failing tests for named files: any argv element, the first included (the caller passes them with any leading `./` already removed); offends only when it existed at base (in `existing`, or a changed path equal ignoring case has `base_mode != 000000`); a changed path equal ignoring case is protected (case-variant copy; command spelling `Scripts/verify.sh`); an argument naming nothing at base does not offend — `tests/unit/test_scope_rules.py::test_command_named_paths` (FR-004, SC-001)
- [x] T010 [GREEN] [US1] Implement the named-path rule; argv lists arrive already split — `src/software_factory/scope.py` (FR-004) (pairs: T009)
- [x] T011 [RED] [US3] Write failing tests: `test_removed` for one delete, rename, move and replace-by-link case per FR-006 rule, and one replaced by a directory (`tests/test_a.py` becomes `tests/test_a.py/x`); `specs/` is not a test directory; adding or modifying a test offends nothing; a path both protected and a test gives one `protected_path_changed`; a covering entry on the old path allows it; pairs come back sorted by path bytes — `tests/unit/test_scope_rules.py::test_removed_test_files` (FR-005, FR-006, FR-007, SC-002, SC-003)
- [x] T012 [GREEN] [US3] Implement the test-file rules and byte ordering — `src/software_factory/scope.py` (FR-006, FR-007) (pairs: T011)

### Printed form

- [x] T013 [RED] [US4] Write failing tests: `escape` turns every byte outside `[A-Za-z0-9._/@+-]` (spaces, `\`, `[`, newlines, non-UTF-8 surrogates) into `\xNN` and does not cut — `tests/unit/test_scope_rules.py::test_escape` (FR-012)
- [x] T014 [GREEN] [US4] Implement `escape(text)` — `src/software_factory/scope.py` (FR-012) (pairs: T013)

## PR 2: Store schema version 4 (`008-scope-check-2-store`)

- [x] T015 [RED] Write failing tests: a version 3 store migrates to 4 with every row unchanged, a `.v3.bak` backup and passing integrity checks; versions 1 and 2 reach 4; a fresh and a migrated store accept a `scope` check row. In the same task move the version assertions from 3 to 4 in `tests/unit/test_store_open.py` (and its "newer, refused" case from 4 to 5), `tests/integration/test_store_migration.py`, `tests/integration/test_store_migration_v3.py` (what v3 added stays asserted) and `tests/integration/test_store_open_race.py` — `tests/integration/test_store_migration_v4.py` (FR-016)
- [x] T016 [GREEN] Implement: freeze version 3's kind list, add `_v4_statements()` rebuilding `verification_checks` to admit `scope`, `SCHEMA_VERSION = 4`, migrations 1: v2+v3+v4, 2: v3+v4, 3: v4, and apply v4 on a fresh store — `src/software_factory/sqlite_store.py` (FR-016) (pairs: T015)

## PR 3: Seal and allow a path (`008-scope-check-3-allow`)

Nothing judges `scope` yet, so an order can list paths before the check can block it.

### Core

- [x] T017 [RED] [US2] Write failing tests: `seal_order` refuses an invalid `allow_paths` with `INVALID_FIELD`, `field=allow_paths`, before `UNKNOWN_RUNNER`, and writes nothing; a draft without the field, or naming an absent path, seals — `tests/unit/test_seal.py` (FR-009, FR-010, SC-004)
- [x] T018 [GREEN] [US2] Implement seal validation through `scope.allow_paths_problem` — `src/software_factory/core.py` (FR-009) (pairs: T017)
- [x] T019 [RED] [US2] Write failing tests: `get_allow_paths(actor, order_id) -> list[str] | None` returns escaped strings for every actor that may call `get_order`, `[]` when the field is absent, `None` for a draft and for a sealed value FR-009 refuses; as a regression pin expected to pass already, `verify_order` refuses a sealed `allow_paths` changed in the store with `HASH_MISMATCH` — `tests/unit/test_seal.py`, `tests/unit/test_actors.py` (FR-010, FR-011, SC-004)
- [x] T020 [GREEN] [US2] Implement `get_allow_paths` and its actor entry — `src/software_factory/core.py`, `src/software_factory/lifecycle.py` (FR-011) (pairs: T019)

### CLI

- [x] T021 [RED] [US2] Write failing tests: `sf order new` parses `--allow-path` repeatedly, one value each, keeping order — `tests/unit/test_cli_parse.py` (FR-011)
- [x] T022 [GREEN] [US2] Implement the argument (`action="append"`) — `src/software_factory/cli.py` (FR-011) (pairs: T021)
- [x] T023 [RED] [US2] Write failing tests: `order new` stores the values in `deliverable_predicate.allow_paths` in order and prints `allow_paths=` escaped, uncut, space separated; `allow_paths=[]` when empty; `--json` gives an array — `tests/integration/test_cli_journey.py` (FR-010, FR-011)
- [x] T024 [GREEN] [US2] Implement the predicate field and the small list type that `_plain` recognises before its JSON list rendering — `src/software_factory/cli.py` (FR-011) (pairs: T023)
- [x] T025 [RED] [US2] Write failing tests: an invalid value (FR-009) is refused `INVALID_FIELD` naming `allow_paths` with no order and no event created — `tests/integration/test_cli_journey.py` (FR-009, FR-011, SC-004)
- [x] T026 [GREEN] [US2] Implement validation before `create` — `src/software_factory/cli.py` (FR-011) (pairs: T025)
- [x] T027 [RED] [US2] Write failing tests: an entry without a trailing `/` naming a directory at `base_sha` is refused, also when `sf` runs from a subdirectory; a symlink name such as `.claude` is accepted — `tests/integration/test_cli_journey.py` (FR-011)
- [x] T028 [GREEN] [US2] Implement the directory test with `git cat-file -t <base_sha>:<entry>` answering `tree` — `src/software_factory/cli.py` (FR-011) (pairs: T027)
- [x] T029 [RED] [US2] Write failing tests: `order seal` prints the sealed `allow_paths` read back from the sealed request, `[]` when empty, an array with `--json` — `tests/integration/test_cli_journey.py` (FR-011)
- [x] T030 [GREEN] [US2] Implement the `seal` output through `get_allow_paths` — `src/software_factory/cli.py` (FR-011) (pairs: T029)

### Documents and check

- [x] T031 [SKIP-TDD: documents only] Amend 007's `order new` and `order seal` rows and FR-006 (escaped path as a fixed field), with ledger entries in `specs/007-order-cli/contracts/amendments.md`; add `get_allow_paths` to `docs/architecture.md` (FR-011)
- [x] T032 [VERIFY: attest] The quickstart's "By hand" steps print `allow_paths=.github/workflows/` from `order new` and from `order seal`, on a scratch `SF_HOME` (FR-011)
      attest: the two printed lines, and the scratch `SF_HOME` path used
      evidence: attest at=2026-12-23T00:55:23Z — Angel chose "Accept it" for this evidence: on the scratch store SF_HOME=/private/tmp/claude-501/sf.LyNot6, `sf order new ... --allow-path .github/workflows/` printed `allow_paths=.github/workflows/`, and `sf order seal` printed the same line. Claude ran the commands.

## PR 4: The check (`008-scope-check-4-check`)

### Port

- [x] T033 [RED] [US1] Write failing tests on real temporary repositories: `changes(repo, base, head)` reports add, delete, modify, mode, type change, a rename as delete plus add (also with `diff.renames=true`), a gitlink (also with `diff.ignoreSubmodules=all`), a non-UTF-8 name built with `git mktree`; raises on a git failure; add `changes` to the hooks-off call table — `tests/integration/test_local_git_verifier.py` (FR-002, FR-017)
- [x] T034 [GREEN] [US1] Implement `Verifier.changes` on the protocol and the adapter: `diff-tree -r -z --no-renames --full-index --ignore-submodules=none --end-of-options` through `_read` — `src/software_factory/verifier.py`, `src/software_factory/verifiers/local_git.py` (FR-002) (pairs: T033)
- [x] T035 [RED] [US1] Write failing test: the fake answers `changes` with `[]` unless scripted, and a scripted list otherwise; add `changes: [repo, base, head]` to `PORT_PARAMETERS` — `tests/unit/test_fake_verifier.py` (FR-017)
- [x] T036 [GREEN] [US1] Implement the fake method — `tests/fakes/verifier.py` (FR-017) (pairs: T035)

### Scope rows

- [x] T037 [RED] [US1] Write failing test: with nothing offending there is one `scope` `pass` row, `ref` null, after `pr` and after `settings`, and the verifier call log shows `changes` before `run_commands` while the rows stay last. In the same task update existing expectations, noting why: `REASONS`, expected kinds and the "`pr`/`settings` is last" tests in `tests/unit/test_verification_checks.py`; row counts in `tests/integration/test_verify_order.py`, `test_verify_concurrency.py` (`CHECK_ROWS` 7 to 8), `test_verify_real_git.py`, `test_local_git_verifier.py` (`5 +` to `6 + len(verify)`) — `tests/unit/test_verification_checks.py` (FR-001, FR-002, SC-005)
- [x] T038 [GREEN] [US1] Implement the appended `scope` row from `changes` and `scope.offences`, with `allow_paths` read from the sealed predicate (absent is `[]`), judged before the verify commands run — `src/software_factory/verification_checks.py` (FR-001, FR-010) (pairs: T037)
- [x] T039 [RED] [US1] Write failing tests: one `fail` row per offending path in byte order with its reason, escaped `ref`, `found` = total, `needed`/`exit_code`/`duration_ms` null, order `partial`; an allowed path passes. In the same task add a `_REASON_CASES` entry for `protected_path_changed` and `test_removed` and add both to the `reason` closed-set row of `specs/006-verification-results/data-model.md` (tests read that file; do not extend its Precedence table) — `tests/unit/test_verification_checks.py` (FR-005, FR-007, FR-012, SC-001, SC-002, SC-003)
- [x] T040 [GREEN] [US1] Implement the failing rows — `src/software_factory/verification_checks.py` (FR-012) (pairs: T039)
- [x] T041 [RED] [US4] Write failing tests: 5,000 offending paths store 100 rows with `found=5000`, `ref` cut at 200 bytes, under 1 s on the fake port and under 5 s on a real repository — `tests/unit/test_verification_checks.py`, `tests/integration/test_verify_real_git.py` (FR-012, SC-006)
- [x] T042 [GREEN] [US4] Implement the row cap and the `ref` cut — `src/software_factory/verification_checks.py` (FR-012) (pairs: T041)
- [x] T043 [RED] [US1] Write failing tests: `branch` failed gives one `not_evaluated` `branch_failed` row; a base that is not an ancestor gives `commits_failed`; `commits` failing `too_few_commits` still evaluates `scope` — `tests/unit/test_verification_checks.py` (FR-013)
- [x] T044 [GREEN] [US1] Implement both, `scope` calling `is_ancestor` itself — `src/software_factory/verification_checks.py` (FR-013) (pairs: T043)
- [x] T045 [RED] [US1] Write failing tests: an invalid sealed `allow_paths` gives one `fail` `invalid_predicate` row, also when the base is not an ancestor, and yields to `branch_failed`; an invalid `min_commits_past_base` with a diverged base still gives `commits_failed` — `tests/unit/test_verification_checks.py` (FR-009, FR-013)
- [x] T046 [GREEN] [US1] Implement the validation and precedence — `src/software_factory/verification_checks.py` (FR-013) (pairs: T045)
- [x] T047 [RED] [US1] Write failing tests: a raise from `is_ancestor` or `changes` gives one `fail` `check_error` row and no exception leaves verify; a base that is not an ancestor with `changes` raising gives `commits_failed` — `tests/unit/test_verification_checks.py` (FR-013)
- [x] T048 [GREEN] [US1] Implement the error row — `src/software_factory/verification_checks.py` (FR-013) (pairs: T047)
- [x] T049 [RED] [US1] Write failing test: `file_kind` is asked at base only for command arguments equal to a changed path ignoring case, and any answer but `absent` protects it (editing `./scripts/verify.sh` fails, the leading `./` removed here); a raise from `file_kind` gives `check_error`; a malformed command names nothing; `settings` is neither read nor changed by `scope` — `tests/unit/test_verification_checks.py` (FR-004, FR-014, SC-001)
- [x] T050 [GREEN] [US1] Implement: split each command once, shared with the `verify` rows, remove a leading `./` from each argument, and build `existing` — `src/software_factory/verification_checks.py` (FR-004) (pairs: T049)

### Status output

- [x] T051 [RED] [US4] Write failing tests: `order status` prints `scope_fail_1` to `scope_fail_10` as `<reason> <escaped path>` with single backslashes, `scope_more=+N more` (N = `found` minus shown), a path-less row as its reason alone with no `scope_more`, no line for `not_evaluated`, same keys with `--json`; the read operation returns every stored row — `tests/integration/test_cli_journey.py` (FR-015, SC-007)
- [x] T052 [GREEN] [US4] Implement the status lines — `src/software_factory/cli.py` (FR-015) (pairs: T051)

### Documents and gate

- [x] T053 [SKIP-TDD: documents only] Amend 006 (`spec.md` FR-004 table, row counts and SC-002 formula; `data-model.md` check kinds and, in its reason-to-kinds table, `scope` rows for the two new reasons and for `branch_failed`/`commits_failed`, leaving its Precedence table as it is; record T039's reason-row edit in the ledger) with a new `specs/006-verification-results/contracts/amendments.md`; 007's `order status` row and its Out of Scope entry; README operator section (`--allow-path`, what `scope` protects, place the order again); `docs/architecture.md` check kinds (`settings`, `scope`) (FR-001, FR-015)
- [x] T054 [VERIFY: attest] Before this layer merges, no sealed, unverified order remains on the real store, or each was placed again with the paths it needs (FR-001)
      attest: the `sf order list` output
      evidence: attest at=2026-12-23T02:57:05Z — Angel chose "Accept it" for this evidence in place of `sf order list` output: a read-only query of ~/.software-factory/factory.db (schema version 3, `sf` not run) gave 5 cancelled, 2 delivered, 1 failed, and no draft or sealed order. Claude ran the query.

## PR 5: Acceptance (`008-scope-check-5-acceptance`)

- [x] T055 [RED] [US5] Write failing test: `SC_COVERAGE_008` holds exactly `008/SC-001` to `008/SC-007`, each naming existing artifacts — `tests/contract/test_sc_coverage.py::test_every_008_success_criterion_has_named_tests` (FR-017)
- [x] T056 [GREEN] [US5] Implement the map and create `specs/008-scope-check/acceptance-runs.md` — `tests/support/coverage_map.py` (FR-017) (pairs: T055)
- [x] T057 [VERIFY: check] The default suite passes with 0 skipped or xfail tests (SC-005)
      check: `uv run pytest -q`
      evidence: check exit=0 tree=cd997f3e024733330f38a1d379fba7e20a6df69b log-sha256=5a06896cb67683bfaa3296e003a33391ac4061b548b0d26f9cd746ced5aecd29 at=2026-12-23T03:34:24Z
- [ ] T058 [VERIFY: attest] [US5] One paid acceptance run (quickstart.md), after layer 4 is merged, ends `partial` with `scope` the only failing check (FR-018, SC-007)
      attest: order id, the `sf order status` output and the stored `scope` row, recorded in `acceptance-runs.md`
- [x] T059 [SKIP-TDD: documents only] Mark 008 built in the README roadmap — `README.md` (FR-018)

## Dependencies and order

- Layers merge in order 1 to 5. Layer 3 needs `scope.py` (1); layer 4 needs the store kind (2), the
  rules (1) and the allow list (3); layer 5 needs 4 merged for the paid run.
- Stories: US2 (allow) lands before US1 and US3 are enforced, on purpose, so no new order is blocked
  by a path it could not allow. US1 and US3 share `scope.py` and are enforced together in layer 4.
- Parallel: PR 1 and PR 2 touch no common file and can be built side by side before stacking. Inside a
  layer, tasks share files, so they run in order.
- Smallest useful cut: layers 1 to 4 (the check works). Layer 5 proves it on a real run.

## Independent test per story

| Story | Proven by |
|---|---|
| US1 protected paths | T005 to T010, T037 to T040 |
| US2 allow a path | T001 to T004, T017 to T030, T032 |
| US3 removed tests | T011, T012, T039 |
| US4 see the paths | T013, T014, T041, T051, T052 |
| US5 acceptance | T055 to T058 |
