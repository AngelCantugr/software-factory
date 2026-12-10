# Implementation Plan: Verification and Result Storage

**Branch**: `006-verification-results` | **Date**: 2026-12-10 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `specs/006-verification-results/spec.md`

## Summary

The core gains `verify_order` and `get_verification`. Verify claims the order, takes the outputs from
`collect` (005), evaluates the sealed predicate through a new `Verifier` port, and commits the
verification, its check rows, the status change and one event in a single store transaction. The
store moves to schema version 2 (three tables, triggers, a forward migration, four new questions).
The only adapter, `local_git`, reads git and runs the sealed commands in a throwaway shared clone
detached at `head_sha`, with no shell, a three-variable environment and hard time bounds. Process
liveness and stopping a recorded command group sit behind the same port, so the core does no process
I/O. The decision logic is a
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
| IV. Ports and adapters | Pass | A `Verifier` port at the git and process boundary, including holder liveness and stopping a recorded command group; the core orchestrates and decides and spawns, reads and signals nothing. Two implementations are concretely next-to-exist (the fake in tests, `local_git`), and a sandbox adapter is the stated next one. |
| V. Runner output untrusted | **Deviation, justified** | Only an exit code, duration, counts and fixed reason codes are kept; output goes to `/dev/null`. Verification does run code the runner wrote: it does so in a throwaway shared clone (no state in the user's repository), with a three-variable environment, own process group, killed after every command, and hard bounds; sandboxed verification waits for the placements feature (research R5). |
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
├── sqlite_store.py             # PR 1: v1 and v2 statement lists, migration, claim, commit(verification=), reads, questions
├── errors.py                   # PR 1: VERIFY_IN_PROGRESS (the store raises it)
├── process_identity.py         # PR 3: pid and start-time reads moved out of core.py (needed by the adapter's holder_alive) (Linux /proc, macOS ps)
├── lifecycle.py                # PR 4: ALLOWED_ACTORS rows verify_order, get_verification
├── run_control.py              # PR 4: teardown_order accepts delivered/partial, refuses running without a verification
└── core.py                     # PR 4: mix in Verification; optional keywords verifier=None, verify_limits=None

tests/
├── fakes/verifier.py           # PR 2: FakeVerifier with call counts and a durable log
├── unit/test_verification_checks.py            # PR 2: table, invalid_predicate, row counts, seeded sweep
├── unit/test_store_verification.py             # PR 1: tables, triggers, immutability, claim, fencing, questions
├── integration/test_store_migration.py         # PR 1: v1 -> v2 from the frozen v1 list, fault points, 1,000 orders, a v3 file refused
├── support/audit.py                            # PR 1: two new CHECKS (SC-009) for every journey
├── integration/test_local_git_verifier.py      # PR 3: real repos, S3 replay, timeouts, symlinks, no branch change
├── integration/test_verify_order.py            # PR 4: Story 1 and 3 scenarios on FakeVerifier
├── integration/test_verify_real_git.py         # PR 4: stand-in runner + local_git + temp repo: Story 1 scenarios 1-4, S3
├── integration/test_verify_concurrency.py      # PR 4: claim, takeover (subprocess holders), SC-003, SC-004
├── integration/test_verify_text.py             # PR 4: output marker never stored (SC-005)
└── contract/test_sc_coverage.py                # PR 5: 006 success criteria

acceptance/test_verify_real.py                  # PR 5
acceptance/test_claude_local_observe_real.py    # PR 4: finished orders are verified before teardown
scripts/acceptance_claude_local.py              # PR 5: a verify target
Taskfile.yml                                    # PR 5: acceptance:verify, verification:time (its own BASELINE/RUN args)
.gitignore                                      # PR 5: specs/006-verification-results/timings.md, as 003 to 005
specs/006-verification-results/acceptance-runs.md   # PR 5: created with a header
specs/006-verification-results/timings.md       # PR 5: git-ignored result of `task verification:time`, not required by the SC coverage test
```

**Structure Decision**: one module for the pure decision, one for the core mixin, one adapter, kept
out of `core.py` (620 lines) and `sqlite_store.py` (934), which only gain store methods.

**Existing tests and helpers that must change with their PR**:

- PR 1: `tests/unit/test_store_open.py` lines 60, 252 (`test_schema_matches_data_model`, which
  hard-codes the table, index and trigger sets) and 284 (header version); `tests/integration/test_store_open_race.py:21`;
  `tests/unit/test_store_open.py::test_newer_schema_refused_without_side_files` (it builds version 2,
  which is now supported; build version 3 and keep the no-side-files assertion); `tests/unit/test_errors.py`
  (the reason-code set gains `VERIFY_IN_PROGRESS`); `tests/unit/test_book_audit.py` and
  `tests/unit/test_journey_harness.py` for the two new audit checks. Version 1 files are built from a
  frozen v1 statement list kept beside the v2 additions in `sqlite_store.py` (R1).
- PR 4: `tests/contract/test_store_seam.py` (SEAM gains `claim_verification`, `release_claim`,
  `read_verification`, `read_claim`, `record_command_group`; every existing commit assertion expects four positional arguments, so
  `verification=` is passed by keyword); `tests/unit/test_actors.py` (picks up the new rows);
  `tests/unit/test_fake_verifier.py` and `tests/unit/test_process_identity.py` are new test files; `tests/integration/test_cancel_teardown.py` (`test_teardown_of_a_finished_run` is rewritten around a
  verified `delivered` or `partial` order, release only; `test_teardown_refusals` gains a finished,
  unverified `running` case expecting `INVALID_TRANSITION`, 0 runner calls, 0 events);
  `tests/integration/test_refusal_sweep.py` (verify_order refusals); `acceptance/test_claude_local_observe_real.py:137`
  (verify the finished order before teardown; it is outside `testpaths`, so the default suite will
  not catch it). `docs/lifecycle.md` and `test_lifecycle_doc.py` need no change: the transition table
  is unchanged.
- PR 5: `tests/contract/test_sc_coverage.py` (`SC_COVERAGE_006` and its test, keyed SC-001 to SC-009),
  `tests/unit/test_acceptance_wrapper.py` (new target and the "Unknown SF_ACCEPTANCE_TARGET" message).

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
   test makes 600 s into 2 s. The core passes the adapter the seconds left, computed from its
   injected clock; the adapter counts them down in short slices on an injected wall clock.
5. **The claim has an identity.** A per-call token, the holder pid and start time, and the running
   command's process group. Release and commit fencing match the token; takeover signals only the
   recorded command group, never the holder's own.
6. **No verifier injected** means `verify_order` fails with `OUTPUTS_UNAVAILABLE` before taking a
   claim (a RED test). The core never imports an adapter.
7. **A checkout that cannot be made is not a verdict.** It refuses `OUTPUTS_UNAVAILABLE`, stores
   nothing, and a later call retries; a failure while removing it is swallowed after the results exist.
8. **Operations note.** Merging PR 1 migrates a live store to version 2 before PR 4 uses it, so
   `data-model.md` is frozen before PR 1 merges (a change after that needs a version 3), and a running
   gateway built before PR 1 must be restarted: it would keep the old teardown behaviour.

## Confirmed by Angel

On 2026-12-10 Angel confirmed both spec proposals: a `pr: required` predicate ends `partial` until a
delivery feature exists, and verify commands run with only `PATH`, `HOME` and `USER` and no shell.

## PR Stack (gh stack, bottom to top)

PRs depend on the one below. Each layer is green and mergeable on its own (AGENTS.md).

| PR | Branch | Contents | Spec |
|---|---|---|---|
| 1 | `006-verification-results-1-store` | `VERIFY_IN_PROGRESS`, schema v2 split into frozen v1 plus additions, forward migration, three tables and triggers, `commit(verification=)` with claim fencing, claim operations, reads, four questions, two audit checks. Nothing calls them yet | FR-010, 011, 013 (store side), 015 (trigger) |
| 2 | `006-verification-results-2-checks` | `Verifier` port types, `FakeVerifier`, the pure decision `evaluate(predicate, branch, repo, base_sha, verifier, budget)` with every reason code, the precedence table, the invalid-predicate rules, a seeded sweep over fake repository facts | FR-003, 004, 005a |
| 3 | `006-verification-results-3-local-git` | `local_git` adapter: git facts with hooks off and a timeout on every call, the throwaway shared clone, bounded commands, process-group kill after every command, liveness and stop-recorded-group, leftover sweep, S3 replay, a small seeded sweep on real repos, and the `process_identity.py` move out of `core.py`. Nothing else calls it yet | FR-005, 006, 007 |
| 4 | `006-verification-results-4-verify` | slice A: `verify_order`, `get_verification`, claim protocol and takeover, actors, the real-git end-to-end test. Slice B: teardown amendment, the 005 acceptance-test fix | FR-001, 002, 008, 009, 012, 014, 015, 016 |
| 5 | `006-verification-results-5-acceptance` | wrapper target, real-CLI test, task, `acceptance-runs.md`, timings, SC coverage. Merge waits for one real paid run by Angel | FR-017, 018 |

Between PR 3 and PR 4 nothing can verify, so main stays correct: `delivered` and `partial` still have
no caller.

SC to artifact: SC-001 `test_verification_checks.py`, `test_verify_order.py` and `test_verify_real_git.py`; SC-002
`test_verification_checks.py`; SC-003 `test_verify_concurrency.py`; SC-004 `test_verify_concurrency.py`;
SC-005 `test_local_git_verifier.py` and `test_verify_text.py`; SC-006 `test_store_migration.py`; SC-007
`acceptance-runs.md`; SC-008 `timings.md` written by `task verification:time`; SC-009
`test_store_verification.py` and the audit checks in `tests/support/audit.py`.

## Risks

| Risk | Handling |
|---|---|
| A sealed command hangs or forks children that outlive it | own process group, killed whole after every command, not only on timeout; a child that calls `setsid` escapes (accepted, R5). The checkout is removed regardless |
| A verify command damages Angel's files | it runs in a throwaway checkout with `HOME` set, so it can reach `HOME`; accepted for local orders, same trust as the order itself (R5) |
| A crash leaves a claim and a throwaway checkout | the next verify takes over a dead claim and removes the leftover directory under the root (R3) |
| `pid` reuse or two calls in one process make a dead holder look alive | the claim stores a per-call token, pid and start time; in-process holders are judged from a live-token set, never by signal (R3) |
| macOS has no `/proc` | start time comes from `ps -o lstart=` with `LC_ALL=C TZ=UTC`, run before the transaction opens; a pid whose start time cannot be read is never signalled (R3) |
| A verify holder is alive but stuck past 4000 s | its recorded command group is stopped, then the claim is taken over; the stuck holder's later commit fails the token fence and is dropped (R3) |
| A transient fault (disk full, git lock) would make a permanent `partial` | checkout creation failure refuses `OUTPUTS_UNAVAILABLE` and stores nothing (R5) |
| Migration fails half way | one `BEGIN EXCLUSIVE` transaction around DDL and `user_version`; fault points `migrate:before` and `migrate:after` are tested (R1) |
| A required PR makes every order `partial` | intended until a delivery feature exists; one table row changes later (spec Clarifications) |
| `partial` is permanent, so a flaky command costs an order | documented recovery: deliver by hand or order again; re-verify is out of scope |

## Complexity Tracking

| Violation | Why Needed | Simpler Alternative Rejected Because |
|---|---|---|
| Constitution II: paid acceptance dispatches without a prompt per order | The gateway does not exist | A fake-only proof cannot show real git and real command behaviour end to end |
| Constitution V: verification executes runner-written code | A test run is the predicate; skipping it is the work plugin's false-done defect | Reading results from the runner breaks principle III; a sandbox adapter does not exist yet |
| Real `HOME` for commands | Test runners need caches and tool configuration; a throwaway `HOME` would break `uv`, `pytest` caches and git identity | Runner-written code can read and write `HOME`; accepted for local orders, the same trust as the order. A sandbox adapter is the fix |
| A third table `verify_claims` that is mutable | One verification in flight per order, takeover after a crash | A column on `orders` would break its "moves by version" trigger and mix concerns; a lock file reintroduces the filesystem state 002 removed |
