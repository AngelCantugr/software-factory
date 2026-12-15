# software-factory: initial exploration

Status: active
Date: 2026-12-01
Owner: Angel Cantu

This is the first exploration of a personal software factory: a service that accepts work orders
placed from Claude Code, runs them on interchangeable runners (CLI harnesses, SDK-built agents,
sandboxed harnesses, cloud tasks) and verifies what comes back. It is not a spec. Nothing here has
been built. It is the record of a 2026-12-01 working session: an analysis of a work plugin with the
same name, a product read and an architecture read of that analysis, and a series of decisions
Angel made afterwards that move the direction past those reads.

## How to read this

| File | What it covers |
|---|---|
| [01-origin-and-intent.md](01-origin-and-intent.md) | Why this exists, goals, non-goals, anti-goals, prior notes it builds on |
| [02-lessons-from-the-work-plugin.md](02-lessons-from-the-work-plugin.md) | What the work-only `software-factory` plugin taught: what to keep, what not to repeat |
| [03-capability-map.md](03-capability-map.md) | The ten stations a real factory needs, beyond the runner |
| [04-architecture.md](04-architecture.md) | Ports and adapters, the order core, the gateway as the factory's MCP front door |
| [05-runners.md](05-runners.md) | The runner model: kind and placement, local, sbx sandboxes, cloud tasks |
| [06-context-and-insights.md](06-context-and-insights.md) | Hindsight recall at seal, the runner insights loop and its inbox |
| [07-scope-and-phases.md](07-scope-and-phases.md) | First version, later phases, success measures |
| [08-open-questions-and-risks.md](08-open-questions-and-risks.md) | What is undecided, what could sink it, the spikes that retire each risk |

## Decisions so far

Each decision is Angel's unless marked "proposed" (a call made in the session that he did not
object to but did not explicitly confirm).

| # | Date | Decision | Why |
|---|---|---|---|
| D1 | 2026-12-01 | The factory lives in its own repository, `software-factory`. The Claude Code marketplace (`angel-personal-claude-marketplace`) gets only a thin plugin of the same name. | The core is a long-running service with its own dependencies, tests and release cadence; the marketplace is stdlib-only and is shrinking its plugin count. Mirrors `hindsight-setup` (server) plus `hindsight-memory` (Claude wiring). |
| D2 | 2026-12-01 | Orders are placed from Claude Code only. | The marketplace is a Claude Code marketplace; no multi-host order placement. |
| D3 | 2026-12-01 | Work can execute in Claude Code, Codex, pi or Kimi. | These are the four agents Angel already runs, and `sbx-setup` already builds a daily sandbox for each. |
| D4 | 2026-12-01 | Ampersand is out. It does not exist on this machine. | Work-only remote executor. |
| D5 | 2026-12-01 | Keep a gateway, and keep OAuth on it. | Angel's call. What OAuth protects in the new shape is still open (see 08, Q1). |
| D6 | 2026-12-01 | "A runner is a runner": a CLI harness, an agent written with an SDK, a CLI harness inside a sandbox, or a cloud environment task. The factory never branches on which kind. | Amends the vault decision of 2026-10-06 ("CLI harnesses are surfaces, never factory workers"); see 01. |
| D7 | 2026-12-01 | Use a ports-and-adapters architecture. | Runners differ only in their adapter; the order core must not change when a runner is added. |
| D8 | 2026-12-01 | First cloud runners: Claude cloud and Codex cloud. | The two cloud environments Angel already has. |
| D9 | 2026-12-01 | A real factory needs more than a runner: ten stations (see 03). | Angel's direction; the runner is one station on the line. |
| D10 | 2026-12-01 | The Context station uses the `hindsight-memory` plugin's Hindsight server, not the second-brain. | Angel's call. |
| D11 | 2026-12-01 | Memory is recalled by the gateway at seal time and inlined into the sealed brief; runners never query memory. | The Hindsight server listens on the host only; sandboxed and cloud runners cannot reach it, and the sealed order must be self-contained. |
| D12 | 2026-12-01 | Runners can send back "insights" that may become stored memories. | Angel's direction: a feedback loop from the work into memory. |
| D13 | 2026-12-01 | Angel promotes insights to memory from an inbox. Nothing is retained automatically. | Hindsight is append-only, so a wrong memory cannot be cleanly removed, and recalled memories flow into future orders. |
| D14 | 2026-12-01 | Insights, and everything else the factory produces, are tied to the order id. | Traceability: any memory, branch, PR or event leads back to its order. |
| D15 | 2026-12-01 | First version scope as in 07 ("Yes" to the proposal). | Angel's confirmation. |
| D16 | 2026-12-01 | Name: `software-factory`, for both the repo and the thin plugin. | Angel's choice, made knowing the work plugin has the same name (see 08, R9). |
| D17 | 2026-12-15 | Amends D5/P1 timing: a `sf` CLI is a second driving adapter over the core, invoked from Claude Code (D2 holds). FR-018 is amended to allow exactly this one entry point. The gateway, OAuth and the P1 service are deferred, not dropped. | No order can be placed today; a thin CLI unblocks real use without bending the ports-and-adapters core. See [council roadmap](../2026-12-15-council-roadmap/README.md). |
| D18 | 2026-12-15 | Approval goes through a Claude Code permission `ask` rule on `sf order approve`, never an allowlist entry; actor `angel@claude-code`. If the `ask` rule ever fails to prompt, fall back to requiring a TTY. | Claude Code docs: an explicit `ask` rule prompts in every mode and is denied in headless/`dontAsk` runs, so a runner cannot self-approve. |
| D19 | 2026-12-15 | GitHostPort (`gh`) is the only new port for delivery. Push and PR creation are deterministic core steps; the agent never holds push credentials. | Reference systems keep git operations out of agents; an agent with a token makes "no push" meaningless. |
| D20 | 2026-12-15 | Runs execute on the host under `dontAsk` plus an allowlist, with a credential-stripped runner HOME and settings from the order directory. sbx placement arrives on its trigger: the first order carrying text Angel did not write, or a tamper catch by the `scope`/settings-hash checks. | The verify checkout isolates the verdict, not the run; stripping credentials closes the path that matters without weeks of sandbox work. |
| D21 | 2026-12-15 | The vision tier (fix budget, reviewer, plan orders, sbx, standing orders, trace analysis, role defaults) gets no spec until its report-metric trigger fires. | Build what the weekly report shows is needed, not what the reference systems built at scale. |
| D22 | 2026-12-15 | Success: the kill criterion uses the order count (>=3/week; <1/week for 4 weeks = stop); the target is >=50% of eligible merged PRs going through the factory by month 6. | A count can be met with trivial orders; share shows whether the factory replaced how Angel works. |
| D23 | 2026-12-15 | Change orders require a repo with at least one real test command in the sealed verify; other repos take plan or report orders only. | Guards against verification theatre: a lint-only predicate makes `delivered` meaningless. |
| D24 | 2026-12-15 | For the first 4 weeks, one home repo that Angel touches weekly and that has real tests carries every eligible change through `sf`. Not software-factory itself. Repo to be named. | A factory editing its own core muddies every signal. |
| D25 | 2026-12-15 | An order may run without a fresh keystroke only through a budget Angel sealed earlier, consumed one unit at a time in the same transaction that mints the derived approval. This gets its own spec and architecture review before the fix loop. | The one mechanism that could empty consume-once of meaning. |
| P1 | 2026-12-01 | Proposed: the gateway runs as a long-running local service, not a process each Claude Code session starts. | Something must keep watching runners when no session is open, and only a service gives OAuth a counterparty. |
| P2 | 2026-12-01 | Proposed: the order registry lives in the factory's own store, not in the vault's `Factory/orders/`. | The second-brain is off the factory path (D10); the vault can mirror it later. Supersedes the vault decision "registry in the second-brain". |

## Where this diverges from the session's own analysis

The same session ran a product-owner read and an architecture read on the work plugin's analysis.
Both recommended something much smaller: a stdlib ledger inside a marketplace plugin, a
permission-prompted dispatch, two local executors, no gateway, no OAuth, no service. The product
read also warned that demand is thin: this marketplace already built the "fire and forget plus
inbox" pattern twice (recon, agent-results) and both are being deleted for lack of use.

Angel's later decisions (D1, D5, D6, D8, D9, D10, D12, P1) deliberately go further, because the
factory is also the vehicle for the "sbx Software Factory" arc in his notes (personal use, then a
blog, then a work proof of concept with the OMG gateway) rather than only a dispatch helper. The
analysis's warnings are kept as risks in 08 rather than dropped, and its concrete mechanisms (the
sealed order, the deliverable check, the trimmed lifecycle, the fused approve-and-dispatch gate)
carry into 04.

## Related repositories and notes

- `angel-personal-claude-marketplace`: will hold the thin `software-factory` plugin. The raw
  analysis reports from this session (`docs/software-factory-analysis-2026-12-01/00-08`) sit
  uncommitted in its worktree `ai-reviews-testing-toolkits-be1ba6`.
- `sbx-setup`: builds the `claude-daily`, `codex-daily`, `pi-daily` and `kimi-daily` Docker
  sandboxes that the sandbox placement targets.
- `hindsight-setup` and the marketplace's `hindsight-memory` plugin: the memory server and its bank
  rules.
- learning-depot vault: `Factory/README.md`, `Factory/decisions.md`,
  `Personal/Projects/Planning/sbx Software Factory.md`.
