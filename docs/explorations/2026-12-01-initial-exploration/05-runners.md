# 05. Runners

## A runner is a runner (D6)

A runner is anything that takes a sealed order and produces its deliverable. The factory never
branches on what kind of runner it is. Kinds seen so far:

- a CLI harness run headless: Claude Code, Codex, pi, Kimi,
- an agent written with an SDK (Claude Agent SDK, a LangGraph worker such as the second-brain
  assistant),
- a CLI harness running inside an sbx sandbox,
- a cloud environment task: Claude cloud and Codex cloud first (D8).

## Three separate words

The work plugin overloaded "pi" as a lane, an executor and a host (02). Here:

- agent: which model harness does the work (`claude`, `codex`, `pi`, `kimi`, or an SDK agent),
- placement: where it runs (this Mac in a worktree, an sbx sandbox, a provider's cloud),
- runner: an agent at a placement, registered under one id, for example `claude@local`,
  `claude@sbx:claude-daily`, `codex@cloud`.

The work plugin's card schema tied `cli` to "local and event-driven", which made remote CLIs and
cloud tasks impossible to describe. Here the card describes invocation and placement independently.

## How adapters compose

- Harness and SDK runners are an invocation adapter (how to build the command or call for this
  agent from the sealed order) plugged into a placement adapter (prepare a workspace at the sealed
  base SHA, run the command there, read results back). Four harness invocations times two placements
  give eight runners from six small pieces.
- Cloud runners implement the Runner port directly: the provider owns the environment, so there is
  no placement adapter.

## The Runner port

Every runner adapter provides, as pure functions over the order plus a thin effectful shell:

| Operation | Meaning |
|---|---|
| `launch_spec(order)` | The exact command or request that will run, sealed into the hash |
| `launch(spec)` | Start it; return a handle durable enough to look up again |
| `poll(handle)` | `running`, `finished`, `failed` or `unknown`, plus last-activity time |
| `cancel(handle)` | Stop it; idempotent |
| `collect(handle)` | Where the outputs are: branch, PR, report path, insights channel |

Plus data on the card: work types it accepts, concurrency limit, timeout (enforced, unlike the work
plugin), maximum brief size, whether it can reach the network, and how insights come back.

## Placements

### Local worktree

From the work plugin's local runner: a detached git worktree pinned to the sealed base SHA, a
detached supervisor that writes a process receipt before "started", symlink-safe file handling,
cleanup that also runs `git worktree prune`. Fixes that must land: enforced timeout, kill-based
cancel, environment allowlist, supervisor launched isolated from the repo under change.

Caveat recorded by the architecture read: a worktree is not an OS sandbox. A local runner runs with
Angel's full user permissions.

### sbx sandbox

`sbx-setup` already builds one mountless daily sandbox per agent: `claude-daily`, `codex-daily`,
`pi-daily`, `kimi-daily`. Repositories are cloned inside the guest under `/home/agent/src`,
credentials live in `sbx secret`, and commands run through `sbx exec --user agent <name> ...`. So
the sandbox placement is:

1. `sbx exec` to clone or fetch the repo inside the sandbox and check out the sealed base SHA on
   `factory/<order-id>`,
2. write the sealed brief into the guest,
3. `sbx exec` the agent headless with the sealed launch spec,
4. the agent pushes its branch using the sandbox-scoped GitHub credential,
5. the factory verifies from the host through the GitHost port and, where needed, `sbx exec`.

Open details: one sandbox per order or a shared daily sandbox with one clone per order; how a
sandbox gets the factory's insights channel (possibly a small factory kit in `sbx-setup`); whether
the sandbox can report back to the gateway through Docker's MCP gateway, which brokers sandbox
access to host-registered MCP servers [unverified for this use]. The sandbox adapter belongs to
this repo; `sbx-setup` keeps providing the sandboxes.

### Cloud (Claude cloud, Codex cloud)

The provider owns the environment. The adapter submits the sealed brief, keeps the provider's task
or session id as the handle, and observes delivery mostly through GitHub: the sealed branch and PR.
The architecture read verified that the local Claude CLI has a `--cloud` option and that routines
can be triggered through an API that returns a session URL; the Codex cloud interface was not
checked [unverified]. Cloud runners need the seal-time secret scan, and their skills and memories
must be inline in the brief, since they cannot reach the host.

## Insights channel

Every runner must be able to return insights (06). The card says how: a file the runner writes in
its workspace (`.factory/insights.jsonl`, never committed) for local and sandbox runners, a fixed
section of the result or PR body for cloud runners. The brief tells the runner where and in what
shape.

## Order of introduction

First version: `claude@local`, then `claude@sbx:claude-daily` to prove the Placement port. Then
`claude@cloud` and `codex@cloud` to prove a runner without a placement. Then the remaining
harnesses (Codex, pi, Kimi) at both placements, then SDK agents. One runner works end to end
before the next is added (02, do not repeat 1).
