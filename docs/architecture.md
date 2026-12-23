# Software factory architecture

Status: draft, reviewed by a four-reviewer council on 2026-12-15
Owner: Angel Cantu
Sources: the [exploration](explorations/2026-12-01-initial-exploration/README.md) (decisions D1 to
D16, P1, P2; questions Q, risks R and spikes S are in its
[file 08](explorations/2026-12-01-initial-exploration/08-open-questions-and-risks.md)), the
[constitution](../.specify/memory/constitution.md), `specs/001` to `specs/006`, and the code in
`src/software_factory/`.

This is the architecture of the personal software factory as it stands and as it is meant to end
up. It separates what is **built** (specs 001 to 006, merged) from what is **designed but not built**
(gateway, memory, insights, sandbox and cloud runners).

| Tag | Meaning |
|---|---|
| Built | In merged code. Checked against the source on 2026-12-15 by a reviewer who read it |
| **[planned]** | From the exploration; no code yet |
| **[unverified]** | Stated, but not observed or checked |

**Read this first.** 30 seconds: sections 1 and 2. 5 minutes: add 3, 5 and 12. Everything else is
reference. Section 13 lists where each fact lives.

## 1. What the factory is

A factory accepts an **order** (intent plus brief), freezes it, waits for Angel to approve exactly
that frozen order, hands it to an interchangeable **runner**, and then decides for itself whether the
work counts as done. Four ideas carry everything else:

| Idea | One line | Constitution |
|---|---|---|
| Sealed order | Anything that can change what runs is frozen and covered by a request hash | I |
| Prompted dispatch | Only a human answer to a prompt for that exact order starts a run, once | II |
| Core decides done | A runner's exit means "finished"; the core evaluates the sealed deliverable predicate | III |
| Ports and adapters | The core never branches on runner kind; every outside system sits behind a port | IV |

Scope: one person, one machine, orders placed by Angel from Claude Code or his own terminal (D2; the
`sf` command is a driving adapter beside the future gateway, **[planned]**: today only tests and
acceptance scripts place orders). The factory never merges PRs.

| Area | Status |
|---|---|
| Order core, lifecycle, SQLite store, `claude@local` runner, verification | Built (specs 001 to 006) |
| Gateway, OAuth, memory recall, insights inbox, sbx and cloud runners, GitHost | **[planned]** |

## 2. System context

```mermaid
flowchart LR
    angel([Angel])
    cc["Claude Code session<br/>(model + permission prompt)"]
    subgraph factory["software-factory (this repo)"]
        gw["Gateway [planned]<br/>MCP over HTTP, OAuth"]
        core["Order core [built]"]
        store[("SQLite store [built]<br/>factory.db")]
    end
    runners["Runners<br/>claude@local [built]<br/>sbx, cloud [planned]"]
    git["Git repo and GitHub<br/>branch factory/ORDER_ID"]
    hs["Hindsight memory [planned]<br/>host loopback only"]

    angel -- "approves each dispatch" --> cc
    cc -- "place_order, dispatch, status" --> gw
    gw --> core
    core --> store
    core -- "Runner port" --> runners
    core -- "Verifier port" --> git
    runners -- "commits on the order branch" --> git
    core -. "recall at seal, retain on promotion" .-> hs
```

Today neither the gateway nor `sf` exists. The core is a library with no entry point, and a contract
test (`tests/contract/test_no_entry_points.py`, backed by `entry_points.py`) fails if any entry point,
`__main__` module or server import appears. The `sf` command (spec 007) and, later, the gateway are
the driving adapters; no other door is opened.

## 3. Layers

```mermaid
flowchart TB
    subgraph driving["Driving side (who asks)"]
        gw["Gateway [planned]"]
        tests["Tests and acceptance scripts [built]"]
    end
    subgraph core["Order core (deterministic apart from the clock, process-liveness checks and port calls)"]
        oc["OrderCore: create_order, update_draft, seal_order,<br/>dispatch, resolve, observe_order, cancel_order,<br/>get_outputs, teardown_order, verify_order,<br/>get_verification, get_order, get_events, list_orders,<br/>get_allow_paths"]
        lc["lifecycle.py: TRANSITIONS and ALLOWED_ACTORS"]
        vf["verification.py: predicate evaluation"]
        util["hashing.py, secrets_scan.py, safe_paths.py"]
    end
    subgraph ports["Ports (Protocols the core owns) and the store"]
        rp["Runner: launch, lookup, poll,<br/>cancel, collect, release"]
        vp["Verifier: head, is_ancestor, count_commits,<br/>file_kind, file_size, read_file,<br/>run_commands, holder_alive, stop_group, clean"]
        sp["Store: concrete SqliteStore, public method set pinned by a test"]
    end
    subgraph adapters["Adapters"]
        cl["claude_local.py, claude_local_control.py"]
        lg["verifiers/local_git.py"]
        sq["sqlite_store.py"]
        planned["sbx, claude cloud, codex cloud,<br/>MemoryPort, GitHostPort [planned]"]
    end
    gw --> oc
    tests --> oc
    oc --> lc
    oc --> vf
    oc --> util
    oc --> rp
    oc --> vp
    oc --> sp
    rp --> cl
    rp -.-> planned
    vp --> lg
    sp --> sq
```

Rules the code enforces, not just the docs:

- `lifecycle.TRANSITIONS` is one table. [lifecycle.md](lifecycle.md) embeds a table rendered from it,
  and `tests/contract/test_lifecycle_doc.py` fails on drift. The Mermaid diagram in section 5 is
  hand-copied and not tested.
- `lifecycle.ALLOWED_ACTORS` maps each operation to the actors (`model`, `operator`, `core`) that may
  perform it. Only `operator` may `dispatch`. The `core` actor alone performs `resolve` and
  `observe_order`. The actor is a string the caller asserts; nothing authenticates it yet (section 8).
- Refusals are `FactoryError` carrying a fixed `ReasonCode` plus an optional field name and location.
  No free text, and never runner text, crosses a port or reaches the store. Runner failures are one
  argument-less `RunnerError` (`runners/_proc.py`).

### Port inventory

| Port | Owner of the interface | Built adapters | Planned adapters | Test double |
|---|---|---|---|---|
| Runner | `runner.py` | `claude@local` | `claude@sbx`, `claude@cloud`, `codex@cloud`, later harnesses | `tests/fakes/runner.py` |
| Verifier | `verifier.py` | `local_git` | host-side checks for sandbox and cloud via a GitHost adapter | `tests/fakes/verifier.py` |
| Store (not a Protocol) | `sqlite_store.py`; `OrderCore` builds `SqliteStore` itself and `tests/contract/test_store_seam.py` pins its public methods | SQLite | none. Swapping it means rewriting the transaction layer (`BEGIN IMMEDIATE`, busy retry, conflict retry), not adding an adapter | real SQLite in tests |
| Memory | not yet | none | Hindsight (recall at seal, retain on promotion) | none |
| GitHost | not yet | none | GitHub through `gh` | none |

The Verifier port today mixes repo inspection (`head`, `is_ancestor`, `count_commits`, file reads)
with command execution and local process supervision (`run_commands`, `holder_alive`, `stop_group`,
`clean`). A sandbox or cloud verifier cannot satisfy the second half, so that port will need to split
(gap G9).

Constitution IV allows a port only at an external boundary or where two adapters exist or one is
concretely next. Memory and GitHost are not in the code for that reason.

## 4. The order

### 4.1 Sealed fields and the request hash

`create_order` and `update_draft` refuse unknown field names (`INVALID_FIELD`). `seal_order` freezes
the draft into a write-once `requests` row and computes `request_hash` (`hashing.py`: sha256 over
canonical JSON of the whole request; floats and non-string keys are refused). The request holds every
draft field: intent, brief, repo, base SHA, runner id, launch description (including the model and
a time limit that defaults to 6 hours), the deliverable predicate, and the optional `memories` and
`conventions`, plus the order id and target branch `factory/<order-id>`. Sealing refuses missing or
invalid fields, unknown runners (`UNKNOWN_RUNNER`) and any secret found in intent, brief, repo,
conventions, memories, launch description or verify commands (`SECRET_IN_BRIEF`).
**[planned]** Automatic recall of memories at seal arrives with the Memory port; the fields already
exist and are hashed.

### 4.2 Deliverable predicate

Sealed with the order and evaluated by the core, never by the runner. Check kinds are `branch`,
`commits`, `verify`, `task`, `report`, `pr`, `settings` and `scope`. `settings` is stored only when
the collected outputs say whether the order's factory-written settings file is unchanged (spec 007).
`scope` fails an order whose tree difference from `base_sha` changes a protected path or removes a
test file that the sealed `allow_paths` does not cover ([spec 008](../specs/008-scope-check/spec.md));
it is judged before any verify command runs, and its rows are stored last. Every check ends `pass`, `fail`, `skipped` or
`not_evaluated`; any `fail` or `not_evaluated` makes the order `partial`, otherwise `delivered`.
`not_evaluated` means the factory did not or could not judge it: dependent checks after a failed
`branch` or `commits` check (for `scope`, a `base_sha` that is not an ancestor of the head), or `pr: required`, which has no git host yet (reason `no_git_host`).
`pr: optional` is `skipped`. No order is `delivered` on a check the factory could not make.

## 5. Lifecycle

Hand-copied from `lifecycle.TRANSITIONS`; edge labels are explanatory. If this diagram and the table
in [lifecycle.md](lifecycle.md) disagree, the table wins.

```mermaid
stateDiagram-v2
    [*] --> draft
    draft --> sealed: seal_order
    sealed --> launching: dispatch (prompted, hash re-checked)
    sealed --> cancelled: cancel_order
    launching --> running: handle stored or found by lookup
    launching --> failed: no launch found
    running --> delivered: verify, predicate met
    running --> partial: verify, predicate not met
    running --> failed: run failed or timed out
    running --> cancelled: cancel_order
    delivered --> landed
    delivered --> closed
    partial --> closed
    failed --> closed
    cancelled --> closed
    landed --> [*]
    closed --> [*]
```

| State | Meaning | How it ends |
|---|---|---|
| `launching` | Attempt consumed, outcome not yet known | `resolve` asks `lookup`; never launches again. No cancel edge: cancelling here is refused |
| `partial` | Runner finished, predicate not fully met | Names what is missing. A retry is a new order |
| `landed`, `closed` | Terminal | **No built operation reaches them**; the edges exist for later features. The factory never merges, so `landed` waits for a GitHost port |

## 6. Key flows

### 6.1 Seal, approve, dispatch

```mermaid
sequenceDiagram
    autonumber
    actor A as Angel
    participant M as Model (Claude Code)
    participant C as OrderCore
    participant S as Store
    participant R as Runner

    M->>C: create_order, update_draft (model or operator)
    M->>C: seal_order
    C->>C: secret scan, runner known, hash request
    C->>S: write requests row, status sealed
    Note over A,M: Claude Code asks. What it shows is G2: the call carries an id and a hash
    A->>M: answers the permission prompt
    M->>C: dispatch(order_id, {request_hash}) as operator
    C->>S: re-read request, recompute hash, compare (HASH_MISMATCH)
    C->>S: one transaction: approval row, attempt row (consume once), status launching, event
    C->>R: launch(order_id, launch_description) at most once
    R-->>C: handle
    C->>S: responses row (handle, launched_at), status running, event
```

Guarantees (the prompt and the actor label are planned gateway behaviour; today a test calls `dispatch` with `actor="operator"`), each pinned by tests (`tests/integration/test_dispatch_*`, `test_tamper.py`,
`test_core_crash_points.py`):

- An approval and an attempt are each consumed exactly once, enforced by primary keys and triggers in
  the store as well as by the core.
- A crash between "attempt consumed" and "handle stored" leaves `launching`. `resolve` then asks the
  runner `lookup(order_id)`; found means `running`, not found (once the in-flight marker has expired)
  means `failed`, inconclusive means stay `launching`. The core never calls `launch` twice.
- Dispatch is the only operation with an approval parameter, and a contract test fails if any other
  public method gains one.

### 6.2 Observe, verify, tear down (three separate operations)

```mermaid
sequenceDiagram
    autonumber
    participant C as OrderCore
    participant R as Runner (claude@local)
    participant V as Verifier (local_git)
    participant S as Store

    Note over C,S: observe_order (actor core)
    C->>R: poll(order_id, handle)
    R-->>C: running, finished, failed or unknown (untrusted)
    alt finished
        C->>R: collect(order_id, handle, launch_description)
        Note over R: commits what the run left in its checkout<br/>to factory/ORDER_ID, returns Outputs
        C->>S: event run_finished
    else timed out
        C->>S: status failed (RUN_TIMED_OUT), then cancel and release
    else runner reports failed
        C->>S: status failed (RUN_FAILED), nothing torn down automatically
    end

    Note over C,S: verify_order (actor core or operator)
    C->>S: claim verification (token, holder pid, pgid)
    C->>R: collect again, to get the outputs
    C->>V: head, is_ancestor, count_commits, changes, file reads
    C->>V: run_commands in a throwaway checkout of the head SHA
    V-->>C: CommandResult per argv (no text)
    C->>S: one commit: verifications and verification_checks rows, status delivered or partial

    Note over C,S: teardown_order (core or operator)
    C->>R: release(order_id, handle, launch_description)
    C->>S: event released
```

Design points worth keeping:

- **Poll is stateless.** There is no poll row. "Finished", "released" and "owes teardown" are derived
  from events (specs 005 and 006).
- **Verify never releases.** A `delivered` or `partial` order keeps its checkout until
  `teardown_order` runs. Only a timeout, a cancel or a late handle owes an automatic cancel and
  release.
- **The factory makes the commit.** `collect` runs `git add -A` and a commit on `factory/<order-id>`;
  it never merges or pushes. This is because no allowed permission mode lets a session commit
  **[unverified]**: taken from the Claude docs (spec 005 research R4), not observed; spike S7 did not
  try commits. A run that moves outside its checkout is out of scope
  ([amendments](../specs/005-claude-local-observation/amendments.md)).
- **Verify commands run with a minimal environment** (`PATH`, `HOME`, `USER`), no shell, a per-command
  time bound and an overall bound, in a throwaway checkout of the judged commit. `CommandResult`
  carries no output text, so command output cannot reach the store or the model. This is
  host-local execution of repo code, not isolation (section 8, G10).
- **Verification is claimed.** A `verify_claims` row (token, holder pid and start time, process group)
  stops two verifiers of one order and lets a later caller find and stop an orphaned process group
  (`VERIFY_IN_PROGRESS`).
- **Reads are fixed-field.** `get_verification` returns outcome, head SHA, times and per-check `seq`,
  `kind`, `ref`, `outcome`, `reason`, `exit_code`, `duration_ms`, `found`, `needed`. The request hash
  is not returned, and nothing is derived from a runner's report. `get_allow_paths` returns a sealed
  order's `allow_paths`, each entry escaped to printable ASCII (no raw path leaves the core): an empty
  list when the predicate has no such field, and nothing for a draft or for a sealed value that is
  not a valid allow list.

### 6.3 Who drives it

Nothing in the built system calls `resolve`, `observe_order` or `verify_order` on a schedule. The
core makes each call safe to repeat and to run after a crash, but a reconciler (a startup sweep for
`launching` orders plus a periodic tick that observes `running` orders and enforces the time limit
from the stored `launched_at`) is **[planned]** and belongs to the gateway. Until it exists, a crashed
or forgotten order stays where it was, and a `claude --bg` session can keep running unwatched (G6).

## 7. Data

SQLite, WAL, `synchronous=FULL`, one file `<store_root>/factory.db` at mode 0600, reached only through
the store interface ([spec 002](../specs/002-factory-database/spec.md); the choice of SQLite over Postgres was made 2026-12-02). The order change and its event commit in one
transaction, which removes the old `order.json` versus `events.jsonl` gap. Write-once and
append-only rules are triggers, so a bug in the core cannot silently violate them.

```mermaid
erDiagram
    orders ||--o| requests : "sealed body, write-once"
    orders ||--o| approvals : "consumed once"
    orders ||--o| attempts : "consumed once, marker"
    orders ||--o| responses : "handle, launched_at"
    orders ||--o{ events : "append-only, seq"
    orders ||--o| verifications : "verdict, head_sha"
    verifications ||--o{ verification_checks : "per check result"
    orders ||--o| verify_claims : "live verifier"

    orders {
        text order_id PK
        text repo
        text status
        int version
    }
    requests {
        text order_id PK
        text body
    }
    approvals {
        text order_id PK
        text source
        text request_hash
    }
    verifications {
        text order_id PK
        text request_hash
        text head_sha
    }
    verification_checks {
        text order_id FK
        int seq
        text kind "branch commits verify task report pr settings scope"
        text outcome "pass fail skipped not_evaluated"
    }
```

Columns shown are a subset; the full schema is in
[data-model.md](../specs/002-factory-database/data-model.md).

Success measures from the constitution (orders per week, delivered orders that fail audit, dispatches
without approval, double dispatches) are answerable as SQL over `orders`, `approvals`, `attempts` and
`events` (the store has fixed question methods; no dashboard or view **[planned]**). That was the reason for choosing a database over `events.jsonl`
([exploration](../specs/002-factory-database/exploration.md)). Postgres is the escape hatch if a second host or concurrent writers appear.

## 8. Trust boundaries

The honest summary: the core defends against its own bugs, stale callers and runner output. It does
**not** defend against any process running as Angel's user (the model's shell, the run, the verify
commands, a local script). Every audit measure assumes an uncompromised user account.

```mermaid
flowchart LR
    subgraph trusted["Trusted: factory process"]
        core2["Order core"]
        store2[("Store")]
    end
    subgraph human["Human"]
        ang(["Angel's answer to a prompt"])
    end
    subgraph semi["Semi-trusted: Claude Code session"]
        model2["Model: may create, seal, cancel, read"]
    end
    subgraph untrusted["Untrusted, all running as Angel's user"]
        run["Runner and its output"]
        repo["Repo content under change"]
        cmds["Sealed verify commands, run in a throwaway checkout"]
    end

    ang -->|"approval for one exact hash"| model2
    model2 -->|"actor: model or operator (asserted, not authenticated)"| core2
    core2 <--> store2
    core2 -->|"launch description"| run
    run -->|"state, untrusted"| core2
    repo --> run
    core2 -->|"argv, restricted env, no isolation"| cmds
    cmds -->|"exit code and duration only"| core2
```

### What is enforced

| Threat | Defence | Where |
|---|---|---|
| Runner text reaches the model | `Poll` and `CommandResult` carry no text; one argument-less `RunnerError`; refusals are a code plus field and location | ports, `runners/_proc.py`, `errors.py`. `get_outputs` still shows the model a checkout path and branch name (factory-derived) |
| Drift between approval and launch | Request is write-once; `HASH_MISMATCH` when the stored request no longer matches its hash; `APPROVAL_REQUIRED` when the approval carries the wrong hash | `hashing.py`, `core.py`, store triggers |
| Double launch | Attempt consumed once (primary key plus trigger); `resolve` uses `lookup`, never `launch` | core, store |
| Core bug breaks write-once or append-only rules | Triggers in SQLite, `trusted_schema=OFF` | `sqlite_store.py` |
| Verify command hangs or floods | No shell, per-command and total bounds, output never stored, process-group kill checked against start time | `verifiers/local_git.py` |
| Hooks and git config in the repo under change | `core.hooksPath=/dev/null`, config-defined hooks disabled, fsmonitor off, `--no-verify` on every factory git call | `git_hooks.py`, `local_git.py` |
| Repo-level Claude settings or MCP config steering a run | Launch uses `--setting-sources ''`, `--strict-mcp-config` and a permission mode limited to `acceptEdits`, `dontAsk`, `plan` | `claude_local.py`, `claude_local_args.py` |
| Symlinks and path tricks | `UNSAFE_STORE_PATH` and no-follow opens for the store root; separate symlink refusals for the runner and verifier roots; `factory.db` and its WAL files at mode 0600 | `safe_paths.py`, runner, verifier |
| Secrets in a brief | Tripwire: four fixed patterns (private key header, GitHub token, `sk-` key, AWS key id) over intent, brief, repo, conventions, memories, launch description and verify commands. Not DLP, and run output is never scanned | `secrets_scan.py`, `core.py` |

### What is not enforced

| Threat | Reality | Fix path |
|---|---|---|
| Model approves its own order | `dispatch` needs `actor == "operator"`, but the actor is a string the caller supplies, and the approval is any dict carrying the sealed hash. `seal_order` hands that hash to the model. `approvals.source` is the constant `operator_signal`, so rows do not show whether a human answered. Today the guarantee is structural: no adapter exposes `dispatch` (`entry_points.py` scan) | Gateway maps the prompted call to the operator label and records a prompt id (S1) **[planned]** |
| The prompt does not show the order | The planned `dispatch` takes an id and a hash, which is not what Angel needs to read | G2 |
| Side door: a model with Bash launches `claude` itself or calls the loopback gateway | Not prevented (R5). Any same-user process can reach a loopback service unless tokens are unreadable to it | S2, Host and Origin checks, or a 0600 unix socket **[planned]** |
| Store tampering by a same-user process | Mode 0600, triggers and the hash defend against bugs and other users, not the same user: the body and its hash live in one file, with no event hash chain or external anchor | Tamper-evident events **[planned]** (G13) |
| Verify command reads or writes anything Angel can | Verify runs repo code (tests, Makefiles) with `HOME`, a restricted `PATH` and network. Only the output channel to the model is closed | Verify placement follows runner placement (G10) |
| Runner credentials | `HOME` is passed, so file-based credentials are reachable; the allowlist stops environment variables only. The runner's `PATH` is copied unfiltered, unlike the verifier's | G4 |
| Prompt injection via brief or repo content | A run obeys repo text inside its own permissions; mitigations are the launch flags above, the factory-owned commit, and core-evaluated predicates | G4 |
| Branch moves after verification | `verifications.head_sha` is recorded, but the branch tip can move later; anything that lands must compare against it. A session is not proven stopped before `collect` | G12 |
| Planted hooks in the shared `.git` | A worktree shares the common git dir, so a run can plant hooks or config that later run under Angel's own git | G4 |
| `repo` identity | The hash covers the repo path and base SHA, not repository contents beyond that SHA | accepted |

## 9. Runners and placements

A **runner** is an agent at a placement under one id (`claude@local`). The core never branches on
kind (D6). The six Runner methods are `launch`, `lookup`, `poll`, `cancel`, `collect`, `release`.

| Runner | Status | Notes |
|---|---|---|
| `claude@local` | Built (specs 004, 005) | A git worktree on branch `factory/<order-id>` from the base SHA, `claude --bg`, listing through `claude agents --json`. Not an OS sandbox: it runs as Angel's user, restricted only by Claude's permission mode (R6) |
| `claude@sbx:claude-daily` | **[planned]**, next | Proves a second placement. Clone in the guest, run, push. Verification must move into the sandbox or be refused for `verify` checks (G10). Open: sandbox per order or shared |
| `claude@cloud`, `codex@cloud` | **[planned]** | Provider owns the environment; observation mostly through GitHub; needs a stronger secret scan and fully inline briefs |
| Codex, pi, Kimi harnesses, SDK agents | **[planned]** | Adapter-only additions if the ports hold |

One runner end to end before the next (constitution VIII). Spec 006 closes that loop for
`claude@local`: launch, observe, collect, verify, then a truthful `delivered` or `partial`.
A per-order budget or turn cap in the launch description (hash-covered) should be a runner contract
requirement before the sbx and cloud runners (G7).

## 10. [Planned] Gateway, memory, insights

Not built. Included so the built parts are not designed into a corner.

```mermaid
flowchart LR
    cc2["Claude Code"] -- "MCP over HTTP on loopback, OAuth" --> gw2["Gateway service"]
    gw2 --> core3["OrderCore"]
    gw2 -- "tools: place_order, dispatch (ask rule), status,<br/>cancel, list_orders, inbox, promote, reject" --> cc2
    core3 -- "seal: recall repo bank and personal bank" --> mem["Hindsight"]
    run3["Runner"] -- "writes .factory/insights.jsonl" --> core3
    core3 -- "stage candidates, tagged order id" --> store3[("Store: insights")]
    ang3(["Angel"]) -- "promote, edit, reject" --> store3
    store3 -- "retain with order:ID tags" --> mem
```

- **Gateway (P1, proposed).** A long-running local service so runs keep being observed with no
  session open. It is the only driving adapter, and the home of the reconciler (section 6.3). "Only
  writer of the store" is a goal, not today's state: the store is built for several processes
  (`BEGIN IMMEDIATE`, concurrency tests), so enforcing a single writer needs a lock or a refused
  second open. What OAuth protects is open (Q1); a live round trip (S2) comes first. As a loopback
  service it needs a token the run cannot read, Host and Origin checks, or a 0600 unix socket.
- **Memory (D10, D11).** Recalled at seal by the gateway and inlined, hash-covered, so runners never
  reach the host. Recalled memories are shown at the approval prompt.
- **Insights (D12 to D14).** Runner-reported, treated as untrusted (size caps, secret scan, schema
  check), staged in the store, promoted only by Angel. Nothing is retained automatically because
  Hindsight is append-only.
- **Prompted dispatch (S1).** The design rests on a Claude Code `ask` rule on the `dispatch` tool.
  Two things are unproven: whether it prompts in auto mode, and whether the prompt shows enough to
  approve (arguments are an id and a hash). The gateway should return a human-readable rendering of
  the sealed order that the prompt displays and the gateway re-derives from the sealed body.
  This is the riskiest assumption in the design.
- **Credentials.** The gateway's OAuth app, cloud tokens and sandbox git credentials are provisioned
  by a human step before the feature that needs them. The core and the runners never read the secret
  store.

## 11. Delivery model

Work arrives through the SDD lifecycle in [AGENTS.md](../AGENTS.md): constitution, specify, plan,
tasks, implement, converge, each feature as independently mergeable stacked PRs (`gh stack`). Tests
are RED then GREEN with fakes and call counts; gates are tests or checked-in result files. CI runs
`uv run pytest -q` on a self-hosted Docker runner, and any skipped test fails the run, except the one
`/proc`-dependent test on a host without `/proc`.

| Spec | Feature | Status |
|---|---|---|
| [001](../specs/001-order-core/spec.md) | Order core, lifecycle, sealed order | Built |
| [002](../specs/002-factory-database/spec.md) | SQLite store | Built |
| [003](../specs/003-order-workflow-integration/spec.md) | Workflow journeys (fake runner, real SQLite) | Built |
| [004](../specs/004-claude-local-runner/spec.md) | `claude@local` launch and lookup | Built |
| [005](../specs/005-claude-local-observation/spec.md) | Observe, cancel, collect, release | Built |
| [006](../specs/006-verification-results/spec.md) | Verification and results | Built |
| next | Gateway, reconciler, sbx runner, memory, insights, cloud | **[planned]** |

## 12. Known gaps and open questions

| # | Gap | Effect | Retired by |
|---|---|---|---|
| G1 | No `sf` command, gateway or other entry point | Nothing can place an order outside tests and acceptance scripts | Gateway spec, after S1 and S2 |
| G2 | Prompted dispatch unproven: does it prompt in auto mode, and does it show the order? (S1) | The governance claim is a design, not an observed fact | Spike S1, and a rendering the prompt must display |
| G3 | OAuth purpose undecided (Q1) | Risk of repeating the work plugin's mistake of building it first | Decide Q1, then S2 |
| G4 | `claude@local` is not a sandbox: Angel's user, credentials under `HOME`, shared `.git`, prompt injection through repo content | Unattended local runs can touch anything Angel can | Sandbox placement, spike S6 |
| G5 | Required `pr` check always `partial` | No order reaches `delivered` with `pr: required` | A delivery feature with a GitHost port |
| G6 | No reconciler: nothing calls `resolve`, `observe_order` or `verify_order`; time limits are enforced only when observed; a `launching` order whose process identity is unreadable can stay `launching`, and a late-starting session may outlive a `failed` order **[unverified, from reading the code]** | Crashed or forgotten orders stay put; a `claude --bg` session can run unwatched | Gateway reconciler (Q2) |
| G7 | No per-order budget or cost record (R10) | Unattended or cloud runs could run away | Hash-covered turn or budget cap in the launch description |
| G8 | Demand risk (R1) | Third unused dispatch-plus-inbox tool | Kill criterion: under 1 order a week for 4 weeks, checked against the event log |
| G9 | Verifier port mixes repo inspection with local process supervision, and `verify_claims` stores a local pid | Cloud and sandbox verification cannot satisfy it | Split the port when the second placement lands |
| G10 | Verify commands execute repo code on the host | Isolation gained by a sandbox runner is lost at verify time | Verify runs where the runner ran, or `verify` checks are refused for non-local runners |
| G11 | A verify claim whose holder start time is unreadable looks alive **[unverified]** | `VERIFY_IN_PROGRESS` until someone intervenes | Reconciler |
| G12 | The branch can move after `head_sha` is recorded | A later merge may not be what was verified | Landing compares against `head_sha` |
| G13 | Actor is asserted, `approvals.source` is a constant, events are not tamper-evident, single-writer is not enforced | Audit measures assume an uncompromised user | Gateway records a prompt id; optional event hash chain |
| G14 | Success-measure queries and views do not exist | Adoption and safety measures cannot be read yet | A small `report` operation over the existing tables |

## 13. Where to find things

| Question | File |
|---|---|
| What are the lifecycle rules? | [lifecycle.md](lifecycle.md), `src/software_factory/lifecycle.py` |
| What does each operation return and refuse? | [001 core API](../specs/001-order-core/contracts/core-api.md), [005 core operations](../specs/005-claude-local-observation/contracts/core-operations.md), [006 core operations](../specs/006-verification-results/contracts/core-operations.md) |
| How is the store laid out? | [002 data model](../specs/002-factory-database/data-model.md), [006 store API](../specs/006-verification-results/contracts/store-api.md) |
| How does `claude@local` behave? | [004 contract](../specs/004-claude-local-runner/contracts/claude-local-runner.md), [005 observation contract](../specs/005-claude-local-observation/contracts/runner-observation.md) |
| How is verification judged? | [006 verifier port](../specs/006-verification-results/contracts/verifier-port.md) |
| Why these decisions? | [exploration README](explorations/2026-12-01-initial-exploration/README.md) |
