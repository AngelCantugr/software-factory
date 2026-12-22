# Implementation Plan: Order CLI, Runner Hardening and Transcript Capture

**Branch**: `007-order-cli` | **Date**: 2026-12-15 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `specs/007-order-cli/spec.md`

## Summary

The factory gets its first operator entry point, a console script `sf`, a second driving adapter beside
the core (D17). `sf` places, seals, dispatches, observes, tears down and cancels orders, and prints a
weekly report. `dispatch` records one of two approval sources, `operator_prompt` (Claude Code's own
`ask` permission prompt on the `sf order dispatch` command, backed by a user-scope rule) or
`operator_terminal` (typed order id on a real terminal), and refuses inside a runner session. The runner
adapter launches every session with a factory-owned `HOME`, a per-order settings file that denies `sf`
and `git push`, and a SHA-256 of that file checked at verification (new `settings` check kind). Teardown
saves each session transcript into write-once store artefacts before the session is removed, or refuses
with `TRANSCRIPT_NOT_SAVED`. The store moves to schema version 3 (artefacts table, rebuilt
`verification_checks` for the new kind, no data loss). A constitution amendment (v2.0.0) is the first
layer. Everything the CLI does goes through core operations; the core gains a closed, explicit approval
source, two reads (`sealed_hash`, `list_artefacts`), a launch-refusal channel (`RunnerRefused` with a
closed code set, so `RUNNER_HOME_*` reach the order record) and a transcript-capture step in the one
teardown choke point that cancel, auto-teardown and teardown share.

## Technical Context

**Language/Version**: Python 3.12 (existing `requires-python >=3.12`)

**Primary Dependencies**: standard library only (`argparse`, `sqlite3`, `hashlib`, `json`, `subprocess`,
`pathlib`, `tomllib`). Build backend `uv_build` (build-time only) so `[project.scripts]` installs `sf`
(R4). No new runtime dependency.

**Storage**: the existing SQLite store, schema version 3; transcript files under
`<data dir>/artefacts/<order id>/transcripts/` (0700 dirs, 0600 files) with their rows in `artefacts`;
`<data dir>/config.json`; per-order `settings.json` in the order's own directory (its expected hash is the constant's).

**Testing**: pytest via `uv run pytest -q`; fake runner and fake verifier with call counts; real temporary
git repos and a stub `claude` for adapter tests (existing `tests/fakes/claude_stub.py`); `sf` driven
in-process through `cli.main(argv, env, stdin, stdout, clock)` so the environment, TTY state and clock are
injected. Paid real-CLI acceptance lives in `acceptance/`, outside `testpaths`.

**Target Platform**: macOS (operator) and Linux (CI, cloud session).

**Project Type**: library plus one console script, in the existing single project.

**Performance Goals**: `sf order status` under 1 s on a 1,000-order store; v2→v3 migration of 1,000
orders under 5 s; suite grows by under 60 s.

**Constraints**: CLI prints fixed fields only (constitution V); core does no I/O beyond its store
(IV); no new port (the `Runner` port gains one required method and one exception); `sf` imports no server
or MCP code (FR-001); the amendment merges first (FR-020); the runner-home spike (R3) passes before tasks.

**Scale/Scope**: single operator, a few hundred orders, one runner adapter, one verifier adapter.

## Constitution Check

*GATE: passes before research; re-checked after design. Principles II and VI are amended by PR 1; the
rows below judge the work against the amended text (v2.0.0), and PR 1 itself against v1.*

| Principle | Status | How the plan meets it |
|---|---|---|
| I. Sealed order is what runs | Pass | The settings file is a factory constant; its expected hash is computed from the constant at collect, never stored where the agent can write. Edit-and-restore between launch and collect is a named residual (contracts/runner-hardening.md). |
| II. Human approves every dispatch | **Amended (PR 1)**, deviation below | v2.0.0 states that a dispatch gated by a Claude Code `ask` rule, or by a typed order id on an interactive terminal, is a prompted dispatch. Approval stays fused with dispatch and consumed once; the source is explicit and from a closed set the core validates. |
| III. Done decided by the core | Pass | The `settings` check is one more check row; a changed file makes the order `partial` through the existing decision. Transcripts never influence status. |
| IV. Ports and adapters | Pass | No new port. `sf` is a driving adapter over core operations. `save_transcripts` is a required method on the existing `Runner` port (no capability branch); the adapter owns paths; the core validates a structured `Saved`. Homes are adapter constructor arguments, not core knowledge. |
| V. Runner output untrusted | Pass, extended | Transcripts copied by the adapter with `O_NOFOLLOW`, no-replace links, stored as files plus hashes, never read into any command output, event or exception (canary test). The denied-call parser is bounded (64 MiB per file, 1 MiB per line) and keeps one integer per order. |
| VI. Everything traces to an order id | **Amended (PR 1)**, deviation below | v2.0.0: "written only through the factory's driving adapters (`sf`, later the gateway)". The `sf` deny rule and runner markers keep runner sessions out. Artefacts and events are keyed by order id. |
| VII. Test-first, fakes over prose gates | Pass | Every task RED first; call counts prove "0 launches", "saved before released", "0 status changes"; 0 skipped. The R3 gate is a checked-in result in research.md, not a claim. |
| VIII. Prove before building | Pass | Spikes R1, R2, R4 done in the cloud. R3 (macOS auth, `--settings` under empty setting sources, marker propagation, which `HOME` lists sessions, `rm` and transcripts) runs on Angel's Mac **before tasks**; its result is pasted into research.md, and on FAIL the plan is revised before anything is built. |

### Remaining deviation from II and VI (replaces spec 001's)

A process with broad shell access in Angel's own Claude Code session, or a runner session that defeats
every marker, can still record a dispatch nobody approved:

- importing `software_factory` and calling the core directly (any source, `operator_signal` included);
- a runner session that unsets `SF_RUNNER_CONTEXT`, resets `HOME` and runs from a directory outside the
  runner root through a wrapped command, keeping the inherited `CLAUDECODE` (records `operator_prompt`);
  the ancestry check closes the common case, not a re-parented process;
- an `allow` rule in managed settings, or a compound command form that Claude Code does not match
  against the `ask` rule (R5, unverified; the acceptance run records one attempt).

**Exit condition**: the gateway feature records `operator_prompt` only from its own prompted tool and
keeps the core unreachable otherwise (no importable core in a session's environment).

## Project Structure

### Documentation (this feature)

```text
specs/007-order-cli/
├── spec.md
├── plan.md                     # this file
├── research.md                 # R1-R11; R3 result pasted by Angel before tasks
├── data-model.md
├── quickstart.md
├── measures.md                 # PR 6: the read-only queries for the 4-week SC-001 and SC-002 numbers
├── contracts/cli.md
├── contracts/runner-hardening.md
├── contracts/transcripts.md
├── acceptance-runs.md          # PR 6
└── tasks.md                    # /spec-kit-dev:tasks, after R3 passes
```

### Source Code (repository root)

```text
.specify/memory/constitution.md                 # PR 1: v2.0.0 (II, VI, Additional Constraints incl. "other order surfaces"), sync-impact comment
docs/architecture.md                            # PR 1: lines on "Claude Code only" and "no entry point" updated
scripts/spike_runner_home.sh                    # PR 1: R3 spike, run by Angel before tasks
tests/contract/test_constitution_version.py     # PR 1: constitution carries 2.0.0 and the FR-020 wording

src/software_factory/
├── core.py                     # PR 2: explicit closed approval source (no default), sealed_hash, list_artefacts; PR 3: RunnerRefused -> failed
├── lifecycle.py                # PR 2: ALLOWED_ACTORS rows for sealed_hash, list_artefacts
├── sqlite_store.py             # PR 2: frozen v2 kinds, v3 statements, 1->2->3 chain, backup, artefacts, rebuild; PR 4: commit_artefacts
├── errors.py                   # PR 2/3/4: core reason codes per PR
├── config.py                   # PR 3: <data dir>/config.json, data dir from the password database
├── runner_home.py              # PR 3: FR-010 check with lstat, setup, auth probe, .gitconfig
├── runner.py                   # PR 3: Outputs.settings_unchanged, RunnerRefused; PR 4: Saved, save_transcripts on the Protocol
├── runners/claude_local.py     # PR 3: constructor homes, launch env, --settings, settings constant
├── runners/claude_local_control.py   # PR 3: runner HOME for claude subprocesses, cancel = stop only, leftovers commit identity; PR 4: save_transcripts
├── verification_checks.py      # PR 3: evaluate(..., outputs), settings row last
├── verification.py             # PR 3: pass outputs to evaluate
├── verifiers/local_git.py      # PR 3: runner_home constructor argument, command env split
├── run_control.py              # PR 4: capture inside _stop_and_release, TRANSCRIPT_NOT_SAVED recorded once
├── cli.py                      # PR 5: parse, print, exit codes; main(argv, env, stdin, stdout, clock)
├── cli_codes.py                # PR 5: CLI-only refusal codes
├── cli_dispatch.py             # PR 5: the FR-004 gate
├── cli_report.py               # PR 5: ISO weeks, kill rule, bounded denied-call parser
├── user_settings.py            # PR 5: ask-rule install and conflict scan (R5)
└── entry_points.py             # PR 5: allow exactly the sf script

pyproject.toml, uv.lock         # PR 5: uv_build, [project.scripts] sf, package = true
scripts/acceptance_claude_local.py              # PR 3: runner home from config.json; PR 6: sf target
tests/support/audit.py          # PR 4: _EVENT_ONLY gains usage_missing, transcript_saved
tests/fakes/runner.py           # PR 3: settings_unchanged, RunnerRefused; PR 4: save_transcripts with call counts
tests/fakes/verifier.py         # PR 3: unchanged port; outputs reach evaluate
tests/contract/test_status_writes.py            # PR 2 (FR-002)
tests/contract/test_dispatch_source.py          # PR 2 (FR-004 core side)
tests/integration/test_store_migration_v3.py    # PR 2
tests/unit/test_config.py, test_runner_home.py  # PR 3
tests/integration/test_launch_refused.py        # PR 3: RUNNER_HOME_* end failed with that reason
tests/integration/test_transcript_capture.py    # PR 4: three paths, order, crash points, canary
tests/unit/test_cli_parse.py, test_cli_dispatch.py, test_cli_report.py, test_user_settings.py   # PR 5
tests/integration/test_cli_journey.py           # PR 5
tests/contract/test_no_dispatch_allow.py        # PR 5 (FR-004)
acceptance/test_sf_real.py                      # PR 6
specs/007-order-cli/acceptance-runs.md, measures.md   # PR 6
```

**Structure Decision**: the CLI is four small modules so none passes 400 lines; `config.py`,
`runner_home.py` and `user_settings.py` own one file system concern each. `core.py` (623 lines) and
`sqlite_store.py` (1,226) gain only the listed pieces.

**Existing tests that must change with their PR**:

- PR 2: `tests/unit/test_store_open.py` (version, table, index and trigger sets; newer-schema case at 4);
  `tests/integration/test_store_migration.py` (v1 now lands at 3, `NEW_TABLES`);
  `tests/contract/test_store_seam.py` (SEAM gains `sealed_hash`/`list_artefacts` reads);
  `tests/unit/test_actors.py`; `tests/contract/test_approval_surface.py` (closed source set); every 001 to
  006 caller that builds `{"request_hash": h}` adds `"source": "operator_signal"`: the tests, plus
  `tests/support/journey.py`, `procs_kill.py`, `procs_survivor.py`, `procs_swarm.py`,
  `tests/support/defects.py`, `acceptance/test_claude_local_real.py` and
  `acceptance/test_claude_local_observe_real.py`.
- PR 3: the 21 `ClaudeLocalRunner(` constructions in `tests/integration/test_claude_local_crash.py`,
  `test_claude_local_launch.py`, `test_claude_local_launch_races.py`, `test_claude_local_lookup.py`,
  `test_claude_local_text.py`, `test_observation_poll.py`, `test_observation_release.py` and
  `acceptance/test_claude_local_real.py`, `acceptance/test_claude_local_observe_real.py`; the pinned
  environments at `test_claude_local_launch.py` (~120-133), `test_claude_local_text.py` (~724-769),
  `test_local_git_verifier.py` (~433, ~684); the five `LocalGitVerifier(` constructions
  (`test_local_git_verifier.py`, `test_verify_concurrency.py`, `test_verify_order.py`,
  `test_verify_real_git.py`, `acceptance/test_claude_local_observe_real.py`);
  `tests/unit/test_verification_checks.py`; `tests/unit/test_errors.py`; cancel tests that expected `rm`;
  `tests/unit/test_acceptance_wrapper.py` (the wrapper now reads `runner_home` from `config.json`).
- PR 4: the inline fake runners in `tests/integration/test_observe.py`, `test_run_concurrency.py` and
  `tests/unit/test_order_book.py` gain `save_transcripts`; `tests/integration/test_cancel_teardown.py`,
  `test_observation_release.py`,
  `tests/unit/test_book_audit.py` and the journeys (new event-only types), `tests/unit/test_errors.py`,
  `tests/contract/test_store_seam.py` (`commit_artefacts`).
- PR 5: `tests/contract/test_no_entry_points.py` (exactly `sf`), `tests/unit/test_entry_points.py` (RED
  case for the allowed script).
- PR 6: `tests/unit/test_acceptance_wrapper.py` (the `sf` target), `tests/contract/test_sc_coverage.py`.

`tests/contract/test_store_seam.py` forbids `reconcile`, `last_commit`, `recovered`, `write_request` and
`order.lock` anywhere in `src` and `tests`, fixtures and docstrings included.

## Design notes

Detail lives in [contracts/](contracts/), [data-model.md](data-model.md) and [research.md](research.md).
The points a task writer must not miss:

1. **Gate before core.** `sf order dispatch` reads `sealed_hash` first (it never refuses on status), runs
   every check in `contracts/cli.md`, shows the hash prefix in the terminal prompt, then calls `dispatch`,
   which keeps its own status refusals and audit event (a RED case: a second dispatch is
   `ALREADY_DISPATCHED`); a refusal consumes nothing. The core validates the explicit source
   against the closed set, so a CLI bug cannot record a new one.
2. **Homes come from the password database.** The user home, the data dir and the settings files are
   found from `pwd`, never `HOME`; a `HOME` that differs from it is itself a runner marker.
3. **Launch refusals are typed.** `RunnerRefused(code)` before any process; the core commits `failed`
   with the code; every other launch exception stays `LAUNCH_OUTCOME_UNKNOWN`.
4. **Capture sits in `_stop_and_release`.** `cancel` stops only; save, then one store write, then
   `release` removes. Failure is recorded once as `teardown_incomplete`/`TRANSCRIPT_NOT_SAVED`.
5. **Artefacts are no-overwrite on both sides**: link-without-replace files, `ON CONFLICT DO NOTHING`
   rows with `seq` allocated in the same transaction; a hash mismatch is a refusal.
6. **Migration**: frozen v2 kinds, rebuild order from R8, integrity checks before commit, backup first.
   `data-model.md` freezes before PR 2 merges.
7. **`sf` never prompts on the Claude Code path.** Missing or conflicting rules refuse.
8. **Operations notes.** Before merging PR 2, stop every `sf` and gateway process; the first open by new
   code migrates the store (after its backup). Before merging PR 3, drain in-flight orders: they live
   under the operator `HOME` and would no longer be listed.

## PR Stack (gh stack, bottom to top)

PRs depend on the one below. Each layer is green and mergeable on its own (AGENTS.md). Before any
in-place layer switch, `git status --porcelain` must print nothing; the stack is driven from one
worktree.

| PR | Branch | Contents | Spec |
|---|---|---|---|
| 1 | `007-order-cli-1-amendment` | Constitution v2.0.0, constitution-version contract test, `docs/architecture.md`, `scripts/spike_runner_home.sh`, spec/plan docs (with Angel's R3 result). **Merges first** | FR-020 |
| 2 | `007-order-cli-2-store` | Schema v3 (artefacts, rebuild, chain, backup), explicit closed approval source, `sealed_hash`, `list_artefacts`, contract tests for status writes and dispatch source | FR-019, FR-002 (test), FR-004 (core side) |
| 3 | `007-order-cli-3-runner-home` | `config.py`, `runner_home.py`, `RunnerRefused`, constructor homes, launch env and `--settings`, runner `HOME` for claude subprocesses, cancel = stop only, `settings` check, local_git command env, acceptance wrapper reads config | FR-008 to FR-012, FR-008a |
| 4 | `007-order-cli-4-transcripts` | `Saved`, required `save_transcripts`, capture in `_stop_and_release`, `commit_artefacts`, audit types, crash points, canary | FR-013 to FR-016 |
| 5 | `007-order-cli-5-cli` | `cli*.py`, `user_settings.py`, packaging, entry-point tests, `order status` flow, `runner setup`, `report week`, no-dispatch-allow contract test | FR-001 to FR-007, FR-005a to c, FR-017, FR-018 |
| 6 | `007-order-cli-6-acceptance` | wrapper target, real-CLI test, `acceptance-runs.md`, `measures.md`, SC coverage. Merge waits for one real paid run by Angel | SC-001 to SC-006 |

Because R3 runs before tasks, no layer waits on a spike; if R3 had failed, nothing would be built yet.
A Mac result that passes but changes a promise (the marker does not propagate, so SC-001 becomes the
typed-confirmation path; or the auth step is `setup-token` rather than login) gets a short product
re-review of the plan before tasks, not only an outright FAIL.
Between PR 2 and PR 5 no shipped path records a new source: the core requires one and only tests pass it.

**FR to test**: FR-001 `test_no_entry_points.py`, `test_entry_points.py`; FR-002 `test_status_writes.py`,
`test_cli_parse.py`; FR-003 `test_cli_parse.py` (one RED case per refusal code); FR-004
`test_cli_dispatch.py` (table over markers, TTY, rules), `test_dispatch_source.py`,
`test_no_dispatch_allow.py`, `test_user_settings.py`; FR-005 to FR-005c `test_cli_journey.py`; FR-006 and
FR-007 `test_cli_parse.py`; FR-008 to FR-010 `test_runner_home.py` (setup outcomes, mode repair, probe matchers),
`test_launch_refused.py` (all three `RunnerRefused` codes incl. the credentials-file checks, and the
`next=sf runner setup` field), `test_cli_dispatch.py` (probe refusals `RUNNER_AUTH_MISSING` and
`RUNNER_PROBE_FAILED` before the approval is consumed); FR-008a
`test_local_git_verifier.py`; FR-011 `test_claude_local_launch.py`; FR-012 `test_verification_checks.py`;
FR-013 to FR-016 `test_transcript_capture.py`; FR-017, FR-018 `test_cli_report.py`; FR-019
`test_store_migration_v3.py`, `test_store_migration.py`; FR-020 `test_constitution_version.py`.

**SC to artifact**: SC-001 `test_cli_journey.py` (3 commands, 1 prompt) and the 4-week median from
`measures.md` appended to `acceptance-runs.md`; SC-002 `test_cli_dispatch.py` and the 4-week source count
from `measures.md`; SC-003 `acceptance-runs.md` (probe) and `test_runner_home.py`; SC-004
`test_transcript_capture.py` and `test_cli_journey.py` (status on a terminal order saves or records
`usage_missing`); SC-005 `test_cli_report.py`; SC-006 `acceptance-runs.md`: the 7-day clock starts at
PR 6's merge, and the acceptance order itself does not count.

## Risks

| Risk | Handling |
|---|---|
| Claude cannot authenticate from a factory-owned `HOME` on macOS | R3 passed on the Mac: the runner home holds its own credentials file from one interactive sign-in; keychain login and setup-tokens do not work there and are not used |
| A "Keychain Not Found" dialog during sign-in offers "Reset To Defaults" | `runner setup` prints a warning to click Cancel; the factory never starts a login itself |
| The runner's Claude login expires | launch checks the credentials file; the dispatch pre-check makes a real one-word call (60 s) and refuses `RUNNER_AUTH_MISSING` with the sign-in step |
| A network hiccup is mistaken for a lapsed login | the probe separates `RUNNER_PROBE_FAILED` (retry) from `RUNNER_AUTH_MISSING` (sign in) by fixed matchers |
| The probe adds latency to every dispatch (SC-001) | one Haiku-sized call, bounded at 60 s; typical seconds |
| `--settings` deny rules are ignored with `--setting-sources ""` | proved honoured in the cloud dry run (R3 4c); re-checked on the Mac |
| `CLAUDECODE=1` is inherited by runner sessions | three runner markers (variable, `HOME` mismatch, ancestry under the runner root); residual in the deviation row |
| A wrapper `allow` rule (`Bash(uv run:*)`) lets the model dispatch unprompted | R5 conflict list covers wrappers and interpreters, in user and repository scope |
| `claude rm` deletes transcripts | cloud dry run says it does not; `cancel` still stops only and `rm` runs only after capture (R10) |
| A new worktree is not trusted under the runner home | the adapter writes the per-worktree trust flag into the factory-owned `.claude.json` (R11; proved in the cloud dry run) |
| Sessions launched under the runner `HOME` are invisible to listing under the operator `HOME` | all claude subprocesses use the runner home (R11); in-flight orders drained before PR 3 |
| Agent commits fail with no git identity in the runner home | `.gitconfig` with name and email only, written by setup |
| A transcript copy is partial after a crash | temp, fsync, link; rows after files; retry idempotent |
| Migration rebuild loses rows or a bad PR 2 has no rollback | integrity checks before commit, 1,000-order test, backup before upgrade |
| Concurrent launches, releases and live sessions all rewrite the runner home's `.claude.json` | one runner-home-wide lock around every factory write (launch trust flag, release removal); re-read after the rename and refuse to start `--bg` if the flag is missing; Claude's own concurrent writes can still race one factory write, which then shows as an untrusted start (a bare `RunnerError`, retried by a later order), named as a residual |
| `~/.claude/settings.json` is a symlink or changed by Claude Code during setup | a link whose target already holds the rule is left as it is; otherwise refused with fixed codes, never replaced | (amended: A-004)
| CI must reach PyPI for `uv_build` once `package = true` | PR 5 risk; CI already runs `uv run`, the PR checks it is green |

## Complexity Tracking

| Violation | Why Needed | Simpler Alternative Rejected Because |
|---|---|---|
| Constitution II and VI wording change (MAJOR) | A CLI cannot be a model-callable `dispatch` tool, and the registry now has a second writer | Keeping the old text means no CLI, or an approval nobody can audit |
| Remaining II/VI deviation (above) | No gateway yet | A gateway daemon for one operator is the vision tier, not 007 |
| `config.json` outside the store | `runner_home` must be known before the store opens; it is operator configuration | A store table would make launch depend on a migrated store |
| Rebuilding `verification_checks` | SQLite cannot alter a CHECK constraint | Dropping the constraint weakens 006's guarantee |
| A spike run by Angel before tasks, and a paid acceptance run before PR 6 | macOS auth and real Claude behaviour cannot be proved in the cloud | Building first and proving later is what principle VIII forbids |
