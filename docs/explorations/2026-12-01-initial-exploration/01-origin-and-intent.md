# 01. Origin and intent

## Where this comes from

Three threads meet here.

1. The personal factory model (vault `Factory/README.md`, 2026-10-06). A personal-scale,
   Uber-inspired software factory: a platform (context graph, skills registry, MCP gateway, evals)
   reached through surfaces. "Surfaces place orders; the factory executes and verifies them." Core
   rules from that note that still hold:
   - One canonical registry. Nothing in flight may exist only in a chat window, a TODO list or an
     app.
   - Surfaces originate; the registry owns. Status syncs back to where the order came from.
   - A TODO list is not an order book. An item becomes an order when it is well specified enough to
     delegate.
   - Executors evolve; the architecture does not change, only the routing table.
2. The "sbx Software Factory" project (vault `Personal/Projects/Planning/sbx Software Factory.md`,
   2026-11-18). Use Docker sandboxes seriously in daily work, blog about it, build a mini factory on
   top ("well-documented orders in, working software out, with templates or environments per
   project type"), then run a work proof of concept combining sbx with the OMG gateway. The pitch:
   speed, quality, cost and AI governance in one place.
3. A work plugin, also called `software-factory` (0.10.11), that Angel built against a remote
   coding-agent platform (Ampersand) that is not available personally. It was analysed on
   2026-12-01 as a foundation; what it taught is in [02](02-lessons-from-the-work-plugin.md).

## Intent

A factory that takes a well-specified unit of work from a Claude Code session, runs it somewhere
that does not need Angel's attention (this Mac, a sandbox, a cloud environment), and can say
truthfully, later and from any session, whether it delivered. Along the way it should:

- make what ran equal to what was approved (governance),
- give every runner the right context without giving it access to Angel's machine,
- turn delivered work into learning: memories worth keeping, and eval signal on speed, quality and
  cost.

It is also a learning vehicle and a story. The artifact is meant to be used daily, written about,
and to inform a work proof of concept; those goals justify some structure (the gateway, OAuth, the
ports) that a minimal personal tool would not need.

## Goals

- G1. One order book for all in-flight factory work, readable from any session.
- G2. Any runner can work an order: CLI harnesses (Claude Code, Codex, pi, Kimi), SDK-built agents,
  harnesses inside sbx sandboxes, cloud environment tasks. Adding one is an adapter, not a core
  change.
- G3. What runs is exactly what Angel approved, and an approval is used once.
- G4. "Done" means the agreed deliverables exist, checked by the factory, never a runner's own
  report.
- G5. Runners get their context sealed into the order, including relevant memories.
- G6. Runners can feed insights back; Angel decides which become memories.
- G7. Every artifact traces back to its order id.

## Non-goals (for now)

- Placing orders from anything other than Claude Code (TickTick, GitHub, the vault come later, as
  separate driving adapters).
- Multi-host parity: no Codex, pi or Kimi plugin that places orders.
- Automatic model or lane routing by cost (the work plugin's lane matrix). Runner choice starts
  manual.
- Recurring or scheduled orders.
- Merging PRs. The factory can hand off to landing tools; it never merges.

## Anti-goals (would make it a failure even if it works)

- The factory says "done" when the work is not done (the work plugin's false-done defect, 02).
- A runner, a repo or a model can put something into long-term memory without Angel seeing it.
- The model in a session can approve its own order.
- It becomes a third unused inbox. This marketplace has built the "dispatch plus inbox" pattern
  twice (recon, agent-results) and both are being deleted for lack of use. If the factory is not
  used weekly, it should be deleted too (see 07).
- Environment defense outgrows the product. In the work plugin about 4.7k of 10.9k code lines
  defended a specific environment rather than doing the job (02).

## Decisions this amends in the vault

- `Factory/decisions.md`, 2026-10-06, "Single track: LangGraph workers, CLI harnesses as surfaces"
  ("they never become factory workers"). Amended 2026-12-01: CLI harnesses can be runners, as can
  any agent written with an SDK, harnesses in sandboxes and cloud tasks. From the factory's point of
  view a runner is a runner (D6). LangGraph workers stay valid as one runner kind.
- `Factory/decisions.md`, 2026-10-06, "Registry in the second-brain". Proposed to be superseded
  (P2): the registry lives in the factory's store; the vault can hold a read-only mirror.
- `Factory/README.md` names the second-brain as the context graph. For the factory, the Context
  station uses Hindsight instead (D10).

The vault notes themselves have not been edited; amending them is Angel's call.
