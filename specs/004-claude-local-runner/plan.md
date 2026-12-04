# Implementation Plan: Claude Local Runner (`claude@local`)

**Branch**: `004-claude-local-runner` | **Date**: 2026-12-04 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `specs/004-claude-local-runner/spec.md`

## Summary

Add the first real runner behind the unchanged `Runner` interface: `ClaudeLocalRunner`, registered as
`claude@local`. `launch` validates the sealed launch args, creates a git worktree on
`factory/<order-id>` at the sealed base SHA under a factory-owned 0700 root, writes a receipt, and
starts one Claude Code session with a deterministic session id, an environment allowlist and a spend
cap. `lookup` finds that session by id in the CLI's own listing and never starts anything. Runner text
never leaves the module: one argument-less exception class, bounded subprocesses with stderr discarded.
The default suite proves all of it against a stand-in `claude` executable; one opt-in, confirmation-gated
acceptance test proves the real CLI and closes issue #16. The live S4 spike is the first task, and its
decision rules (research R1, R2, R5) pick between two documented launch modes.

## Technical Context

**Language/Version**: Python 3.12 (existing `requires-python >=3.12`)

**Primary Dependencies**: standard library only (`subprocess`, `json`, `uuid`, `os`, `pathlib`); the
installed `claude` and `git` executables. No new Python dependency.

**Storage**: none new. Receipts and worktrees under `SF_RUNNER_ROOT` (default
`~/.software-factory/runners`); the order store (`factory.db`) is unchanged.

**Testing**: pytest via `uv run pytest -q` (unit, integration with the stand-in); the real-CLI test
lives in `acceptance/`, outside `testpaths`.

**Target Platform**: Linux and macOS, local disk, git >= 2.5 (worktrees).

**Project Type**: library module inside the existing single project.

**Performance Goals**: default suite adds < 30 s on the 4-core reference environment (spec SC-004).

**Constraints**: macOS and Linux are both targets; T001 runs on Angel's actual OS and records the OS per row (macOS keeps OAuth in the Keychain and may need `USER`/`LOGNAME` in the allowlist). No shell; every external command bounded (git 20 s, CLI start 60 s, listing 15 s);
no runner text anywhere (FR-009); no core change.

**Scale/Scope**: single operator, a few hundred orders, one runner id.

## Constitution Check

*GATE: passes before Phase 0 research; re-checked after Phase 1 design: unchanged.*

| Principle | Status | How the plan meets it |
|---|---|---|
| I. Sealed order is what runs | Pass, with a recorded duplicate | Brief, repo, base SHA, branch, model, mode and cap all arrive in the hashed `launch_description`; the runner reads nothing else (R7). `brief`, `repo` and `base_sha` also exist as top-level sealed fields, so two hashed copies can differ; the order builder fills both from one value and a seal-time equality check is a follow-up (R4b). Operator settings are excluded (R4a). |
| II. Human approves every dispatch | **Deviation, justified** | The core is unchanged and still requires its approval. The paid acceptance run extends 001 FR-018's recorded deviation; justification and mitigation (typed confirmation showing the cap) in research R9. See Complexity Tracking. |
| III. Done decided by the core | Not touched | A finished session is not "delivered"; evaluation is out of scope. |
| IV. Ports and adapters | Pass | A second adapter behind the existing port; no new port, no core branch on runner kind. |
| V. Runner output untrusted | Pass | stderr discarded, stdout parsed only for a UUID and a bounded JSON listing, one text-free exception (R6); env allowlist (R5); worktree under a 0700 root, no symlink following; any supervisor would use `-I -P` (none planned). |
| VI. Everything traces to an order id | Pass | Branch, worktree, receipt, session name and id are all derived from the order id. |
| VII. Test-first, fakes over prose gates | Pass | Each behaviour is RED first against the stand-in with call counts; the acceptance gate is a checked-in result file; no skip, no xfail (acceptance is deselected by `testpaths`). |
| VIII. Prove before building | Pass | T001 is the spike; one runner end to end; no sandbox, poll, cancel or collect. |

## Project Structure

### Documentation (this feature)

```text
specs/004-claude-local-runner/
├── spec.md
├── plan.md                    # this file
├── research.md                # R1-R9
├── data-model.md
├── quickstart.md
├── s4-findings.md             # PR 1 completes it (T001); partial today
├── acceptance-runs.md         # PR 4, one line per acceptance run
├── contracts/claude-local-runner.md
└── tasks.md                   # /spec-kit-dev:tasks
```

### Source Code (repository root)

```text
src/software_factory/runners/
├── __init__.py                # PR 1
├── claude_local_args.py       # PR 1: parse_launch_args, ENV_ALLOWLIST, build_env, constants
├── _proc.py                   # PR 1: run_bounded, RunnerError (no text)
└── claude_local.py            # PR 2 launch + worktree + receipt; PR 3 lookup

tests/
├── fakes/claude_stub.py       # PR 1: the stand-in `claude` (modes ok/fail/hang/canary/dup/badjson/delay); PR 4 adds stop/rm
├── unit/test_claude_local_args.py          # PR 1
├── unit/test_claude_local_proc.py          # PR 1
├── integration/test_claude_local_launch.py # PR 2
├── integration/test_claude_local_lookup.py # PR 3
├── unit/test_claude_stub.py                # PR 1
├── integration/test_claude_local_text.py   # PR 2 launch cases, PR 3 lookup cases (canary sweep, six cases)
├── integration/test_claude_local_crash.py  # PR 3 (kill between launch and commit, injected clock)
├── unit/test_acceptance_wrapper.py         # PR 4
├── unit/test_acceptance_teardown.py        # PR 4
├── contract/test_acceptance_excluded.py    # PR 4
└── contract/test_sc_coverage.py            # PR 4 (extended with 004)

acceptance/                    # top level, outside testpaths = ["tests"]
├── test_claude_local_real.py  # PR 4
└── teardown.py                # PR 4
scripts/acceptance_claude_local.py   # PR 4
Taskfile.yml                   # PR 3: runner:time (timings.md); PR 4: acceptance:claude-local
```

**Structure Decision**: a small `runners/` package beside the core (not inside it), one module per
concern, so adding `claude@sbx` later reuses `claude_local_args` and `_proc` without touching the core.

## Outcome tests (for `tasks`)

Each spec FR and Edge Case gets its own [RED] task citing it, including: unsafe `order_id`, symlinked checkout path, wrong branch, non-absolute or non-git `repo`, bad `base_sha`, unknown key or non-object `args`, each cap and mode refusal ending with 0 starts and an unchanged branch list, allowlist both ways, `model` beating an environment `ANTHROPIC_MODEL`, two orders concurrently, lookup for an unknown order, lookup after reboot, lookup never mutating (tree snapshot), listing error, hang and bad JSON as three inconclusive cases, and a test that default collection does not include `acceptance/`.

## S4 outcome (rounds 1-3, 2026-12-04)

Resolved: mode `--bg` only (print mode is not listed); handle is the CLI-assigned short `id`, lookup by
name and cwd; `launch` checks the listing first because the CLI does not deduplicate; the sealed repo
must already be trusted; isolation flags, `--`, `--max-budget-usd` and a full model id are accepted by
`--bg`; `stop` and `rm` work by short `id` (not the uuid) and `rm` leaves the worktree, so teardown is
stop, rm, `git worktree remove`, `git branch -D`; a session stays listed until removed; the allowlist is
exactly `PATH`, `HOME`, `USER` (`LOGNAME` breaks the login, twice). Still open: `--bg` cap
enforcement (the CLI help says `--max-budget-usd` works only with `--print`; row 29 never exercised it).
**This blocks the merge of PR 2**, not its code: PR 2 is built against the stand-in, and nothing in the
repository registers `claude@local` for real use, but no layer that can start a paid session merges
until T002 shows what `--bg` does with a tiny cap. If it is not enforced, the spec is amended first
(FR-007 and US5 say the cap is a soft limit checked after the fact, or `--bg` is dropped for a detached
`-p` run, R1) and `launch` refuses what the amended spec does not guarantee.

## S4 decision rules

| S4 row | If verified | Fallback (spec amended) |
|---|---|---|
| cap applies to `--bg` | mode `bg` | mode `print` only if S4 names a verifiable post-start lookup source; else `--bg` only and the spec is amended (R1) |
| `--session-id` honoured by `--bg` | handle = deterministic id | handle = printed id, lookup by `name` (R2) |
| login is OAuth in the config dir | key stays out of the allowlist | add `ANTHROPIC_API_KEY` to the constant (R5) |
| settings isolation flags exclude user/project/local settings and MCP | pass them, assert in argv (R4a) | refuse to launch, amend the spec |
| `--bg` runs a prompt unattended | proceed | amend the spec |
| same session id started twice | refused or reuses: relaunch with the same id is safe | `launch` never relaunches a receipt without a listed session: `RunnerError()` |
| a `-p` session is listed in `agents` | print mode allowed | print mode disallowed (R1) |
| `agents --all` keeps finished and stopped sessions | `lookup` None means never launched | amend the spec (reboot edge case) |
| where spend is reported | acceptance records it | acceptance fails closed, no pass recorded |
| each allowed permission mode runs without a terminal | keep it | drop it from the allowed set |
| `claude rm` removes a worktree the runner made | not used for worktrees | `git worktree remove` only |

If T001 returns anything outside both columns, the spec is amended before PR 2 begins.

## PR Stack (gh stack, bottom to top)

PRs depend on the one below. Each layer is green and mergeable on its own (AGENTS.md).

| PR | Branch | Contents | Spec |
|---|---|---|---|
| 1 | `004-claude-local-runner-1-spike-args` | T001 live spike (human-gated, paid, SKIP-TDD, blocks every PR 2+ task; PR 2 and 3 tasks are generated after it returns) -> `s4-findings.md`; stub `delay` mode; `claude_stub.py`; `_proc.py`; `claude_local_args.py` with validation and env allowlist; unit tests | FR-001, 006, 007 (validation), 009, 010, 012 (stub) |
| 2 | `004-claude-local-runner-2-launch` | worktree + receipt + launch, the `agents --json` listing parser with its `badjson` and `dup` stub modes (needed by idempotent relaunch; `lookup` here raises `RunnerError()` until PR 3), idempotent relaunch, refusals leave no branch or checkout, env, cap, mode and isolation flags in the stub's recorded argv, source repo untouched (reusing `tests/support/tree.py`), launch-side canary cases (missing executable, non-zero exit, hang, bad SHA), `RUNNER_ID` wiring test through `OrderCore` | FR-002 to 007, 011, 012 (US2, US5) |
| 3 | `004-claude-local-runner-3-lookup-text` | lookup, crash/recover (real kill, reusing `tests/support/procs_kill.py` and `tests/integration/_crash_helpers.py`, clock injected past the launch grace), `late_handle`, lookup-side canary cases, `task runner:time` and `timings.md` | FR-008, 009, 012 (US3, US4) |
| 4 | `004-claude-local-runner-4-acceptance` | `scripts/acceptance_claude_local.py` and its tests (R8a), real-CLI acceptance test, `task acceptance:claude-local`, teardown, `acceptance-runs.md` with header, follow-up issues (SKIP-TDD), `tests/contract/test_sc_coverage.py` extended with 004. Merge waits for one real paid run, which needs Angel; `Closes #16` | FR-013 to 015 (US6) |

FR-006 (allowlist) and FR-007 (cap, mode) ship in PR 2 with the first real start, as the spec requires.

SC to artifact: SC-001 `test_claude_local_crash.py`; SC-002 `test_claude_local_text.py`; SC-003
`test_claude_local_launch.py`; SC-004 `specs/004-claude-local-runner/timings.md` written by `task runner:time` (three timed suite runs, as 003's `journeys:time`); SC-005
`acceptance-runs.md`; SC-006 `s4-findings.md` (no `[unverified]` row left that a rule above relies on).

## Risks

| Risk | Handling |
|---|---|
| `--bg` does not honour the cap | R1 fallback to detached `-p`; decided in T001, before PR 2 |
| Listing slow to show a fresh session, so `lookup` says `None` and the order is marked `failed` for a running session | a short bounded retry in `lookup` (3 tries, 1 s, injectable sleep) and the core's launch grace; tested with the stub's `delay` mode. `lookup` filters the listing by `--cwd <root>/<order_id>/work` and reads at most 1 MiB |
| Orphan worktrees and branches after a failed order | manual removal in the quickstart: `git -C <repo> worktree remove <root>/<id>/work`, `git -C <repo> branch -D factory/<id>`, `rm -r <root>/<id>`; automation out of scope |
| Angel approves an order whose args are certain to be refused | known limitation; seal-time validation is a follow-up issue (FR-015) |
| The operator's settings widen a session | required isolation flags (R4a) |
| Acceptance leaves a running paid session | teardown stops and removes, then asserts 0 remain; a failure fails the run (FR-013) |

## Complexity Tracking

| Violation | Why Needed | Simpler Alternative Rejected Because |
|---|---|---|
| Constitution II: a paid real dispatch from an acceptance test without a gateway prompt | Issue #16 asks for proof against the real CLI; the gateway does not exist yet | A fake-only proof is what 003 already did. A CI run has no way to ask. The typed confirmation showing the cap slows a model that can allocate a pseudo-terminal but does not stop it; the cap and teardown are the real limits, and the task is a new command a model session can reach (R9). |
| Plan written on partial S4 findings (spec SC-006 amended) | The live spike needs Angel's machine and login | Spending his quota from a cloud container, whose CLI may differ, gives less trustworthy facts. |
