# Software factory architecture

Status: draft for council review, 2026-12-15
Owner: Angel Cantu
Sources: `docs/explorations/2026-12-01-initial-exploration/` (decisions D1 to D16, P1, P2),
`.specify/memory/constitution.md`, `specs/001` to `specs/006`, and the code in `src/software_factory/`.

This is the architecture of the personal software factory as it stands and as it is meant to end
up. It separates what is **built** (specs 001 to 006, merged) from what is **designed but not built**
(gateway, memory, insights, sandbox and cloud runners). Every claim about the built part was
checked against the source on 2026-12-15; claims about the unbuilt part come from the exploration
and are marked **[planned]** or **[unverified]**.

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

Scope: one person, one machine, orders placed from Claude Code only (D2). The factory never merges
PRs.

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

Today the gateway does not exist. The core is a library with no entry point, and a contract test
(`tests/contract/test_no_entry_points.py`, backed by `entry_points.py`) fails if any entry point,
`__main__` module or server import appears. That is deliberate: the gateway is the only door, and it
is built last so nothing else can open one first.

## 3. Layers

```mermaid
flowchart TB
    subgraph driving["Driving side (who asks)"]
        gw["Gateway [planned]"]
        tests["Tests and acceptance scripts [built]"]
    end
    subgraph core["Order core (deterministic, no I/O except the store)"]
        oc["OrderCore: create, update_draft, seal, dispatch,<br/>resolve, observe, cancel, get_outputs,<br/>teardown, verify, reads"]
        lc["lifecycle.py: TRANSITIONS and ALLOWED_ACTORS"]
        vf["verification.py: predicate evaluation"]
        hs["hashing.py, secrets_scan.py, safe_paths.py"]
    end
    subgraph ports["Ports (Protocols the core owns)"]
        rp["Runner: launch, lookup, poll,<br/>cancel, collect, release"]
        vp["Verifier: head, is_ancestor, count_commits,<br/>file_kind, file_size, read_file,<br/>run_commands, holder_alive, stop_group, clean"]
        sp["Store seam: the public store interface"]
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
    oc --> hs
    oc --> rp
    oc --> vp
    oc --> sp
    rp --> cl
    rp -.-> planned
    vp --> lg
    sp --> sq
```

Rules the code enforces, not just the docs:

- `lifecycle.TRANSITIONS` is one table. The Mermaid state diagram in section 5 and
  `docs/lifecycle.md` are generated from or checked against it (`tests/contract/test_lifecycle_doc.py`).
- `lifecycle.ALLOWED_ACTORS` maps each operation to the actors (`model`, `operator`, `core`) that may
  perform it. Only `operator` may `dispatch`. The core's own actor performs `resolve` and
  `observe_order`.
- Refusals are `FactoryError` carrying a fixed `ReasonCode`. No free text, and never runner text,
  crosses a port or reaches the store.

### Port inventory

| Port | Owner of the interface | Built adapters | Planned adapters | Test double |
|---|---|---|---|---|
| Runner | `runner.py` | `claude@local` | `claude@sbx`, `claude@cloud`, `codex@cloud`, later harnesses | `tests/fakes/runner.py` |
| Verifier | `verifier.py` | `local_git` | host-side checks for sandbox and cloud via a GitHost adapter | `tests/fakes/verifier.py` |
| Store | `sqlite_store.py` (seam from spec 002) | SQLite | none; revisit only with a second host or concurrent writers | real SQLite in tests |
| Memory | not yet | none | Hindsight (recall at seal, retain on promotion) | none |
| GitHost | not yet | none | GitHub through `gh` | none |

Constitution IV allows a port only at an external boundary or where two adapters exist or one is
concretely next. Memory and GitHost are not in the code for that reason.

## 4. The order

### 4.1 Sealed fields and the request hash

`seal_order` freezes the draft into a write-once `requests` row and computes `request_hash`
(`hashing.py`). The hash covers everything that can change what runs: intent and brief, repo, base
SHA, target branch `factory/<order-id>`, runner id, the exact launch description (including the
model), the deliverable predicate and the time limit. Sealing refuses unknown fields, unknown runners
and any brief that fails the secret scan (`SECRET_IN_BRIEF`). [planned] Recalled memories and
snapshotted conventions join the sealed set when the Memory port lands.

### 4.2 Deliverable predicate

Sealed with the order and evaluated by the core, never by the runner. The stored check kinds are
`branch`, `commits`, `verify`, `task`, `report` and `pr`; outcomes are `pass`, `fail`, `skipped` and
`not_evaluated`. A check the factory cannot make is `not_evaluated`, and an unmet required check makes
the order `partial`. So a required `pr` check, which no built feature can evaluate, ends `partial`
naming it. No order is `delivered` on a check the factory could not make.

## 5. Lifecycle

Generated from `lifecycle.TRANSITIONS`; if this diagram and the table disagree, the table wins.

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

`launching` is the "attempt consumed, outcome not yet known" state. It is resolved by `lookup`
(`resolve`), never by launching again. `partial` is the runner-finished-but-predicate-unmet state and
names what is missing.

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
    Note over A,M: Claude Code shows the exact order and asks
    A->>M: answers the permission prompt
    M->>C: dispatch(order_id, {request_hash}) as operator
    C->>S: re-read request, recompute hash, compare (HASH_MISMATCH)
    C->>S: one transaction: approval row, attempt row (consume once), status launching, event
    C->>R: launch(order_id, launch_description) at most once
    R-->>C: handle
    C->>S: responses row (handle, launched_at), status running, event
```

Guarantees, each pinned by tests (`tests/integration/test_dispatch_*`, `test_tamper.py`,
`test_core_crash_points.py`):

- An approval and an attempt are each consumed exactly once, enforced by primary keys and triggers in
  the store as well as by the core.
- A crash between "attempt consumed" and "handle stored" leaves `launching`. `resolve` then asks the
  runner `lookup(order_id)`; found means `running`, not found (once the in-flight marker has expired)
  means `failed`, inconclusive means stay `launching`. The core never calls `launch` twice.
- Dispatch is the only operation with an approval parameter, and a contract test fails if any other
  public method gains one.

### 6.2 Observe, collect, verify

```mermaid
sequenceDiagram
    autonumber
    participant C as OrderCore
    participant R as Runner (claude@local)
    participant V as Verifier (local_git)
    participant S as Store

    loop each observation
        C->>R: poll(order_id, handle)
        R-->>C: running, finished, failed or unknown (untrusted)
    end
    alt finished
        C->>R: collect(order_id, handle, launch_description)
        Note over R: commits what the run left in its checkout<br/>to factory/ORDER_ID, returns Outputs
        C->>S: event run_finished
        C->>S: claim verification (token, holder pid, pgid)
        C->>V: head, is_ancestor, count_commits, file reads
        C->>V: run_commands in a throwaway checkout of the head SHA
        V-->>C: CommandResult per argv (no text)
        C->>S: verifications row plus verification_checks rows
        C->>S: status delivered or partial
        C->>R: release(order_id, handle, launch_description)
    else timed out or failed
        C->>R: cancel, then status failed or cancelled
    end
```

Design points worth keeping:

- **Poll is stateless.** There is no poll row. "Finished", "released" and "owes teardown" are derived
  from events (spec 005, 006 clarification).
- **The factory makes the commit.** No allowed Claude permission mode lets a session commit, so
  `collect` commits the checkout to `factory/<order-id>` itself. A run that touches git state outside
  the checkout is outside what the factory can vouch for [unverified: S7 findings in
  `specs/005-claude-local-observation/s7-findings.md` hold the evidence].
- **Verify commands run with a minimal environment** (`PATH`, `HOME`, `USER`), no shell, a per-command
  time bound and an overall bound, in a throwaway checkout of the judged commit. `CommandResult`
  carries no output text, so command output cannot reach the store or the model.
- **Verification is claimed.** A `verify_claims` row (token, holder pid and start time, process group)
  stops two verifiers of one order and lets a later caller find and stop an orphaned process group
  (`VERIFY_IN_PROGRESS`).
- **Reads are fixed-field.** `get_verification` returns outcome, head SHA, times and per-check
  `seq`, `kind`, `ref`, `outcome`, `reason`, `exit_code`, `duration_ms`, `found`, `needed`. Nothing is
  derived from a runner's report.

## 7. Data

SQLite, WAL, `synchronous=FULL`, one file `<store_root>/factory.db` at mode 0600, reached only through
the store interface (decision 2026-12-02; spec 002). The order change and its event commit in one
transaction, which removes the old `order.json` versus `events.jsonl` gap. Write-once and
append-only rules are triggers, so a bug in the core cannot silently violate them.

```mermaid
erDiagram
    orders ||--|| requests : "sealed body, write-once"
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
        text kind "branch commits verify task report pr"
        text outcome "pass fail skipped not_evaluated"
    }
```

Success measures from the constitution (orders per week, delivered orders that fail audit, dispatches
without approval, double dispatches) are SQL questions over `orders`, `approvals`, `attempts` and
`events`. That was the reason for choosing a database over `events.jsonl` (`factory-database`
decision). Postgres is the escape hatch if a second host or concurrent writers appear.

## 8. Trust boundaries

```mermaid
flowchart LR
    subgraph trusted["Trusted: factory process"]
        core2["Order core"]
        store2[("Store")]
    end
    subgraph human["Human"]
        ang([Angel's answer to a prompt])
    end
    subgraph semi["Semi-trusted: Claude Code session"]
        model2["Model: may create, seal, cancel, read"]
    end
    subgraph untrusted["Untrusted"]
        run["Runner and its output"]
        repo["Repo content under change"]
        cmds["Sealed verify commands, run in a throwaway checkout"]
    end

    ang -->|"approval for one exact hash"| model2
    model2 -->|"actor: model or operator"| core2
    core2 <--> store2
    core2 -->|"launch description"| run
    run -->|"state, untrusted"| core2
    repo --> run
    core2 -->|"argv only, minimal env"| cmds
    cmds -->|"exit code and duration only"| core2
```

| Threat | Defence | Where |
|---|---|---|
| Model approves its own order | `dispatch` is operator-only; approval is consumed once; the hash is re-checked at launch | `lifecycle.ALLOWED_ACTORS`, core, store triggers |
| Drift between approval and launch | Request is write-once; `HASH_MISMATCH` on recompute | `hashing.py`, store |
| Double launch after a crash | Attempt consumed once; `resolve` uses `lookup`, never `launch` | core, spec 001 FR |
| Runner text reaches the model | Fixed fields only; `CommandResult` and `Poll` carry no text; one argument-less `RunnerError` | ports, `errors.py` |
| Secrets leave the machine in a brief | Secret scan at seal | `secrets_scan.py` |
| Symlink or path tricks in the store | `UNSAFE_STORE_PATH`, `safe_paths.py`, mode 0600 | store, runner |
| Verify command escapes or hangs | No shell, env allowlist, per-command and total bounds, process-group kill checked against start time | `verifiers/local_git.py` |
| Side door: a model with Bash launches `claude` itself | **Not prevented.** The guarantee is only "the factory records no dispatch without a prompt answer". OAuth may narrow the HTTP side (Q1) | exploration 08 R5 |

## 9. Runners and placements

A **runner** is an agent at a placement under one id (`claude@local`). The core never branches on
kind (D6). The six Runner methods are `launch`, `lookup`, `poll`, `cancel`, `collect`, `release`.

| Runner | Status | Notes |
|---|---|---|
| `claude@local` | Built (specs 004, 005) | Detached git worktree, `claude --bg`, listing through `claude agents --json`. Launch, lookup, poll, cancel, collect and release exist. A worktree is not an OS sandbox: it runs with Angel's permissions (R6) |
| `claude@sbx:claude-daily` | Planned, next | Proves a second placement. Clone in the guest, run, push; verification from the host. Open: sandbox per order or shared |
| `claude@cloud`, `codex@cloud` | Planned | Provider owns the environment; observation mostly through GitHub; needs the secret scan and fully inline briefs |
| Codex, pi, Kimi harnesses, SDK agents | Planned | Adapter-only additions if the ports hold |

One runner end to end before the next (constitution VIII). Spec 006 closes that loop for
`claude@local`: launch, observe, collect, verify, then a truthful `delivered` or `partial`.

## 10. Planned: gateway, memory, insights

Not built. Included so the built parts are not designed into a corner.

```mermaid
flowchart LR
    cc2["Claude Code"] -- "MCP over HTTP on loopback, OAuth" --> gw2["Gateway service"]
    gw2 --> core3["OrderCore"]
    gw2 -- "tools: place_order, dispatch (ask rule), status,<br/>cancel, list_orders, inbox, promote, reject" --> cc2
    core3 -- "seal: recall repo bank and personal bank" --> mem["Hindsight"]
    run3["Runner"] -- "writes .factory/insights.jsonl" --> core3
    core3 -- "stage candidates, tagged order id" --> store3[("Store: insights")]
    ang3([Angel]) -- "promote, edit, reject" --> store3
    store3 -- "retain with order:ID tags" --> mem
```

- **Gateway (P1, proposed).** A long-running local service so runs keep being observed with no
  session open. It becomes the only driving adapter and the only writer of the store. What OAuth
  protects is still open (Q1); a live OAuth round trip (S2) comes before OAuth-dependent code.
- **Memory (D10, D11).** Recalled at seal by the gateway and inlined, hash-covered, so runners never
  reach the host. Recalled memories are shown at the approval prompt.
- **Insights (D12 to D14).** Runner-reported, treated as untrusted (size caps, secret scan, schema
  check), staged in the store, promoted only by Angel. Nothing is retained automatically because
  Hindsight is append-only.
- **Prompted dispatch (S1).** The design rests on a Claude Code `ask` rule on the `dispatch` tool.
  Whether it prompts in auto mode is unverified and is the riskiest unproven assumption.

## 11. Delivery model

Work arrives through the SDD lifecycle in `AGENTS.md`: constitution, specify, plan, tasks, implement,
converge, each feature as independently mergeable stacked PRs (`gh stack`). Tests are RED then GREEN
with fakes and call counts; gates are tests or checked-in result files. CI runs `uv run pytest -q` on
a self-hosted Docker runner, and any skipped test fails the run.

```mermaid
flowchart LR
    s1["001 order core"] --> s2["002 SQLite store"] --> s3["003 workflow journeys"]
    s3 --> s4["004 claude@local launch"] --> s5["005 observe, cancel, collect"] --> s6["006 verify and results"]
    s6 --> n1["next: gateway, then sbx runner, memory, insights, cloud"]
```

## 12. Known gaps and open questions

| # | Gap | Effect | Retired by |
|---|---|---|---|
| G1 | No gateway or entry point | Nothing can place an order outside tests and acceptance scripts | Gateway spec, after S1 and S2 |
| G2 | Prompted dispatch unproven in auto mode (S1) | The governance claim is a design, not an observed fact | Spike S1 |
| G3 | OAuth purpose undecided (Q1) | Risk of repeating the work plugin's mistake of building it first | Decide Q1, then S2 |
| G4 | `claude@local` runs with Angel's full permissions | Unattended local runs can touch anything | Sandbox placement, spike S6 |
| G5 | Required `pr` check always `partial` | No order reaches `delivered` with `pr: required` | A delivery feature with a GitHost port |
| G6 | Gateway restart behaviour (Q2) | `launching` recovery exists in the core; the service wrapper does not | Gateway spec |
| G7 | Cost: no per-order budget or cost record (R10) | Unattended or cloud runs could run away | Runner budget flags, event field |
| G8 | Demand risk (R1) | Third unused dispatch-plus-inbox tool | Kill criterion: under 1 order a week for 4 weeks |

## 13. Where to find things

| Question | File |
|---|---|
| What are the lifecycle rules? | `docs/lifecycle.md`, `src/software_factory/lifecycle.py` |
| What does each operation return and refuse? | `specs/001-order-core/contracts/core-api.md` and the contracts in 005 and 006 |
| How is the store laid out? | `specs/002-factory-database/data-model.md`, `sqlite_store.py` |
| How does `claude@local` behave? | `specs/004-claude-local-runner/`, `specs/005-claude-local-observation/contracts/runner-observation.md` |
| How is verification judged? | `specs/006-verification-results/contracts/` |
| Why these decisions? | `docs/explorations/2026-12-01-initial-exploration/README.md` |
