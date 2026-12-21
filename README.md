<p align="center">
  <img src="docs/assets/logo-dark.svg" alt="software-factory logo: an inner loop and an outer loop crossing at a value diamond" width="320">
</p>

# software-factory

A personal software factory. You place an **order** (intent plus brief) from Claude Code, the
factory freezes it, you approve exactly that frozen order, an interchangeable **runner** does the
work, and the factory itself decides whether the result counts as done.

> **Status: early.** The order core, SQLite store, `claude@local` runner and verification are built
> and merged (specs 001 to 006). There is no gateway or CLI yet, so today orders are only placed by
> tests and acceptance scripts. See [Roadmap](#roadmap).

## The four ideas

| Idea | One line |
|---|---|
| **Sealed order** | Anything that can change what runs is frozen and covered by a request hash. |
| **Prompted dispatch** | Only a human answer to a prompt for that exact order starts a run, once. |
| **Core decides done** | A runner's exit only means "finished". The core checks the sealed deliverable predicate. |
| **Ports and adapters** | The core never branches on runner kind. Every outside system sits behind a port. |

The factory never merges PRs. Scope is one person on one machine.

## What exists today

- **Order core** (`src/software_factory/core.py`): create, seal, dispatch, observe, cancel,
  verify, tear down. Lifecycle rules live in one table, documented in
  [docs/lifecycle.md](docs/lifecycle.md).
- **SQLite store** (WAL, `synchronous=FULL`) as the system of record for orders and events.
- **`claude@local` runner**: launches the Claude CLI on the host, with observation and cancel.
- **Verification**: a local-git verifier runs the sealed checks and commits the verdict.

Planned: gateway (MCP over HTTP), `sf` CLI, more check kinds, PR delivery, memory recall, sandbox
and cloud runners. The full picture is in [docs/architecture.md](docs/architecture.md).

## Getting started

Requires Python 3.12+ and [uv](https://docs.astral.sh/uv/). There are no runtime dependencies.

```bash
uv sync                 # install the dev group (pytest)
uv run pytest -q        # run the suite (any skipped test fails the CI run)
```

[Task](https://taskfile.dev) wraps the common commands (`task --list` shows all of them):

| Command | What it does |
|---|---|
| `task test` | Run the test suite; any skipped test fails the run. |
| `task acceptance:claude-local` | Opt-in, **paid** run of the runner against the real Claude CLI (`SF_ACCEPTANCE=1`). |
| `task acceptance:claude-local-observe` | Opt-in, paid run of observe, cancel and the time limit. |
| `task quickstart:check` | Walk the 004 quickstart checks. |
| `task speckit:install` | Install or upgrade `specify-cli` (spec-kit). |

CI runs `uv run pytest -q` on a self-hosted runner for every PR and push to `main`.

## Repository layout

| Path | What is there |
|---|---|
| `src/software_factory/` | The core, store, lifecycle, verification, and the `runners/` and `verifiers/` adapters |
| `tests/` | `unit`, `contract`, `integration` and `journeys` tests, plus fakes |
| `acceptance/`, `scripts/` | Opt-in paid acceptance tests against real tools, and helper scripts |
| `specs/` | One directory per feature (spec, plan, tasks), `001-order-core` to `006-verification-results` |
| `docs/` | [Architecture](docs/architecture.md), [lifecycle](docs/lifecycle.md), and [explorations](docs/explorations/README.md) |
| `.specify/` | Spec-kit config and the [constitution](.specify/memory/constitution.md) |

## How work gets done here

Features follow spec-driven development: constitution, specify, plan, tasks, implement, converge.
PRs are stacked with `gh stack` and each PR section in `tasks.md` is independently mergeable. The
rules for coding agents, including the stack and worktree layout, are in [AGENTS.md](AGENTS.md).

## Roadmap

Accepted 2026-12-15 after a council review:

1. **007** `sf` CLI, runner hardening (stripped runner HOME), transcript capture before release.
2. **008** `scope` check kind.
3. **009** PR delivery through a GitHost port.
4. **010** Advisory Stop hook.

Later ideas (fix budget, reviewer, sandbox runner, standing orders) get a spec only once their
report-metric trigger fires.

## Further reading

- [Architecture](docs/architecture.md): layers, flows, data, trust boundaries.
- [Initial exploration](docs/explorations/2026-12-01-initial-exploration/README.md): decisions and open questions.
- [Constitution](.specify/memory/constitution.md): the principles the design is held to.
