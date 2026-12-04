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

**Constraints**: no shell; every external command bounded (git 20 s, CLI start 60 s, listing 15 s);
no runner text anywhere (FR-009); no core change.

**Scale/Scope**: single operator, a few hundred orders, one runner id.

## Constitution Check

*GATE: passes before Phase 0 research; re-checked after Phase 1 design: unchanged.*

| Principle | Status | How the plan meets it |
|---|---|---|
| I. Sealed order is what runs | Pass | Brief, repo, base SHA, branch, model, mode and cap all arrive in the hashed `launch_description`; the runner reads nothing else (R7). |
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
├── fakes/claude_stub.py       # PR 1: the stand-in `claude` (modes ok/fail/hang/canary/dup/badjson)
├── unit/test_claude_local_args.py          # PR 1
├── unit/test_claude_local_proc.py          # PR 1
├── integration/test_claude_local_launch.py # PR 2
├── integration/test_claude_local_lookup.py # PR 3
├── integration/test_claude_local_text.py   # PR 3 (canary sweep, six cases)
├── integration/test_claude_local_crash.py  # PR 3 (kill between launch and commit, injected clock)
└── acceptance/test_claude_local_real.py    # PR 4 (top level, outside testpaths)

Taskfile.yml                   # PR 4: acceptance:claude-local (confirmation, wrapper appends the line)
```

**Structure Decision**: a small `runners/` package beside the core (not inside it), one module per
concern, so adding `claude@sbx` later reuses `claude_local_args` and `_proc` without touching the core.

## S4 decision rules

| S4 row | If verified | Fallback (spec amended) |
|---|---|---|
| cap applies to `--bg` | mode `bg` | mode `print` only if S4 names a verifiable post-start lookup source; else `--bg` only and the spec is amended (R1) |
| `--session-id` honoured by `--bg` | handle = deterministic id | handle = printed id, lookup by `name` (R2) |
| login is OAuth in the config dir | key stays out of the allowlist | add `ANTHROPIC_API_KEY` to the constant (R5) |
| `claude rm` is not used for worktrees the runner made | cleanup is `git worktree remove` | unchanged |
| a `-p`/`bg` session inherits repo hooks and settings | pass `--setting-sources user` | leave as is, record the exposure |

If T001 returns anything outside both columns, the spec is amended before PR 2 begins.

## PR Stack (gh stack, bottom to top)

PRs depend on the one below. Each layer is green and mergeable on its own (AGENTS.md).

| PR | Branch | Contents | Spec |
|---|---|---|---|
| 1 | `004-claude-local-runner-1-spike-args` | T001 live spike -> `s4-findings.md`; `claude_stub.py`; `_proc.py`; `claude_local_args.py` with validation and env allowlist; unit tests | FR-001, 006, 007 (validation), 009, 010, 012 (stub) |
| 2 | `004-claude-local-runner-2-launch` | worktree + receipt + launch, idempotent relaunch, refusals leave no branch or checkout, env and cap in the stub's recorded argv, source repo untouched | FR-002 to 007, 011, 012 (US2, US5) |
| 3 | `004-claude-local-runner-3-lookup-text` | lookup, crash/recover with injected clock past the launch grace, `late_handle`, canary sweep over six failure cases | FR-008, 009, 012 (US3, US4) |
| 4 | `004-claude-local-runner-4-acceptance` | real-CLI acceptance test, `task acceptance:claude-local`, teardown, `acceptance-runs.md`, follow-up issues, `Closes #16` | FR-013 to 015 (US6) |

FR-006 (allowlist) and FR-007 (cap, mode) ship in PR 2 with the first real start, as the spec requires.

SC to artifact: SC-001 `test_claude_local_crash.py`; SC-002 `test_claude_local_text.py`; SC-003
`test_claude_local_launch.py`; SC-004 the suite timing in the PR 3 description; SC-005
`acceptance-runs.md`; SC-006 `s4-findings.md` (no `[unverified]` row left that a rule above relies on).

## Risks

| Risk | Handling |
|---|---|
| `--bg` does not honour the cap | R1 fallback to detached `-p`; decided in T001, before PR 2 |
| Listing slow to show a fresh session, so `lookup` says `None` and the order is marked `failed` for a running session | the receipt check (R3) plus a short bounded retry in `lookup` (3 tries, 1 s); tested with the stub's `delay` mode |
| Orphan worktrees and branches after a failed order | documented manual removal; automation out of scope |
| Acceptance leaves a running paid session | teardown stops and removes, then asserts 0 remain; a failure fails the run (FR-013) |

## Complexity Tracking

| Violation | Why Needed | Simpler Alternative Rejected Because |
|---|---|---|
| Constitution II: a paid real dispatch from an acceptance test without a gateway prompt | Issue #16 asks for proof against the real CLI; the gateway does not exist yet | A fake-only proof is what 003 already did. A CI run has no way to ask. The typed confirmation showing the cap is the closest available prompt (R9). |
