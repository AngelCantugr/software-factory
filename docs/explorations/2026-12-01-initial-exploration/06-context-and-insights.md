# 06. Context and insights

The Context station (2) and half of the Learning station (9) both use Hindsight, through the
`hindsight-memory` plugin's server (D10). This file covers how memory goes into an order and how
what a runner learned can come back out.

## What Hindsight is here

From the marketplace's `hindsight-memory` plugin: a local Hindsight server (run from the
`hindsight-setup` repo) at `127.0.0.1:${HINDSIGHT_PORT:-8888}/mcp/`, one bank per repository
(`owner-repo`, derived by the plugin's `scripts/bank-id.sh` from the `origin` remote), a shared
`personal` bank, and a guard that keeps memory append-only. The server exposes recall, retain,
reflect, tags and a few read tools; deletion tools are outside its MCP allowlist.

Two facts shape everything below:

- The server listens on the host's loopback interface. Runners in sbx sandboxes and in the cloud
  cannot reach it.
- Memory is append-only. A wrong memory cannot be cleanly taken back.

## Into the order: recall at seal (D11)

When an order is sealed, the gateway (on the host) recalls from:

- the order repo's bank, using the same id rule as `bank-id.sh`, and
- the `personal` bank,

and inlines the results into the brief, each with its Hindsight id and tags. Because they are part
of the sealed request:

- the approval hash covers them, so what the runner is told is exactly what Angel approved,
- Angel sees them in the brief at the approval prompt, which is the moment a wrong or poisoned
  memory would matter,
- runners never query memory themselves, so no runner needs network access to the host.

This matches the work plugin's rule that an order is self-contained.

Open: how many memories, which recall query (the brief's intent, the touched paths, both), and a
size budget that leaves room for the brief.

## Out of the run: the insights loop (D12, D13, D14)

Runners can report insights: things they learned that may be worth remembering. The flow:

1. Report. The brief tells the runner to write insights to a fixed channel (05): a workspace file
   `.factory/insights.jsonl` (never committed) for local and sandbox runners, a fixed section of the
   result or PR body for cloud runners. Each insight carries:
   - `kind`: convention, gotcha, failure, decision,
   - `statement`,
   - `evidence`: a file and line, or command output,
   - `scope`: this repo or personal,
   - `confidence`.
2. Collect. When the order finishes, the gateway reads the channel through the runner adapter and
   treats every insight as untrusted input: size caps, a secret scan, schema validation.
3. Stage. Each candidate is stored in the factory's own store, not in Hindsight, tagged with the
   order id, the runner id, the model and the order's verification verdict. Staging exists because
   Hindsight is append-only.
4. Review. Angel reviews candidates in an inbox (D13), grouped by order, next to the order's brief
   and verdict. He promotes, edits or rejects each one.
5. Retain. A promoted insight is retained into the repo bank or the `personal` bank with
   provenance tags: `order:<id>`, `runner:<id>`, `source:factory-insight`. A rejected one stays in
   the store as a rejected candidate, which is itself an eval signal.

Nothing is retained automatically in the first version. A tier ladder for automatic promotion
(for example, a gotcha with evidence from a verified order) can come later, once the Learning
station has outcomes to calibrate it. Conventions, decisions and anything scoped `personal` should
stay manual even then.

## Order id as the trace key (D14)

Because every promoted memory carries `order:<id>`:

- "what did order X teach us" is a tag query,
- when a memory shows up in a later brief, its id and tags lead back to the order, the runner and
  the verdict that produced it,
- a memory from a bad order can at least be found and countered with a corrective memory, even
  though it cannot be deleted.

## Risks specific to this station

- Memory poisoning. A runner reading hostile repo content could report a hostile "insight". Staging,
  the manual inbox and showing recalled memories at approval are the three defences.
- Inbox fatigue. If candidates pile up unread, the loop produces nothing. The inbox should show
  counts and age, and the success measures (07) should track promotion rate.
- Bank id drift. If the gateway and the plugin derive bank ids differently, recall and retain hit
  different banks. Reuse `bank-id.sh`'s rule exactly, ideally by calling it.
