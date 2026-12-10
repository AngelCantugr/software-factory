# Implementation Plan: Claude Local Observation (`claude@local`)

**Branch**: `005-claude-local-observation` | **Date**: 2026-12-07 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `specs/005-claude-local-observation/spec.md`

## Summary

The `Runner` port gains `poll`, `cancel`, `collect` and `release`. `claude@local` implements them over
`claude agents --json`, `stop`, `rm` and `git worktree remove`. The core gains three operations
(`observe_order`, `get_outputs`, `teardown_order`), makes `cancel_order` actually stop the session, and
seals a time limit with every order. Run facts are events written with the store's version check, so
they happen once without a schema change. Sessions cannot commit under any allowed permission mode, so
the factory commits what a finished run left (research R4). The S7 spike is the first task; each
assumption about the CLI has a rule for the other answer.

## Technical Context

**Language/Version**: Python 3.12 (existing `requires-python >=3.12`)

**Primary Dependencies**: standard library only; the installed `claude` (2.1.337) and `git`
executables. No new Python dependency.

**Storage**: the existing SQLite store, unchanged schema. Runner root as in 004.

**Testing**: pytest via `uv run pytest -q` with the stand-in CLI and an injected clock; the real-CLI
test in `acceptance/`, outside `testpaths`.

**Target Platform**: macOS and Linux, local disk.

**Project Type**: library module inside the existing single project.

**Performance Goals**: default suite adds less than 30 s (SC-006).

**Constraints**: no shell; every command bounded; no CLI, git or OS text kept or returned; environment
`PATH`, `HOME`, `USER`; no spend cap.

**Scale/Scope**: single operator, a few hundred orders, one runner id.

## Constitution Check

*GATE: passes before Phase 0 research; re-checked after Phase 1 design.*

| Principle | Status | How the plan meets it |
|---|---|---|
| I. Sealed order is what runs | **Deviation, justified** | The time limit is sealed and hashed. Orders sealed before this feature get an unsealed default. `launch` is unchanged: no session gains a permission. |
| II. Human approves every dispatch | **Deviation, justified** | Core unchanged. The paid acceptance run dispatches behind one typed confirmation, as in 004. |
| III. Done decided by the core | **Deviation, justified** | No path reaches `delivered`. `finished` only records `run_finished`. A harness-reported failure does make the order `failed` (`RUN_FAILED`). |
| IV. Ports and adapters | Pass | Four methods on the existing port; the core never looks at a runner id or kind beyond choosing the adapter. |
| V. Runner output untrusted | Pass | Listing parsed for fixed keys; poll values checked by the core; outputs composed from the factory's own root; the factory's commit takes no configuration or program from the checkout; one text-free exception; env allowlist. |
| VI. Everything traces to an order id | Pass | Every command is selected by order id; every fact is an event on the order. |
| VII. Test-first, fakes over prose gates | Pass | Each behaviour is RED first against the stand-in or fake with call counts. No skip. |
| VIII. Prove before building | **Ordering deviation, justified** | The plan precedes S7, but S7 precedes every line of adapter code and each assumption carries a fallback rule. No daemon, no scheduler, one runner. |

## Project Structure

### Documentation (this feature)

```text
specs/005-claude-local-observation/
├── spec.md
├── plan.md                     # this file
├── research.md                 # R1-R9, each with its S7 rule
├── data-model.md
├── quickstart.md
├── contracts/core-operations.md
├── contracts/runner-observation.md
├── s7-findings.md              # PR 1 (the spike)
├── acceptance-runs.md          # PR 5
└── tasks.md                    # /spec-kit-dev:tasks
```

### Source Code (repository root)

```text
src/software_factory/
├── runner.py                   # PR 2: Poll, Outputs, four protocol methods
├── errors.py                   # PR 3: all five new reason codes
├── core.py                     # PR 1: time limit at seal; PR 3, 4: mix in RunControl
├── events.py                   # PR 3: the event builder, moved out of core.py (no import cycle)
├── run_control.py              # PR 3: observe, outputs, teardown helper; PR 4: teardown_order, cancel
├── lifecycle.py                # PR 3, 4: ALLOWED_ACTORS rows (table unchanged)
└── runners/
    ├── claude_local.py         # PR 2: listing returns entries; bounded locks; `stop` timeout
    ├── claude_local_args.py    # PR 2: shared constants move here
    └── claude_local_control.py # PR 2: poll, cancel, collect, release (mixin; never imports its host)

tests/
├── fakes/claude_stub.py        # PR 2: stop, states, per-command failure and hang
├── fakes/runner.py             # PR 2: the four methods; rename the gate method `release` to `open_launch_gate`
├── support/audit.py            # PR 3: four new event-only types
├── unit/test_time_limit.py                      # PR 1
├── integration/test_observation_poll.py         # PR 2
├── integration/test_observation_release.py      # PR 2: cancel, release
├── integration/test_observation_commit.py       # PR 2: collect, with real git (SC-007)
├── integration/test_claude_local_text.py        # PR 2: canary sweep extended
├── integration/test_observe.py                  # PR 3: includes commit-time re-check and once-only
├── integration/test_cancel_teardown.py          # PR 4
├── integration/test_run_concurrency.py          # PR 4: includes a conflict at the `released` write
└── contract/test_sc_coverage.py                 # PR 5

acceptance/test_claude_local_observe_real.py     # PR 5
acceptance/teardown.py                           # PR 5: tolerate a checkout already removed
scripts/acceptance_claude_local.py               # PR 5: `SF_ACCEPTANCE_TARGET` and runs file
Taskfile.yml                                     # PR 5: acceptance:claude-local-observe, observation:time
specs/005-claude-local-observation/timings.md    # PR 5: suite seconds without and with the 005 tests
```

**Structure Decision**: `core.py` (604 lines) and `claude_local.py` (474) each get one sibling module
for the new concern instead of growing further.

**Existing tests and helpers that must change with their PR**:

- PR 1: tests that compare a sealed request to its draft (`tests/unit/test_seal.py`,
  `tests/integration/test_seal_crash.py`, `tests/integration/test_dispatch_launch.py`).
- PR 2: the callers of `FakeRunner.release` (`test_dispatch_concurrency.py`, `test_resolve.py`,
  `journeys/test_late_handle.py`, `unit/test_fake_runner.py`).
- PR 3: the exact reason-code set (`unit/test_errors.py`), the actor table (`unit/test_actors.py`, which
  will not fail by itself), `support/audit.py` with a case in `unit/test_book_audit.py`.
- PR 4: `unit/test_order_book.py::test_cancel_sealed_and_running`, the expected events in
  `journeys/test_book.py`.
- PR 5: `unit/test_acceptance_wrapper.py` (pytest target), `unit/test_acceptance_teardown.py`.

`tests/contract/test_store_seam.py` forbids some words anywhere in `src`; new code must avoid them.

## Design notes

Detail lives in [contracts/](contracts/) and [research.md](research.md). The three points a task
writer must not miss:

1. **Record, then stop.** `failed` or `cancelled` is committed before any `cancel` call, so the
   factory's own stop is never read as a finished run.
2. **Re-check at commit.** Observe decides from a poll made without a lock; the write re-reads status
   and `run_finished` and gives way to whatever committed first.
3. **`release` is not `_remove_worktree`.** The launch cleanup deletes the branch; teardown must not.

## S7 spike (first task, paid, Angel's machine)

Answers FR-001 plus what research relies on: the six states (R1); `pid` and `status` after `stop`, and
child processes (R2); `rm` on a runner-made worktree and branch, and listing a deleted `--cwd` (R3);
the transcript path mangling (R5); what an unanswered permission prompt does (R9). Sessions use
`claude-haiku-5-5` in a throwaway branch of a trusted repository and are removed afterwards. Anything
outside a rule amends the spec, and re-runs the plan review, before PR 2.

## PR Stack (gh stack, bottom to top)

PRs depend on the one below. Each layer is green and mergeable on its own (AGENTS.md).

| PR | Branch | Contents | Spec |
|---|---|---|---|
| 1 | `005-claude-local-observation-1-spike-limit` | S7 spike and `s7-findings.md` (SKIP-TDD); time limit checked and defaulted at seal | FR-001, 008 |
| 2 | `005-claude-local-observation-2-runner` | port types and four methods; `claude@local` implementation including the factory commit; stand-in and fake extensions; canary sweep. Nothing calls the new methods yet | FR-002 to 007, 016 |
| 3 | `005-claude-local-observation-3-observe` | `observe_order` with the FR-009 table, owed-teardown retries, `run_finished`, `get_outputs`, the teardown helper | FR-009 to 011, 013, 015 |
| 4 | `005-claude-local-observation-4-cancel-teardown` | `cancel_order` stops and releases, `teardown_order`, concurrency tests | FR-012, 014, 015 |
| 5 | `005-claude-local-observation-5-acceptance` | wrapper target selection, real-CLI test, task, `acceptance-runs.md`, timings, SC coverage. Merge waits for one real paid run by Angel | FR-017, 018 |

Between PR 3 and PR 4 a timeout already stops sessions while `cancel_order` is still record-only, which
is today's behaviour, so main stays correct.

SC to artifact: SC-001 `test_observe.py`; SC-002 `test_run_concurrency.py`; SC-003
`test_claude_local_text.py` and `test_observe.py`; SC-004 `test_observation_release.py`; SC-005
`acceptance-runs.md`; SC-006 `timings.md` written by `task observation:time` (and `task runner:time`
still passing); SC-007 `test_observation_commit.py`.

## Risks

| Risk | Handling |
|---|---|
| Nothing observes, so a time limit never fires | spec assumption; the gateway observes on an interval later. A per-order watchdog is out of scope |
| A brief needs a shell command | the session waits until the time limit and the work is discarded; unchanged from 004 except that it now ends. Briefs say not to commit |
| The factory commits something it should not | `.gitignore` only; nothing is pushed or merged; delivery must secret-scan commits past the base first (spec Assumptions) |
| S7 contradicts the documented states | rules in research; the state table is data in one place |
| A running order cannot be torn down because the sealed request no longer verifies | `HASH_MISMATCH`; Angel cancels, then removes by hand (quickstart) |
| A timeout fires just as the session finishes | accepted at or after the limit; commits on the branch survive, uncommitted changes do not |
| A `stop` leaves child processes alive | `cancel` also runs `rm` and kills processes working in the checkout (FR-004, R2) |
| A process leaves the checkout before `cancel` | out of scope (FR-004); a finished run's teardown does not scan at all |
| Angel's own shell or editor is open inside a cancelled checkout | it is killed too; the checkout is removed right after |

## Complexity Tracking

| Violation | Why Needed | Simpler Alternative Rejected Because |
|---|---|---|
| Constitution I: pre-feature orders run under an unsealed 21600 s limit | They have no sealed value, and a sealed request is immutable | Leaving them unlimited breaks the enforced limit; only test orders exist today |
| Constitution II: paid acceptance dispatches without a prompt per order | The gateway does not exist | A fake-only proof cannot show the CLI behaviour the feature depends on |
| Constitution VIII: plan written before the S7 spike | The spike needs paid sessions on Angel's machine, and every behaviour it checks has a stated fallback | Waiting leaves nothing to review the spike's questions against |
| Constitution III: `failed` set from the harness's report | Without it a crashed run stays `running` until the limit and is then torn down, destroying its checkout | Treating it as `unknown` loses work; it claims no success and keeps branch and checkout |
