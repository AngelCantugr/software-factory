# 07. Scope and phases

The factory is several projects, not one. Each phase below gets its own design before it is built.
Angel confirmed the first version on 2026-12-01 (D15); the later phases are a proposed order.

## First version: the spine

In:

- Registry (10): the gateway's store, one order book across repos.
- Governance (4): sealed order, approval fused with a prompted `dispatch`, consume-once, audit
  events.
- Execution (5): `claude@local`, then `claude@sbx:claude-daily` to prove the Placement port.
- Observation (6): the gateway polls running orders and evaluates them; a SessionStart line in the
  thin plugin.
- Verification (7), minimal: the sealed deliverable predicate and the `partial` state.
- Context (2): Hindsight recall at seal.
- Learning (9), partial: the insights channel, staging and the inbox with manual promotion.
- Intake (1), minimal: a one-call order from Claude Code with a brief template per work type.
- The gateway as a long-running local MCP service with OAuth, and the thin marketplace plugin.

Out of the first version:

- Routing (3): Angel names the runner per order.
- Delivery (8) automation: the factory hands off to existing landing tools; it never merges.
- Evals and metrics beyond what the event log already records.
- Policy tiers and any automatic approval or promotion.
- Surfaces other than Claude Code.

## Later phases (proposed order)

1. Cloud runners: `claude@cloud` and `codex@cloud`, proving a runner without a placement.
2. Verification and delivery: the quality loop (tests, review, a judge) on top of the deliverable
   check; PR hand-off and source issue closing. "A factory you cannot trust to say done is not a
   factory."
3. The remaining harnesses (Codex, pi, Kimi) at local and sandbox placements; SDK-built agents.
4. Intake, context and routing in depth: templates and environments per project type, runner choice
   by rule.
5. Learning: eval records per delivered order (speed, quality, cost), then calibrated policy tiers
   for approval and insight promotion.
6. More surfaces: GitHub issues, TickTick, the vault, each as a driving adapter syncing status back.

## Success measures for the first version

Proposed, measured on one machine from the gateway's event log over four weeks. The adoption and
kill measures come from the product read, which applied the same test that is retiring recon and
agent-results.

- Adoption: at least 3 orders a week on average.
- Kill criterion: fewer than 1 order a week for 4 weeks means stop and reconsider, written into the
  repo README so it is not forgotten.
- Truthful status: 0 orders reported `delivered` whose deliverable predicate fails when audited at
  landing.
- Safety: 0 dispatch events without a matching prompt approval; 0 double dispatches of one approval.
- Delivery: at least 70% of change orders reach a merged PR without a manual rescue (a commit by
  Angel on the order branch before landing).
- Insights: the share of candidates promoted, rejected and left unreviewed after a week.
- Overhead: median time from intent to running under 2 minutes for a pre-scoped order.

These are proposals; the first version's design should confirm or change them.
