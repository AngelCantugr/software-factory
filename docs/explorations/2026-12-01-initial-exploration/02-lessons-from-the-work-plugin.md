# 02. Lessons from the work plugin

The work plugin `software-factory` 0.10.11 was analysed read-only on 2026-12-01 by six parallel
agents (domain, executors, hosts and hooks, gateway and security, history, marketplace fit), then
read by a product owner and an architect. The full reports are in the marketplace worktree (see
README). This is the distilled version.

## What it was

About 10.9k lines of stdlib Python code and 15.8k lines of tests, plus a TypeScript pi extension. It
turned intent into a sealed `order.json`, dispatched it to Ampersand (remote, through an OAuth MCP
gateway) or to pi (local, through a detached supervisor in a git worktree), watched it with
session cron and leases, and tracked it to a merged or closed PR. It supported three hosts
(Claude Code, Codex, pi). Real use: about 14 orders in one multi-day SDD session, all on the local
pi runner. No live Ampersand submission through the gateway was ever recorded, and the gateway's
native acceptance was never performed.

## Keep: the ideas that held up

1. The sealed order. A self-contained request (brief, source and base SHAs, skill text) frozen at
   seal, its rendered bytes hashed, an approval bound to that hash, and the hash re-checked from
   disk at dispatch. It survived every reversal in the plugin's history.
2. Consume-once dispatch. The single submit attempt is consumed before anything is sent. An
   uncertain outcome becomes a state (`submit_unknown`, here "launching") that is resolved by
   lookup, never by blind resubmission. Replay and duplicate probes were all denied in testing.
3. The store. One directory per order, `flock`, atomic replace, an append-only `events.jsonl`,
   rules about which parts may change after seal enforced on every write.
4. A stdlib core behind one CLI with a JSON envelope and fixed exit codes. It survived three hosts
   without a contract change.
5. The executor folder contract. A data card plus pure adapter functions, validated by schema, and
   a lint that keeps executor names out of shared skill text. The right seam; it needs the changes
   in 05.
6. Per-order git worktree at the sealed SHA, plus a detached supervisor that writes a process
   receipt before reporting "started"; a missing receipt means "uncertain", not "failed".
7. Put the dispatch inside a process you own. Hooks fail open on crash and timeout (shown in the
   plugin's native smoke tests in both Claude Code and Codex), so a hook is never the boundary.
   Claude Code hooks now take `onFailure: "block"`, which narrows but does not remove this.
8. Fail-closed habits: order-id-only tool input, fixed reason codes, a fake-executor test oracle
   with call counts, and failure rows (throw, malformed output, timeout) in every acceptance matrix.
9. The was/now/why amendment ledger and a field-feedback triage table with a "checked in code"
   column.

## Do not repeat

1. Multi-host parity before one host worked end to end. Hosts, pi and per-host watching cost about
   3.3k code and 3.4k test lines; native acceptance never completed on any host. Here: one host
   (Claude Code, D2), and one runner working end to end before the second.
2. An OAuth client for a service nobody had logged into live. The refresh path advertised by the
   server raised `NotImplementedError` in the client. Here: do one live OAuth round trip before
   building around it (08, S2).
3. Prose gates that code ignored. pi was enabled for submission while its gating smoke test read
   "NOT RUN", and the README lagged six minor versions. Here: gates are tests or checked-in result
   files.
4. Flip-flopping on how runs are watched (cron, then manual refresh, then required, then an
   undocumented exception). Here: pick one mechanism early; the long-running gateway owns watching
   (P1).
5. Treating process exit as delivery. Two orders produced only the failing-test commit and were
   reported done (field defect F2). Here: a sealed deliverable predicate and a `partial` state.
6. Overloading one name. "pi" was an Ampersand lane, a local executor and a host. Here: runner
   kind, placement and agent are separate words (05).
7. Plans with full code embedded (one plan was 6,074 lines and declared historical two days later).
8. A heavy, conversational order path for small units (F3, F4). Here: a one-call order for
   pre-scoped work.
9. Tolerating a red or skipped test baseline (32 failing reconcile tests, 82-101 skips).
10. Specs written as lists of disclaimers rather than behaviour.

## Defects found, to avoid by construction

- Self-approval: any agent with Bash could record `approve --by user`. The approval was a file the
  model could write.
- The model a runner actually used came from data outside the approval hash.
- Generic code defaulted the executor to Ampersand.
- The local runner's cancel could not work, its 6-hour timeout was never enforced, and no PR URL or
  result was captured.
- The supervisor ran as `python -m` with the repo under change as its working directory, so a repo
  containing a module with a matching name could replace it. Launch with `-I`/`-P` and a cwd the
  factory owns.
- Up to 300 characters of executor error text were passed back to the model, an injection channel.
- The attempt log followed symlinks and used default permissions.
- Skills loaded sibling files by bare relative path, which breaks when the working directory is the
  user's project.
- The lifecycle in the docs and the lifecycle in the code disagreed.

## What disappears without Ampersand

The lane and model routing matrix, the model catalog and its TTL, executor drift "reconcile",
host profiles and tool-name alias matching, the auto-approved retry policy, the User-Agent harness
routing, and the gateway's whole remote HTTP and OAuth half as written. The gateway's dependency
lockfile pinned a corporate package mirror and could not install on a personal machine anyway.

## How this exploration uses the lessons

The product and architecture reads concluded that only five mechanisms are irreducible: the sealed
order, a gate bound to the sealed bytes, consume-once dispatch with an uncertain-start state, a
durable ledger, and a deterministic deliverable check. All five carry into 04. Angel's direction
then adds a long-running gateway with OAuth, more runner kinds and the Context and Learning
stations; lessons 1, 2 and 4 above are the ones that direction has to watch most closely.
