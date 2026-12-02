# software-factory Constitution

software-factory is a personal software factory. Orders are placed from Claude Code, worked by
interchangeable runners (CLI harnesses, SDK-built agents, harnesses in sbx sandboxes, cloud tasks),
and verified by the factory before they count as done. It serves one person (Angel) and is also a
learning vehicle for a blog and a later work proof of concept. Source of direction:
`docs/explorations/2026-12-01-initial-exploration/` (decisions D1-D16, P1-P2).

## Core Principles

### I. The Sealed Order Is What Runs
Everything that can change what runs MUST be inside the sealed order and covered by its request
hash: intent and brief, repo, base SHA, target branch, runner id, the exact launch description
(including the model), the deliverable predicate, recalled memories, and snapshotted conventions.
Dispatch MUST re-check the hash at launch. An approval MUST be consumed exactly once.
*Rationale:* the work plugin's model choice lived outside the approval hash.

### II. A Human Approves Every Dispatch
The factory MUST NOT record or perform a dispatch unless Angel answered a prompt for that exact
order. Approval is fused with dispatch (a prompted `dispatch` tool), never a record a model can
write. Nothing is promoted to memory, merged, or auto-approved without Angel. The factory never
merges PRs.

### III. Done Is Decided By The Core
A runner's exit means only "finished". `delivered` MUST be decided by the core evaluating the
sealed deliverable predicate (branch, commits past base, verify commands, task ids, PR, report).
A finished run that misses the predicate is `partial` and names what is missing. Status is never
taken from a runner's own report.

### IV. Ports And Adapters, No Speculative Ports
The order core is deterministic and has no I/O beyond its store. Every external system (runner,
placement, memory, git host) sits behind a port that can be faked in tests. A port MUST exist only
at an external boundary or where two adapters exist or one is concretely next. Adding a runner is
an adapter, never a core change, and the core never branches on runner kind.

### V. Runner Output Is Untrusted
Runner text MUST NOT reach the model raw: status and results are fixed fields built from ids and
structured data. Insights are staged in an inbox, never retained directly. Briefs are secret-scanned
before leaving the machine. Runners get an environment allowlist, and local supervisors launch with
`-I`/`-P` in a working directory the factory owns. Store files use restrictive permissions and do
not follow symlinks.

### VI. Everything Traces To An Order Id
Every branch, PR, event, insight and memory MUST be traceable to its order id. The registry is one
order book across repos, written only by the gateway, with an append-only event log. Nothing in
flight may exist only in a chat window or a TODO list.

### VII. Test-First, Fakes Over Prose Gates (NON-NEGOTIABLE)
Behaviour is built RED then GREEN; a failing test comes first. Gates MUST be tests or checked-in
result files, never prose claims. The suite MUST stay green with no tolerated red or skipped
baseline. Fake runners with call counts verify "launched exactly once" style guarantees. One lifecycle
table drives both code and docs so they cannot drift.

### VIII. Prove Before Building, Stay Small
Retire a risk with a spike before building around it (for example one live OAuth round trip before
OAuth-dependent code). Get one runner working end to end before adding a second. Code that defends
a specific environment rather than doing the job needs justification. Specs describe behaviour, not
lists of disclaimers; plans do not embed full code.

## Additional Constraints

- Orders are placed from Claude Code only; the gateway is the sole driving adapter in v1 (D2).
- Python by default, with its own `pyproject`; MCP SDK and OAuth library choices are open (D1).
- Runner, placement and agent are separate words and never overloaded.
- Memory is recalled by the gateway at seal and inlined; runners never query memory (D11). Hindsight
  is append-only, so retention is manual and deliberate (D13).
- Out of scope for v1: other order surfaces, automatic routing by cost, scheduled orders, automatic
  merge, policy tiers.
- Anti-goals: saying "done" when it is not, unseen long-term memory, a model approving its own
  order, a third unused inbox.

## Quality Standards And Workflow

- Success measures (4 weeks, from the event log): at least 3 orders a week; 0 `delivered` orders
  failing their predicate at audit; 0 dispatches without a matching prompt approval and 0 double
  dispatches; at least 70% of change orders reach a merged PR without manual rescue.
- Kill criterion: fewer than 1 order a week for 4 weeks means stop and reconsider.
- Follow the SDD lifecycle in `AGENTS.md`: constitution, specify, plan, tasks, implement, converge,
  delivered as independently mergeable stacked PRs.
- Exploration decisions change only by a dated log entry with a reason; unverified claims stay
  marked `[unverified]`.

## Governance

This constitution supersedes other practices. Amendments are made through a PR that states the
change and its reason, and bump the version: MAJOR for removed or redefined principles, MINOR for
added or materially expanded ones, PATCH for clarifications. Specs and plans MUST be checked
against these principles, and any deviation justified in writing in the plan. Runtime guidance
lives in `AGENTS.md`.

**Version**: 1.0.0 | **Ratified**: 2026-12-01 | **Last Amended**: 2026-12-01
