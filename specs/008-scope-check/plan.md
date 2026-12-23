# Implementation Plan: Scope Check

**Branch**: `008-scope-check` | **Date**: 2026-12-22 | **Spec**: [spec.md](spec.md)

## Summary

Verification gains a `scope` check: it reads the net tree difference from `base_sha` to the head and
fails the order when a protected path changed or a base test file is gone, unless the sealed
`allow_paths` covers it. The rules live in one pure module. The verifier port gains one read. The
store gains one check kind (schema version 4). `sf` gains `--allow-path` and shows the list and the
offending paths.

## Technical Context

**Language/Version**: Python, as `pyproject.toml` sets it; standard library only (`fnmatch`)

**Storage**: SQLite order store, schema 3 to 4 (research R6)

**Testing**: pytest, fakes under `tests/fakes`, real temporary git repositories for the adapter

**Target Platform**: macOS or Linux, single operator, local repository

**Project Type**: library with one CLI entry point (`sf`)

**Performance Goals**: SC-006: a 5,000-path difference stores at most 100 rows; under 1 s on the fake
port, under 5 s on a real repository

**Constraints**: the judgement reads git objects only, runs no repository code, and never stores a
raw path

**Scale/Scope**: one new module, about six touched, five layers

## Constitution Check

| Principle | How the design holds it | Gate |
|---|---|---|
| I Sealed order is what runs | `allow_paths` is a predicate field under the request hash (R3) | pass |
| II Human approves | `order new` and `order seal` print the list before `dispatch` | pass |
| III Done is decided by the core | the core judges from git facts; nothing comes from the runner | pass |
| IV Ports, no speculative ports | one method on the existing verifier port; the rules are pure | pass |
| V Runner output is untrusted | paths are stored and shown only escaped, as bounded tokens (R7) | pass |
| VI Traces to an order id | rows belong to the order's verification | pass |
| VII Test-first | every layer starts RED; no skips | pass |
| VIII Prove before building, stay small | R1 spiked; no configuration, no per-repo lists | pass |

Re-checked after design: no change, no deviation to justify.

## Project Structure

```text
specs/008-scope-check/
├── spec.md  plan.md  research.md  data-model.md  quickstart.md
├── contracts/  cli.md  verification.md
└── tasks.md                  (tasks stage)

src/software_factory/
├── scope.py                  new: protected and test rules, allow list, escaping
├── verification_checks.py    scope rows after pr and settings
├── verifier.py               Change (layer 1), Verifier.changes (layer 4)
├── verifiers/local_git.py    changes() over diff-tree
├── core.py                   seal validation, get_allow_paths
├── lifecycle.py              actor entry for get_allow_paths
├── sqlite_store.py           schema version 4
└── cli.py                    --allow-path, seal and status output

tests/
├── unit/         test_scope_rules.py (new), test_verification_checks.py, test_seal.py,
│                 test_actors.py, test_cli_parse.py, test_store_open.py, test_fake_verifier.py
├── integration/  test_store_migration_v4.py (new), test_store_migration.py,
│                 test_store_migration_v3.py, test_store_open_race.py, test_local_git_verifier.py,
│                 test_verify_real_git.py, test_verify_order.py, test_verify_concurrency.py,
│                 test_cli_journey.py
├── contract/     test_sc_coverage.py
├── support/      coverage_map.py (SC_COVERAGE_008)
└── fakes/        verifier.py
```

## Design notes

- **Evaluation order** in `verification_checks.evaluate`: `scope` is judged before the verify
  commands run and its rows are appended after `settings`; a fake-verifier call log pins the order. It
  asks `is_ancestor` itself. Tests cover a diverged base with an invalid `min_commits_past_base`, and
  `is_ancestor` raising.
- **Commands are split once**: FR-004(b) uses the same parsing as the `verify` rows. A malformed
  entry names nothing and fails its own row. `scope.py` takes argument lists, never command strings.
- **Existing expectations change in layer 2**: the schema version 3 assertions in
  `test_store_open.py` (and its "newer" case, 4 to 5), `test_store_migration.py`,
  `test_store_migration_v3.py` and `test_store_open_race.py` move to 4. The v3 tests keep asserting
  what v3 added; only the final version number changes. The fresh-store path applies v4 too.
- **Existing expectations change in layer 4**: every verified order gains one row.
  `test_verify_order.py`, `test_verify_concurrency.py` (`CHECK_ROWS` 7 to 8),
  `test_verify_real_git.py`, `test_local_git_verifier.py` (the `5 + len(verify)` count, and `changes`
  in the hooks-off table), and `test_verification_checks.py` (`REASONS`, expected kinds, and the tests
  that assume `pr` or `settings` is last).
- **Amendments** go in the layer that changes the behaviour. Layer 3: 007's `order new` and
  `order seal` rows and FR-006's escaped path. Layer 4: 007's `order status` row and its Out of Scope
  entry, and 006's FR-004 and counts. 007's ledger is `contracts/amendments.md`; 006 has none, so
  layer 4 creates `specs/006-verification-results/contracts/amendments.md`.
- **Acceptance** is run by hand (quickstart), with no new `acceptance/` test. SC-006's timing tests
  live in `test_verification_checks.py` and `test_verify_real_git.py`.
- **Build on a scratch store**: `sf` is an editable install, so any `sf` command run while layers 2
  to 5 are in progress uses `SF_HOME=<scratch>` until layer 2 is merged. A half-written migration
  that reached the real store would never be re-applied.

## PR Stack (gh stack, bottom to top)

| PR | Branch | Contents | FR |
|---|---|---|---|
| 1 | `008-scope-check-1-rules` | spec and plan docs, `Change`, `scope.py`, `test_scope_rules.py` | FR-003 to FR-009 (rules) |
| 2 | `008-scope-check-2-store` | schema version 4, migration tests | FR-016 |
| 3 | `008-scope-check-3-allow` | seal validation, `get_allow_paths`, `--allow-path`, `new` and `seal` output, 007 `new`/`seal` amendment, `docs/architecture.md` (new read) | FR-009 to FR-011 |
| 4 | `008-scope-check-4-check` | port read, adapter, fake, `scope` rows, `status` lines, 006 and 007 `status` amendments, README, `docs/architecture.md` (check kinds, adding `settings` and `scope`) | FR-001, FR-002, FR-012 to FR-015, FR-017 |
| 5 | `008-scope-check-5-acceptance` | SC coverage map, `acceptance-runs.md`, README roadmap marks 008 built. Merge waits for one paid run by Angel | FR-018, SC-001 to SC-007 |

Each layer is green and mergeable on its own. Allowing (layer 3) lands before enforcing (layer 4), so
an order placed after layer 3 can always allow what it needs. Before layer 4 merges, run
`sf order list` and settle or re-place any sealed, unverified order.

## Risks

| Risk | Signal | Response |
|---|---|---|
| The real store migrates as soon as `sf` runs on layer 2 or later, and older code then refuses it | `sf` refuses the store after switching branches back | keep the `.v3.bak`; do not switch back past layer 2 once `sf` has run |
| An order sealed before layer 4 that must touch a protected path | it ends `partial` | place it again with `--allow-path` (Angel's ruling) |
| The closed lists miss a repository's runner config | a config edit passes `scope` | add the name by amending the spec |
| Honest orders fail often | `scope` failures in real use | the check names the path; `--allow-path` is the remedy |

## Complexity Tracking

No constitution violation to justify.
