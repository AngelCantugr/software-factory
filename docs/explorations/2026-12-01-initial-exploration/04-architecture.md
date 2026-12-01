# 04. Architecture

Ports and adapters (D7). The order core is pure and knows nothing about Claude Code, Docker,
GitHub or any runner. Everything that touches the outside world sits behind a port with one or more
adapters.

```
                Claude Code session
                       |  MCP over HTTP, OAuth
     +-----------------v------------------------------------------+
     |  gateway: driving adapter, long-running local service (P1)  |
     |                                                            |
     |   +----------------------------------------------------+   |
     |   | order core                                          |   |
     |   |  seal, approve-by-hash, consume-once dispatch,      |   |
     |   |  lifecycle, deliverable predicate, insights staging |   |
     |   |  store + events (the registry)                      |   |
     |   +-----+-------------+--------------+-------------+----+   |
     +---------|-------------|--------------|-------------|--------+
          RunnerPort    MemoryPort      GitHostPort    (later: NotifierPort,
               |         Hindsight       GitHub         EvalSinkPort, ...)
     +---------+------------------------------+
     | harness / SDK runners | cloud runners  |
     | (invocation adapters) | (own placement)|
     +-----------+-----------+----------------+
                 |
            PlacementPort
             |          |
       local worktree   sbx sandbox
```

## Principles

- The core is deterministic and has no I/O of its own beyond the store. Every external system is
  behind a port, so it can be faked in tests (the work plugin's fake-executor oracle with call
  counts, 02).
- No speculative ports inside the factory. A port exists at an external boundary, or where two
  adapters exist now or one is concretely next. Registry and verification are core functions, not
  ports: the registry is the core's own store, and verification is core logic that reads through
  the GitHost and Placement ports.
- One table drives both the lifecycle code and the lifecycle docs, so they cannot drift (02).

## The order core

### The sealed order

Fields frozen at seal and covered by the request hash:

- intent and brief (rendered from a template per work type),
- source repo, base SHA and target branch (`factory/<order-id>`),
- runner id, and the exact launch description the runner adapter produced from the order (for a
  CLI runner, the argv; for a cloud runner, the request body), including the model,
- the deliverable predicate (below),
- the memories recalled at seal (06), inlined with their Hindsight ids,
- skill or convention text the runner must follow, snapshotted.

The work plugin's defect was that the model a runner used came from data outside the hash. Here the
rule is: if it can change what runs, it is in the hash.

### Approval fused with dispatch

There is no separate "approve" record the model could write. Proposed mechanism (from the
architecture read, option G3): the gateway exposes `dispatch(order_id)` as an MCP tool, and a
Claude Code permission `ask` rule on that exact tool name makes Claude Code prompt Angel every
time. His answer to the prompt is the approval. In one locked update the gateway records
`approval.by = "permission_prompt"` with the hash, consumes the attempt and launches. The hash is
still re-checked from disk at dispatch to catch drift between seal and launch.

What this guarantees, stated plainly: the factory never records or performs a dispatch without
Angel answering a prompt for that exact order. It does not stop a model that holds Bash from
launching `claude` or `codex` outside the factory; a Bash `ask` rule "isn't a security boundary
around the program" (Claude Code permissions docs). Whether OAuth can close the HTTP side of that
gap is open question Q1 (08). Whether the `ask` rule prompts in auto mode is spike S1 (08).

### Lifecycle (trimmed from the work plugin's 12 states)

`draft -> sealed -> launching -> running -> delivered | partial | failed | cancelled -> landed | closed`

- `launching` is the work plugin's `submit_unknown`: the attempt is consumed, the outcome is not yet
  known; resolved by lookup, never by relaunch.
- `partial` is new: the runner finished but the deliverable predicate is not fully met. It names
  what is missing and can be resumed as a child order.
- A runner's exit only ever means "finished". `delivered` is decided by the core.

### The deliverable predicate

Sealed at seal time, defaulted per work type, editable before seal:

```
{ branch, min_commits_past_base, verify: [{cmd, expect}], tasks: [ids],
  pr: required | optional, report_path }
```

- change: branch exists, at least one commit past base, verify commands pass.
- SDD slice: the listed task ids are checked in `tasks.md` at the head commit, plus verify.
- review or research: a report file with required sections.

Where it is evaluated depends on placement: in the order's worktree locally, through `sbx exec` in a
sandbox, and through the GitHost port (`gh` on the pushed branch and PR) for cloud runners.

### The store

The work plugin kept orders per repo under the git common dir. This factory needs one order book
across repos (G1, vault rule 1), so the proposal is a per-user store owned by the gateway (for
example under `~/.local/state/software-factory/`), with each order recording its repo. Per-order
directory, `flock`, atomic replace with a directory `fsync`, append-only `events.jsonl`, write rules
by part (request frozen at seal, approval once, response frozen at dispatch; status, results and
insights mutable). Only the gateway process writes it.

## The gateway

The gateway is the factory's MCP front door and the only driving adapter in the first version.

- Process model (P1, proposed): a long-running local service, so that runs keep being observed and
  verified when no Claude Code session is open. How it is started and kept alive (a launchd agent,
  a `task up` like `hindsight-setup`) is open.
- Transport: MCP over HTTP on the loopback interface, registered by the thin plugin as an `http`
  MCP server (the same shape `hindsight-memory` uses for Hindsight).
- OAuth (D5): Claude Code connects as an OAuth client. What the tokens protect is Q1 in 08; the
  candidates are listed there.
- Tools, first version: `place_order` (draft and seal from a brief), `dispatch` (prompted, see
  above), `status`, `cancel`, `list_orders`, `inbox` (staged insights), `promote_insight`,
  `reject_insight`. Inputs are ids and structured fields; outputs are fixed fields, never raw runner
  text (02: the injection channel).
- Observation: the gateway polls each running order through its runner adapter with backoff, and
  evaluates the deliverable predicate when the runner reports finished. No session cron, no leases.
  A fail-open SessionStart line in the thin plugin can list orders that changed state since the last
  session.

## Ports, first version

| Port | Direction | Adapters in v1 | Later |
|---|---|---|---|
| Gateway (MCP) | driving | Claude Code over HTTP + OAuth | TickTick, GitHub issues, vault |
| RunnerPort | driven | `claude` (harness) | Codex, pi, Kimi harnesses; SDK agents; Claude cloud, Codex cloud |
| PlacementPort | driven | local worktree, sbx sandbox (`claude-daily`) | other sandbox kits, project-type environments |
| MemoryPort | driven | Hindsight (recall at seal, retain on promotion) | none planned |
| GitHostPort | driven | GitHub through `gh` | none planned |
| Notifier, EvalSink | driven | none (later phases) | status back to the source surface; eval store |

## The thin plugin in the marketplace

Lives in `angel-personal-claude-marketplace` as `plugins/software-factory/`:

- registers the gateway's HTTP MCP server,
- one listed skill for placing and dispatching orders, and one user-invoked (not model-invoked)
  skill for the insights inbox; listing cost kept to about 400 characters,
- documents the `ask` rule Angel adds to his own settings (a plugin cannot ship permission rules
  [unverified]),
- a fail-open SessionStart hook for the "orders changed" line,
- stdlib-only and no runtime of its own, so it fits the marketplace's conventions.

## Dependencies and language

The repo is free to have its own `pyproject` and dependencies (D1), unlike the marketplace. Python
is the default because the work plugin's core is Python and ports cleanly; whether to use an MCP SDK
or a small hand-written JSON-RPC layer, and which OAuth library, is open (08).

## Security notes carried forward

- Runner output is untrusted everywhere: status and results reach the model only as fixed fields;
  insights are staged, never retained directly (06).
- Secret scan of the brief at seal, before it leaves the machine for a sandbox or a cloud runner.
- Runner processes get an environment allowlist, not a copy of the gateway's environment.
- Local supervisors launch with `-I`/`-P` and a working directory the factory owns (02).
- Store files are created with restrictive permissions and without following symlinks.
