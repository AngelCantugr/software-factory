# Council roadmap: vision and roadmap after the first six specs

Status: settled
Date: 2026-12-15
Owner: Angel Cantu

Angel accepted every recommendation below on 2026-12-15 ("accept all, start 007"); the decisions are logged as D17-D25 in the [initial exploration](../2026-12-01-initial-exploration/README.md) decision table.

Date of debate: 2026-12-15. Five-member council, 4 rounds x 5 turns, moderated. Full debate: [transcript.md](transcript.md). Inputs: a built-vs-not gap analysis against the articles, the CircleCI, Stripe Minions and Uber articles, and the repo (specs 001-006, `src/software_factory/`).

Council: KEEPER (architecture guardian), VALIDATOR (CircleCI lens), BLUEPRINT (Stripe lens), ECONOMIST (Uber lens), OWNER (product owner and skeptic).

## 1. The verdict in one paragraph

The factory's spine (sealed orders, consume-once approval, restart-safe state machine, independent verification) is as strong as anything in the reference systems. But today **no order can land**. Nothing outside the tests can place an order (FR-018, `tests/contract/test_no_entry_points.py`), and nothing pushes a branch or opens a PR. The roadmap therefore leads with **a way in and a way out** (a CLI and PR delivery), hardens the run first, and captures data from the very first order. Everything else from CircleCI, Stripe and Uber arrives on a **measurable trigger** read from a weekly report, not up front.

## 2. Findings the council surfaced (new since the gap analysis)

| Finding | Source | Why it matters |
|---|---|---|
| No entry point exists by design (FR-018) | OWNER, `specs/001-order-core/spec.md:257` | Zero orders possible; the kill criterion cannot even be tested |
| `release()` deletes the session transcript unread | ECONOMIST, `runners/claude_local_control.py:346` | The only source of usage data is destroyed irreversibly |
| The runner inherits the real `HOME` | BLUEPRINT, `runners/claude_local_args.py:10` | Any test the agent runs can read gh/ssh/cloud credentials; "no push" means little |
| The agent could edit its worktree's `.claude/` settings, hooks, or test config | BLUEPRINT, VALIDATOR [unverified] | Moving goalposts: 006 seals commands but not what they execute |
| "006 isolates the verdict, not the run" | BLUEPRINT | The verify checkout is safe; the agent's run is not |
| An `ask` permission rule prompts in every mode, including auto and bypass; `dontAsk` and headless deny it | Moderator fact-check, Claude Code permissions docs | Approval can stay human from inside Claude Code without a TTY |

## 3. Roadmap: what to build now (specs 007-010)

One spec is one gh stack; every layer merges on its own.

| Spec / layer | Contents | Reference idea it brings |
|---|---|---|
| **007-1** CLI driving adapter | `sf order new\|seal\|approve\|status`, `/order` skill, `ask` rule on `sf order approve` (never allowlisted, actor `angel@claude-code`), contract test pinning the single entry point, `--from <local path>` freezes a spec/file into the sealed brief, count-only `sf report --week` | Stripe/CircleCI intake; Stripe pre-hydration (local only) |
| **007-2** Runner hardening | `SF_RUNNER_HOME` with only Claude auth (no gh/ssh/cloud creds), `--settings` from the order directory, settings hash at launch and collect | Stripe devbox blast-radius idea, without a sandbox |
| **007-3** Transcript capture | `artefacts` table (schema v2 + migration test), copy all session `.jsonl` files, no-copy-no-delete in `release()`, `usage_missing` reason, "denied tool calls per order" report line | Uber "every run leaves data" |
| **008** `scope` check kind (amends 006; parallel with 007) | Fail on protected paths (`.claude/`, hooks, `.github/workflows/`, verify config) unless in sealed `allow_paths`; fail on deleted/renamed tests; settings-hash mismatch fails | CircleCI "passing tests is not enough" |
| **009-1** Delivery (GitHostPort, the only new port) | Core pushes; ready PR for `delivered`, draft PR with failing checks for `partial`, nothing for `failed`; PR body = `Order:` trailer, brief hash, rendered check table; `deliveries` table | All three end in a human-reviewed PR; Chunk "ordinary code for ordinary tasks" |
| **009-2** Landing and rescue | `landed` recorded by `sf order status`; pinned verified SHA; `rescue` event when merged head differs, with a one-key reason `intent\|test\|context\|env\|skip`; wait split (Angel / agent / review); factory-share line | CircleCI "measure waiting and interventions" |
| **009-3** CI recorded, report complete | `gh pr checks` stored read-only at landing; usage columns (turns, compactions, agent minutes); top failing checks; one line naming the biggest bucket | CircleCI outer loop; Uber unit metrics |
| **010** Advisory Stop hook | Runner adapter installs a Stop hook running the sealed `verify[].cmd`; never decides status; stops blocking after N cycles | CircleCI inner loop / sidecar microbuilds; Stripe local lint |

**Architecture impact (KEEPER's verdict):** no new statuses, one new port (GitHostPort), new tables `artefacts` and `deliveries`, new events `pr_opened`, `landed`, `rescue`, `ci_recorded`, `usage_missing`, `intervention`. Core invariants hold. Guard against "convenience erosion" with a contract test that `orders.status` is written only through `lifecycle.transition`.

## 4. Vision tier: how it ends up resembling CircleCI, Stripe and Uber

Nothing here gets a spec number until its trigger fires (OWNER's rule, accepted by all).

| Capability | Resembles | Form here | Trigger |
|---|---|---|---|
| Bounded fix loop | Stripe "fix CI" node, max 2 rounds; Chunk deviations | Child order from parent tip, inherits predicate, sealed `fix: {max_rounds: 2, escalate: [{model, effort}...]}` budget, consumed one unit at a time; same budget covers local and CI failures | First real verify-fail `partial`; CI half: >=2 orders in 4 weeks where 006 passed but CI failed |
| Derived approval (own spec + architecture review) | Uber managed agents | `source = budget:<parent>/<unit>`, minted only in the same transaction as the unit | Before the fix loop; needs Angel's decision |
| Effort as a sealed field; role defaults | Uber subagent/effort defaults | Config defaults sealed per order: plan Opus/high, build Sonnet/medium, fix rung 1 build@high then Opus, review Opus never equal to builder | Ships with the fix loop; defaults change after ~30 orders in a role |
| Reviewer | Chunk review agent, Uber uReview | Read-only `review` check kind, pass/fail/warn/skip, approve only with >=1 pass and 0 fail | delivered->landed is the biggest wait 2 weeks running, or >=2 intent-miss rescues in 4 weeks |
| Plan order | Chunk plan stage (single approval) | `permission_mode=plan`, report deliverable | 2 design-reason rescues in 4 weeks on orders with >5 tasks |
| Inner fast subset | CircleCI sidecar microbuild | Sealed `role: inner` subset of verify | Median Stop-hook time >60s |
| Test selection | CircleCI Smarter Testing | Diff-based selection | Median verify time >5 min |
| Pre-hydration from URLs, Hindsight at seal | Stripe pre-hydration, Uber context graph | Deterministic fetch frozen and hashed into the brief | 2 missing-context rescues in 4 weeks; Hindsight on first rescue already in memory |
| sbx placement | Stripe devboxes, Chunk sidecar VMs | PlacementPort adapter (D3) | First order with text Angel did not write, or a `scope`/settings-hash tampering catch |
| Standing orders | Uber managed agents | Scheduler driving adapter, sealed template hash + periodic budget, typed params only, sbx only, revocable | >=3 orders/week for 4 weeks and one templated order type repeating >=3 times |
| Trace analysis | Uber session anti-patterns, skill papercuts | Report section first; later an agent proposing CLAUDE.md/skill edits through the D13 inbox | Same repeated-failure row for 3 weeks |

**Dropped for good (at this scale):** Toolshed-style tool catalog, pre-warmed devbox pools, agentic conductor (the state machine already is one), Pareto model benchmarks, code mode and tool search, context graph, cost dashboards, Slack/web intake, self-healing CI on main.

**Resulting shape (Chunk's five stages):** Plan (plan order) -> Build (claude@local, later sbx) -> Validate (Stop hook, then 006, then CI) -> Integrate (GitHostPort + fix budget) -> Merge (Angel).

## 5. Risks and their earliest signals

| Risk | Raised by | Earliest signal |
|---|---|---|
| Angel keeps using interactive Claude Code; orders stay <3/week | ECONOMIST | Factory share of merged PRs, flat by week 3 |
| The stack takes so long that weeks pass with no real order | OWNER | Days to first merged `Order:` PR; target <1 week after 009-1, stop and diagnose past 2 weeks |
| `dontAsk` silently denies tools; runs fail invisibly | BLUEPRINT | Denied tool calls per order in the week-1 report |
| Verification theatre: weak verify makes `delivered` meaningless | VALIDATOR | Rescue rate of `delivered` vs `partial`; similar rates = predicate not discriminating |
| Convenience erosion: status writes bypass `transition()` | KEEPER | Contract test on status writes |

## 6. Decisions to record (KEEPER's list)

FR-018 amendment (exactly one allowlisted `sf` entry point); D17 CLI as second driving adapter invoked from Claude Code (D2 holds); D5 gateway/OAuth and P1 service deferred, not dropped; D18 approval via `ask` rule, never allowlisted, TTY fallback; D19 GitHostPort the only new port, push/PR deterministic; D20 host runs use `dontAsk` + allowlist, sbx on trigger; D21 vision tier trigger-gated; store schema v2.

## 7. Angel's decisions (all recommendations accepted 2026-12-15)

1. **Success measure:** share of merged PRs through the factory, or raw count of >=3 orders/week? Recommendation: count for the kill criterion, share (>=50% of eligible PRs by month 6) as the target.
2. **Isolation:** may runs execute repo code on the main machine under a credential-stripped `SF_RUNNER_HOME`, or must sbx exist first? Recommendation: host now, sbx on trigger.
3. **Test bar:** must a repo have a real test command in its sealed verify before it takes change orders? Recommendation: yes; repos without one take only plan/report orders.
4. **Home repo:** which one repo carries every eligible change through `sf` for the first 4 weeks? Recommendation: one Angel touches weekly, with real tests, not software-factory itself. The repo itself is still to be named.
5. **Derived approval:** may an order ever run without your keystroke via a budget you sealed earlier? Recommendation: yes, only through a sealed budget consumed one unit at a time; decide before the fix loop.

## 8. Recorded dissents

- KEEPER: derived approval must get its own spec and architecture review.
- OWNER: no vision-tier item gets a spec or design doc before its trigger.
- BLUEPRINT: sbx must not wait for standing orders (accepted, own trigger).
- ECONOMIST: usage columns must not wait for a `partial` (accepted into 009-3).
- VALIDATOR: rescues need a reason or three triggers can never fire (accepted into 009-2).
