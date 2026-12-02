# Implementation Plan: Order Core (Seal and Dispatch)

**Branch**: `001-order-core` | **Date**: 2026-12-01 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `/specs/001-order-core/spec.md`

## Summary

Build the factory's order core as a dependency-free Python library: draft and seal an order with a
canonical-JSON request hash, dispatch each approval exactly once under a per-order file lock,
resolve uncertain launches by lookup only, and keep one cross-repo order book with an append-only
event log. Runners are reached only through a small `Runner` interface that tests fake with call
counts. The library ships no entry point of any kind (FR-018), so only tests can dispatch until the
gateway feature wraps it.

## Technical Context

**Language/Version**: Python 3.12 or newer (3.13 present in the dev environment)

**Primary Dependencies**: none at runtime (standard library: `hashlib`, `json`, `fcntl`, `os`,
`re`); `pytest` for development

**Storage**: files under the store root given to `OrderCore`, one directory per order
(`request.json`, `order.json`, `events.jsonl`, `order.lock`), all access through directory
descriptors with `O_NOFOLLOW`; see [research.md](research.md) R3 and R4

**Testing**: `pytest`, run with `uv run pytest -q` (no CI yet; run before each layer is
submitted, also as `task test`); a fake runner with a durable call log; threads for concurrency;
`spawn` child processes with `os._exit` injection for crash points (research R10)

**Target Platform**: macOS and Linux (POSIX `flock`, `O_NOFOLLOW`); Windows is not a target

**Project Type**: single library (no CLI, no service in this feature)

**Performance Goals**: none beyond correctness; 100 concurrent dispatches on one order finish
within a test timeout of 30 seconds

**Constraints**: no network, no runtime dependencies, no entry point (FR-018), every store write
all-or-nothing, owner-only file permissions

**Scale/Scope**: one operator, hundreds of orders, one machine

## Constitution Check

*GATE: passed before Phase 0 research; re-checked after Phase 1 design.*

| Principle | Status | How the plan satisfies it |
|---|---|---|
| I. The sealed order is what runs | Pass | Hash covers every sealed field including model (R2); dispatch recomputes it (FR-006); one test per sealed field (SC-003) |
| II. A human approves every dispatch | **Deviation, justified below** | `dispatch` records source `operator_signal`; `operator_prompt` is reserved for the gateway; no entry point exists (FR-018) |
| III. Done is decided by the core | Pass (deferred part) | Runner exit is never read; `delivered`/`partial` evaluation is a later feature, and its transitions are refused here |
| IV. Ports and adapters, no speculative ports | Pass | One port, `Runner`, at an external boundary with a test double now and real adapters next; registry and verification stay core functions |
| V. Runner output is untrusted | Pass | Only error classes cross the runner port; reason codes only; secret scan before seal; store files 0600, `O_NOFOLLOW` |
| VI. Everything traces to an order id | **Deviation, justified below** | Every event carries the order id; "registry written only by the gateway" is not yet enforceable because there is no gateway |
| VII. Test-first, fakes over prose gates | Pass | RED/GREEN task pairs; fake runner with call counts; lifecycle doc check is a test (R9) |
| VIII. Prove before building, stay small | Pass | No runtime dependencies, no build backend, no OAuth, no service; the gateway's spikes (S1 prompt rule, S2 OAuth round trip) are not started here |

### Recorded deviation from principles II and VI (required by FR-018)

- **What**: for this feature, the core accepts an approval signal from whoever calls `dispatch`,
  and any caller can write the registry, because no gateway or permission prompt exists yet.
- **Why it is acceptable now**: the library has no command, script, MCP tool or listener, so the
  only callers are tests. A contract test fails the build if an entry point is added
  (`tests/contract/test_no_entry_points.py`). The recorded source is `operator_signal`, so the
  event log never claims a prompt happened. A caller can still import the module from Bash; this
  is the same gap the exploration states in 04 ("does not stop a model that holds Bash") and risk
  R5, and it is closed only by the gateway and OAuth work (08 Q1, spike S1).
- **Simpler alternative rejected**: waiting for the gateway before building the core. Rejected
  because the gateway wraps the core; building the core first with fakes is how the gateway's
  guarantees become testable.
- **Exit condition**: the gateway feature's spec MUST make `operator_prompt` the only approval
  source it records and MUST keep the core unreachable from the model-facing tools except through
  the prompted `dispatch` tool.

## Project Structure

### Documentation (this feature)

```text
specs/001-order-core/
├── plan.md
├── research.md
├── data-model.md
├── quickstart.md
├── contracts/
│   └── core-api.md
└── tasks.md             # produced by /spec-kit-dev:tasks
```

### Source Code (repository root)

```text
pyproject.toml                      # no [project.scripts]; dev group: pytest
src/software_factory/
├── __init__.py
├── errors.py                       # FactoryError and the reason-code enumeration
├── lifecycle.py                    # the one transition table (data) and its Markdown rendering
├── hashing.py                      # canonical JSON and the request hash
├── secrets_scan.py                 # fixed pattern table and the scanner
├── store.py                        # per-order directory, lock, atomic replace, O_NOFOLLOW, events
├── runner.py                       # Runner protocol (interface only)
├── entry_points.py                 # find_entry_points() detector for FR-018
└── core.py                         # OrderCore: create, update_draft, seal, dispatch, resolve, cancel, get, list
tests/
├── conftest.py                     # shared fixtures (tmp store, fixed clock, fixed ids)
├── fakes/__init__.py
├── fakes/runner.py                 # fake runner: durable JSONL call log, raise/block/exit switches
├── unit/                           # lifecycle, store, hashing, secret scan, seal, dispatch checks, order book
├── integration/                    # tamper, concurrency, resolve races, crash points, runner text
└── contract/                       # lifecycle doc, no entry points, approval surface
docs/lifecycle.md                   # lifecycle table between generated-block markers
pyproject.toml, uv.lock, .gitignore # scaffolding (research R1); Taskfile.yml gains a test task
```

**Structure Decision**: a single `src/` layout library. Each module owns one concern named in the
spec: hashing (FR-003), scanning (FR-016), store (FR-014), lifecycle (FR-011), core operations.
The `Runner` interface is the only port.

## PR Stack

Five independently mergeable layers, bottom to top, driven from one worktree with `gh stack`
(see AGENTS.md: check `git status --porcelain` is empty before switching layers, navigate by
branch name, no worktree per layer). Each layer's tests pass without the layers above it. Each
FR or SC has one primary layer, listed under "Owns", which holds its core RED tasks; a later layer
may add RED tasks that extend the same FR (for example actor checks on new operations under
FR-020) or regression guards that cite it.

| PR | Layer | Delivers | Owns |
|---|---|---|---|
| 1 | Foundation | scaffolding (R1); `errors.py` reason codes; `lifecycle.py` transition table, `transition()`, actor set and operation-to-actor table; `docs/lifecycle.md` and its check; `entry_points.py` tested on synthetic trees, then on the repo | FR-011, FR-018, FR-020 (actor table and `INVALID_ACTOR` rule), SC-006 |
| 2 | Store and events | `store.py`: id validation, id generation and temp-dir creation, directory-descriptor I/O, lock, atomic replace, permissions, symlink refusal, enumeration, append-only events with `version` and `seq`, torn-line rule, reconcile | FR-012, FR-014 |
| 3 | Create and seal | `hashing.py` (pinned encoding), `secrets_scan.py` (leaf walk, paths), `runner.py` interface, `OrderCore` construction, `create_order`, `update_draft`, `seal_order`, seal crash safety; tests use a trivial stub `Runner` from `tests/conftest.py` | FR-001 to FR-004, FR-016, SC-003 |
| 4 | Dispatch and resolve | fake runner; `dispatch` with refusal order, in-flight marker, late handle; `resolve`; runner exception mapping; dispatch crash points; concurrency; approval-surface contract test over `OrderCore` methods; `ORDER_CANCELLED` refusal tested by seeding `order.json` through `store.py` | FR-005 to FR-010, FR-015, FR-019, FR-021, SC-001, SC-002, SC-005 |
| 5 | Order book and cancel | `get_order`, `get_events`, `list_orders` with filters, `cancel_order`; an end-to-end test that cancels through `cancel_order` and then dispatches; SC-004 sweep over every refusal | FR-013, FR-017, SC-004 |

## Complexity Tracking

| Violation | Why Needed | Simpler Alternative Rejected Because |
|-----------|------------|-------------------------------------|
| Principles II and VI deviation (see the recorded deviation above) | The core must exist before the gateway that enforces them | Waiting for the gateway leaves nothing to test its guarantees against |
