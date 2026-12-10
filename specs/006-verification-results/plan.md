# Implementation Plan: Verification and Result Storage

**Branch**: `006-verification-results` | **Date**: 2026-12-10 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `specs/006-verification-results/spec.md`

## Summary

The core gains `verify_order` and `get_verification`. Verify claims the order, takes the outputs from
`collect` (005), evaluates the sealed predicate through a new `Verifier` port, and commits the
verification, its check rows, the status change and one event in a single store transaction. The
store moves to schema version 2 (three tables, a forward migration, four new questions). The only
adapter, `local_git`, reads git and runs the sealed commands in a throwaway detached checkout of
`head_sha`, with no shell, a three-variable environment and hard time bounds. The decision logic is a
pure function over a fake-able fact reader, so the default suite proves it without a subprocess.
005's teardown is amended so an unverified finished order cannot lose its checkout.

## Technical Context

**Language/Version**: Python 3.12 (existing `requires-python >=3.12`)

**Primary Dependencies**: standard library only (`sqlite3`, `subprocess`, `shlex`, `signal`);
installed `git`. No new Python dependency.

**Storage**: the existing SQLite store at schema version 2; throwaway checkouts under
`<SF_VERIFY_ROOT>` (default `~/.software-factory/verifications`, mode 0700, outside the store).

**Testing**: pytest via `uv run pytest -q`; a faked `Verifier` and fake runner for decisions, real
temporary git repositories for the adapter, an injected clock and injectable limits. The paid real-CLI
test lives in `acceptance/`, outside `testpaths`.

**Target Platform**: macOS and Linux, local disk.

**Project Type**: library modules inside the existing single project.

**Performance Goals**: suite grows by under 60 s (SC-008); migration of 1,000 orders under 5 s (SC-006).

**Constraints**: no shell; commands bounded (600 s each, 3600 s total, injectable); no command output,
environment or path text stored or returned; environment `PATH`, `HOME`, `USER`; core does no I/O
beyond the store (constitution IV).

**Scale/Scope**: single operator, a few hundred orders, one verifier adapter.

## Constitution Check

*GATE: passes before Phase 0 research; re-checked after Phase 1 design.*

| Principle | Status | How the plan meets it |
|---|---|---|
| I. Sealed order is what runs | Pass | Only the sealed predicate and `verify[].cmd` are used; the request hash is re-checked before `collect` and before any command. The verification records the hash it judged. |
| II. Human approves every dispatch | **Deviation, justified** | Core unchanged. Verification runs approved commands and dispatches nothing. The paid acceptance run dispatches without a per-order prompt behind one typed confirmation, as in 004 and 005. |
| III. Done decided by the core | Pass | `delivered` and `partial` are reachable only through `verify_order`, which decides from stored check results. A required PR is `not_evaluated`, never assumed. |
| IV. Ports and adapters | Pass | A `Verifier` port at the git and process boundary; the core orchestrates and decides. Two implementations are concretely next-to-exist (the fake in tests, `local_git`), and a sandbox adapter is the stated next one. |
| V. Runner output untrusted | **Deviation, justified** | Only an exit code, duration, counts and fixed reason codes are kept; output goes to `/dev/null`. Verification does run code the runner wrote: it does so in a throwaway checkout, with a three-variable environment, own process group and hard bounds; sandboxed verification waits for the placements feature (research R5). |
| VI. Everything traces to an order id | Pass | Every row, claim, event and throwaway path is keyed by order id. |
| VII. Test-first, fakes over prose gates | Pass | Each task is RED first; fakes with call counts prove "0 collect calls", "no command run" and "one verification". 0 skipped (SC-008). |
| VIII. Prove before building | Pass | No unproven external behaviour is relied on: git plumbing is deterministic and tested on real repositories first (PR 3); process-group kill is tested with a hanging stand-in command. S3 is a test, not a spike. |

## Project Structure

### Documentation (this feature)

```text
specs/006-verification-results/
├── spec.md
├── plan.md                     # this file
├── research.md                 # R1-R8
├── data-model.md
├── quickstart.md
├── contracts/core-operations.md
├── contracts/verifier-port.md
├── contracts/store-api.md
├── acceptance-runs.md          # PR 5
└── tasks.md                    # /spec-kit-dev:tasks
```

### Source Code (repository root)

```text
src/software_factory/
├── verifier.py                 # PR 2: Verifier port, Facts and CommandResult types, limits
├── verification_checks.py      # PR 2: pure decision: predicate + facts -> check rows + outcome
├── verification.py             # PR 4: Verification mixin of OrderCore (verify_order, get_verification)
├── verifiers/
│   ├── __init__.py             # PR 3
│   └── local_git.py            # PR 3: git facts, throwaway checkout, bounded commands
├── sqlite_store.py             # PR 1: schema v2, migration, claim, commit(verification=), reads, questions
├── errors.py                   # PR 4: VERIFY_IN_PROGRESS
├── lifecycle.py                # PR 4: ALLOWED_ACTORS rows verify_order, get_verification
├── run_control.py              # PR 4: teardown_order accepts delivered/partial, refuses unverified running
└── core.py                     # PR 4: mix in Verification; constructor takes verifier and limits

tests/
├── fakes/verifier.py           # PR 2: FakeVerifier with call counts and a durable log
├── unit/test_verification_checks.py            # PR 2: table, invalid_predicate, row counts, seeded sweep
├── unit/test_store_verification.py             # PR 1: tables, immutability, claim, questions
├── integration/test_store_migration.py         # PR 1: v1 -> v2, fault points, 1,000 orders
├── integration/test_local_git_verifier.py      # PR 3: real repos, S3 replay, timeouts, symlinks
├── integration/test_verify_order.py            # PR 4: Story 1 and 3 scenarios
├── integration/test_verify_concurrency.py      # PR 4: claim, takeover, SC-003, SC-004
├── integration/test_verify_text.py             # PR 4: output marker never stored (SC-005)
└── contract/test_sc_coverage.py                # PR 5: 006 success criteria

acceptance/test_verify_real.py                  # PR 5
scripts/acceptance_claude_local.py              # PR 5: a verify target
Taskfile.yml                                    # PR 5: acceptance:verify, verification:time
specs/006-verification-results/acceptance-runs.md   # PR 5
docs/lifecycle.md                               # PR 4: generated annotation
```

**Structure Decision**: one module for the pure decision, one for the core mixin, one adapter, kept
out of `core.py` (620 lines) and `sqlite_store.py` (934), which only gain store methods.

**Existing tests and helpers that must change with their PR**:

- PR 1: `tests/unit/test_store_open.py` and any test asserting `user_version == 1` or that an older
  version is `STORE_CORRUPT`; `tests/contract/test_store_seam.py` (the seam set gains the new
  operations).
- PR 4: `tests/unit/test_errors.py` (reason-code set), `tests/unit/test_actors.py`,
  `tests/integration/test_cancel_teardown.py` and `test_observation_release.py` where a finished,
  unverified `running` order is torn down (now `INVALID_TRANSITION`), `tests/contract/test_lifecycle_doc.py`.
- PR 5: `tests/unit/test_acceptance_wrapper.py` (the new target).

`tests/contract/test_store_seam.py` forbids some words anywhere in `src`; new code must avoid them.

## Design notes

Detail lives in [contracts/](contracts/) and [research.md](research.md). The points a task writer must
not miss:

1. **Claim, then collect.** The claim is taken (atomically re-checking `running`, `run_finished` and
   no verification) before any runner call; every refusal after it releases it.
2. **One commit.** Verification, checks, `delivered` or `partial`, the event and the claim removal are
   one `commit(..., verification=...)`. The version check makes a cancelled order win cleanly.
3. **The throwaway checkout is always removed**, on success, timeout and exception, and a leftover from
   a crash is removed when the claim is taken over.
4. **Limits are injected, not patched.** `OrderCore(..., verify_limits=VerifyLimits(...))` is how a
   test makes 600 s into 2 s.

## PR Stack (gh stack, bottom to top)

PRs depend on the one below. Each layer is green and mergeable on its own (AGENTS.md).

| PR | Branch | Contents | Spec |
|---|---|---|---|
| 1 | `006-verification-results-1-store` | schema v2, forward migration, three tables and triggers, `commit(verification=)`, claim operations, reads, four questions. Nothing calls them yet | FR-010, 011, 013 (store side) |
| 2 | `006-verification-results-2-checks` | `Verifier` port types, `FakeVerifier`, the pure decision with every reason code, the invalid-predicate rules, the seeded sweep | FR-003, 004, 005a |
| 3 | `006-verification-results-3-local-git` | `local_git` adapter: git facts, throwaway checkout, bounded commands, process-group kill, S3 replay on real repos. Nothing calls it yet | FR-005, 006, 007 |
| 4 | `006-verification-results-4-verify` | `verify_order`, `get_verification`, claim protocol, `VERIFY_IN_PROGRESS`, teardown amendment, actors, lifecycle doc | FR-001, 002, 008, 009, 012, 014, 015, 016 |
| 5 | `006-verification-results-5-acceptance` | wrapper target, real-CLI test, task, `acceptance-runs.md`, timings, SC coverage. Merge waits for one real paid run by Angel | FR-017, 018 |

Between PR 3 and PR 4 nothing can verify, so main stays correct: `delivered` and `partial` still have
no caller.

SC to artifact: SC-001 `test_verification_checks.py` and `test_verify_order.py`; SC-002
`test_verification_checks.py`; SC-003 `test_verify_concurrency.py`; SC-004 `test_verify_concurrency.py`;
SC-005 `test_local_git_verifier.py` and `test_verify_text.py`; SC-006 `test_store_migration.py`; SC-007
`acceptance-runs.md`; SC-008 `timings.md` written by `task verification:time`; SC-009
`test_store_verification.py`.

## Risks

| Risk | Handling |
|---|---|
| A sealed command hangs or forks children that outlive it | own process group, killed whole on timeout; a child that calls `setsid` escapes (accepted, R5). The checkout is removed regardless |
| A verify command damages Angel's files | it runs in a throwaway checkout with `HOME` set, so it can reach `HOME`; accepted for local orders, same trust as the order itself (R5) |
| A crash leaves a claim and a throwaway checkout | the next verify takes over a dead claim and removes the leftover directory under the root (R3) |
| `pid` reuse makes a dead holder look alive | the claim stores pid and start time, and compares both (R3) |
| macOS has no `/proc` | start time comes from `ps -o lstart=`; where it cannot be read the holder counts as alive until its age passes the claim limit, then the holder is signalled before takeover (R3) |
| Migration fails half way | one `BEGIN EXCLUSIVE` transaction around DDL and `user_version`; fault points `migrate:before` and `migrate:after` are tested (R1) |
| A required PR makes every order `partial` | intended until a delivery feature exists; one table row changes later (spec Clarifications) |
| `partial` is permanent, so a flaky command costs an order | documented recovery: deliver by hand or order again; re-verify is out of scope |

## Complexity Tracking

| Violation | Why Needed | Simpler Alternative Rejected Because |
|---|---|---|
| Constitution II: paid acceptance dispatches without a prompt per order | The gateway does not exist | A fake-only proof cannot show real git and real command behaviour end to end |
| Constitution V: verification executes runner-written code | A test run is the predicate; skipping it is the work plugin's false-done defect | Reading results from the runner breaks principle III; a sandbox adapter does not exist yet |
| A third table `verify_claims` that is mutable | One verification in flight per order, takeover after a crash | A column on `orders` would break its "moves by version" trigger and mix concerns; a lock file reintroduces the filesystem state 002 removed |
