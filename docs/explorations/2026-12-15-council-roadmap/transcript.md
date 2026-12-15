# Council transcript

## Round 1 · KEEPER

**(a) Must not be bent.** (1) The sealed order and approval fused with dispatch, consumed once, actor-checked (04, 001). A plan, a fix round or a review is a new sealed child order with its own approval, never a mutable order. (2) `lifecycle.TRANSITIONS` as the single table behind code and docs/lifecycle.md; most new work should need no new status. (3) The core decides `delivered`, not the runner; the predicate is sealed at seal time and already has `pr: required|optional`. (4) Ports and adapters (D6/D7): `Runner` and `Verifier` are the only Protocols (runner.py:22, verifier.py:29); the core never branches on runner kind.

**(b) Missing.** (1) Delivery, station 8: a **GitHostPort** adapter (`gh`), already listed in 04. `delivered -> landed` exists but nothing drives it. Slice: push, PR with `Order: <id>` trailer, record `landed` on merge; push by deterministic core code, never the agent. (2) Deterministic steps + bounded fix loop (stations 5, 7): steps in the sealed predicate `verify: [{cmd, expect, role: gate|autofix}]` via `verifiers/local_git.py`; fix loop = a `partial` order spawning a child order carrying the failure text, capped at 2 rounds ("resumed as a child order" in 04). No new status. (3) Per-order telemetry (station 9): model, tokens, wall time, interventions in the runner's `Outputs`, stored by the core. A field and an event type, not a port.

**(c) Do not copy:** Chunk's agentic conductor with a model roster, plan stage and two-step approval. It puts orchestration inside agents, while our core is a deterministic state machine (the property that makes 003 restart safety provable). A roster before telemetry is routing on guesses. Plan-first can later be just another order type (read-only, report deliverable).

## Round 1 · VALIDATOR

**(a)** All outer loop, nothing inner. 006 runs sealed `verify[].cmd` in a throwaway checkout with per-command limits, no shell, minimal env, no push remote; per-check pass/fail with fixed reason codes; truthful delivered/partial (spec 006, verification_checks.py, verifiers/local_git.py). That matches CircleCI's independence rule. Inner loop: verify only runs after the run ends; the agent never sees a red check while it can fix it; git_hooks.py disables hooks, it does not run them. No waiting-time or intervention records.

**(b)** (1) **Bounded fix loop**: on `partial` with a verify fail, the core creates a child order whose brief is generated from the stored check rows plus a bounded output tail; same seal/approve path; max 2 rounds, then stays `partial`. Open issue: 006 bans command output in reasons, so the tail needs a separate artefact. (2) **Inner-loop gate in the run**: install the same sealed `verify[].cmd` list as a Claude Code Stop hook for `claude@local`, so the agent cannot finish while red. Outer verifier still decides status. Same commands, two places. (3) **Reviewer gate**: read-only second order (no Write/Edit) judging the diff against AGENTS.md and the brief; checks pass/fail/warn/skip, approve only with >=1 pass and 0 fail; stored as a new `review` check kind. Settles 03's recursive-verification question: yes, one level deep. Also needed now: an `intervention` event and approval-wait timestamps, or the 07 70% measure cannot be computed.

**(c) Do not copy:** Chunk's two-step plan approval and roster. It fixed a scale bottleneck. Angel already approves a sealed brief; a second approval doubles waiting. Plan-first optional for large orders, after the fix loop.

## Round 1 · ECONOMIST

**(a)** `events` (sqlite_store.py:98) is append-only with type, actor, from/to status, at, reason, `extra` JSON. SQL alone gives queue wait, run time, cancel and refusal rates. `verification_checks` (line 203) stores kind, outcome, reason, exit_code, duration_ms per check: a ready quality signal. `responses.handle` is the Claude session id; `model` is sealed in the launch description (claude_local_args.py:28). Missing: tokens, turns, cost, effort, tool calls. Worse: `release()` removes the order's sessions (claude_local_control.py:346) and `_last_activity` reads the transcript `.jsonl` (line 520), so the one source of usage data is deleted unread (not verified whether the .jsonl survives stop/rm).

**(b)** (1) **Usage per order at collect time**: before `release`, parse the transcript, write a write-once `run_usage` row (model, tokens incl. cache, turns, tool calls by tool, wall time, est. cost). No status change. (2) **Real-work scoreboard**: `sf report` joining events, verifications, run_usage: cost per delivered order, partial/failed rate per model, interventions per order. Tests the kill criterion. (3) **Effort and model as sealed launch fields with escalation on retry**: `effort` (default medium) beside `model`; a re-order after `partial` steps up (Sonnet->Opus, medium->high) with the reason in the event. Fits Angel's escalation-over-caps preference.

**(c) Do not copy:** Uber's Pareto model selection from benchmarks. ~150 orders/year of mixed tasks is noise. Rules (role defaults + escalation), log everything, revisit after ~100 delivered orders. Trace anti-pattern mining waits too.

## Round 1 · OWNER

**(a) Can Angel use it end to end today? No, by design.** FR-018 (specs/001-order-core/spec.md:257): the core ships no CLI, console script, MCP tool or listener and is exercised only by tests until the gateway wraps it; tests/contract/test_no_entry_points.py enforces it. Driving `create_order`/`seal_order`/`dispatch` (core.py:200-284) needs a Python REPL. Even a successful order stops at delivered/partial: nothing performs `delivered -> landed`, nothing pushes or opens a PR, and local_git.py:245 removes the push remote on purpose. Commits sit locally; Angel rescues them by hand.

**(b)** (1) **One way in (lift FR-018)**: a console script `sf order new|seal|approve|status` plus a `/order` Claude Code skill calling it; approval = the Claude Code permission prompt (minimal spike S1). Change the contract test to "exactly this allowlisted entry point". Do not wait for gateway/MCP/OAuth (D5). (2) **Delivery to a PR + `landed`**: deterministic push + `gh pr create` with `Order: <id>`; poll `gh pr view --json state` for `landed`. (3) **Weekly count**: `sf report --week` over the event log: created, delivered, landed, rescued vs >=3/week, stop rule <1/week for 4 weeks. Cost telemetry can wait until this says the factory is alive. Fix loop, reviewer and plan-first wait until ~3 weeks of reports show where orders fail.

**(c) Do not copy:** pre-warmed devboxes / microVM sidecars. They solve many-engineer concurrency and prompt-free runs at scale. The 006 verify checkout already isolates the step that matters. Sandbox infra would delay (1) and (2) by weeks.

## Round 1 · BLUEPRINT

**(a) What already looks like a blueprint.** The order core already behaves like a deterministic outer blueprint. `lifecycle.py` `transition()` sets the order states, and sealing, approving, launching, polling, collecting and verifying all run as plain code. The verification station is a real deterministic node too. `verification_checks.evaluate()` turns a sealed predicate (branch, commits, verify commands, tasks, report, pr) into per-check rows with no LLM involved, and it runs the commands through `Verifier.run_commands` with `VerifyLimits`. Other deterministic parts: `git_hooks.disable_configured_hooks`, `secrets_scan.py`, and the private worktree per order in `runners/claude_local.py`, where the branch must be `factory/{order_id}` (`claude_local_args.py`). What is missing is the inside of a run. One `claude --bg` session does everything, and nothing deterministic happens between "agent starts" and "run_finished".

**(b) Three missing capabilities, each with a first slice.**
1. **Blueprint-lite with an agent fix node.** The sealed order carries `blueprint: [{kind: agent, id: implement}, {kind: command, id: lint|test, cmd, timeout}, {kind: agent, id: fix, max_rounds: 2}]`. The core runs command nodes through the existing `Verifier.run_commands` in the order's worktree. On failure it relaunches the same worktree with a fix brief built from the failing output. After 2 rounds the order ends `partial` and goes back to Angel. No new status, only node-level events.
2. **Push and draft PR as deterministic nodes, never by the agent.** Add `push` and `pr_open` nodes after `delivered`, as plain `git`/`gh` code. They fill the existing `pr` predicate kind (`verification_checks.py:54`). The agent never holds push credentials.
3. **Pre-hydration at seal.** At seal, deterministic code resolves links and paths named in the brief (issue bodies, spec files, scoped `AGENTS.md` under touched paths) and freezes them into the sealed brief and its hash. No Hindsight needed yet; context becomes reproducible and auditable.

An unattended run needs a permission mode that never prompts, which is only safe in isolation. `ALLOWED_PERMISSION_MODES` exists; whitelist a bypass mode only when egress is off. Sandbox later.

**(c) Not to copy: Toolshed** (curated ~500-tool MCP catalog). One user, one machine: the runner already gets CLAUDE.md and local CLIs. A tool gateway adds OAuth, curation and a new port before any order lands a PR. Pre-hydration gives most of the value.

## Moderator: end of Round 1

Strong agreement: delivery to a PR (deterministic push + `gh pr create`, `Order: <id>`, record `landed`) is a top-3 gap for KEEPER, BLUEPRINT and OWNER; the push is never done by the agent. Everyone rejects copying scale machinery (Toolshed, devboxes, roster/conductor, Pareto benchmarks).

New fact from OWNER: nothing outside tests can place an order (FR-018, test_no_entry_points.py). New fact from ECONOMIST: `release()` may delete the only usage data (session transcript) unread.

Round 2 contested questions (each speaker must take a position on at least Q1 and two others):
- Q1 Ordering: what is slice #1? OWNER's entry point (lift FR-018 now, before gateway/OAuth) vs delivery to PR vs fix loop.
- Q2 Fix loop shape: child order through seal/approve (KEEPER, VALIDATOR) vs a blueprint fix node that relaunches in the same worktree inside one order (BLUEPRINT). Does Angel approve every fix round? If not, how does that square with consume-once approval?
- Q3 Inner loop: Stop hook running the sealed verify commands (VALIDATOR) vs core-run command nodes between agent nodes (BLUEPRINT). Or both?
- Q4 Telemetry timing: capture usage before release now, since the data is destroyed otherwise (ECONOMIST) vs only a weekly count first (OWNER).
- Q5 Should the fix loop / reviewer wait for 3 weeks of real data (OWNER) or ship with delivery?

## Round 2 · turn 1 · BLUEPRINT

**Q1.** Agree with OWNER: lift FR-018 first, only to one allowlisted `sf order new|seal|approve|status`, with test_no_entry_points.py rewritten to pin exactly that. Delivery to PR is the second layer of the same stack. Withdraws blueprint-lite as slice #1.

**Q2.** KEEPER and VALIDATOR are right: a fix round is a child order. A relaunch inside one order would reuse a consumed approval and put a loop inside one `running` status, breaking the 003 restart-safety argument. Keeps two things: the child branches from the parent's tip (`factory/<parent>`) and inherits the parent's sealed predicate unchanged (no moving goalposts); the child's brief is generated deterministically by core code from failing check rows plus a bounded output tail stored as an artefact (settles VALIDATOR's 006 point). Approval: Angel approves every fix round for now (one keystroke at ~3 orders/week), each logged as an `intervention` event. If the log shows rubber-stamping, a later spec adds a fix budget sealed into the parent (`fix: {max_rounds: 2}`), one unit consumed per child; still consume-once, per unit.

**Q3.** Concedes to VALIDATOR: the Stop hook runs the sealed `verify[].cmd`. Core-run command nodes between agent nodes means stopping and relaunching sessions, costing more and losing context. "Blueprint" shrinks to where it is clearly right: push, `gh pr create` and the `landed` poll as deterministic post-`delivered` core steps.

**Q4.** Capture now, analyse later: before `release()`, copy the session `.jsonl` into the order directory (few lines; deletion is irreversible). Parser and `run_usage` row can wait.

**Q5.** Stop hook ships with delivery. Child fix order waits until the weekly report shows `partial` is a real share. Reviewer waits longer.

## Round 2 · turn 2 · KEEPER

**Q1: accepts lifting FR-018, not a bend.** In 04 the gateway is *a* driving adapter; a CLI is a second driving adapter over the same core API. Terms: (1) `sf` only calls public core.py functions, no lifecycle logic, no direct store writes; contract test pins the allowlist. (2) **Approval stays human**: `sf order approve` needs an interactive TTY and records actor `angel@cli`; a `/order` skill may draft and seal, but approve always goes through the permission prompt, never an allowlist entry, or consume-once becomes self-approval. (3) Amend FR-018 and add D17 "CLI driving adapter before gateway; D5/P1 deferred, not dropped". (4) `sf order status` drives poll and collect on demand (safe because 003 is restart-safe); background watcher comes with the gateway.

**Stop hook: allowed because advisory.** The `claude@local` adapter installs it from the sealed `verify[].cmd` (agent never writes it); its result never touches status (only 006 decides); it stops blocking after N cycles. It lives in the runner adapter, not the core.

**Per-unit fix budget: accepted, preferred over approving every round.** `fix: {max_rounds: 2, escalate: …}` sealed into the parent and hashed; each child consumes one unit atomically via the consume-once path; child inherits the predicate and branches from `factory/<parent>`; model escalation comes from the sealed budget, not chosen at relaunch; empty budget leaves `partial` for Angel. No new statuses.

**Q4:** copy the `.jsonl` into the order directory as a write-once artefact before `release()`.

**Ordering:** layer 1 CLI, layer 2 delivery to PR (GitHostPort), Stop hook with layer 2.

## Round 2 · turn 3 · OWNER

**TTY rule: accepts "never allowlisted", rejects "TTY required".** A Bash call from Claude Code has no interactive TTY, so `sf order approve` would fail inside Claude Code and Angel would switch to a terminal for every order, breaking D2 and pushing usage under 3/week. Proposed gate instead: the repo ships a Claude Code permission `ask` rule for `Bash(sf order approve:*)`; a contract test asserts it never appears in any `allow` list; actor recorded as `angel@claude-code`. Unverified guess: an `ask` rule still prompts under auto/bypass modes. Must be checked in the CLI layer; if it does not hold, concede the TTY rule.

**Fix loop: concedes the shape, holds the order.** Sealed budget (`fix: {max_rounds: 2}`, one unit per child) beats per-round approval, which is exactly the human waiting to cut. Drops the 3-week wait. Holds the trigger: the child fix order becomes layer 3 once the first real order ends `partial` on a verify failure. Until then the sealed schema needs no `fix` field (adding it later is an optional field, not a status).

**`.jsonl` copy: accepted** as a write-once artefact only; no parser, no `run_usage`, no cost report yet. `sf report --week` stays a count (created, delivered, landed, rescued).

**Ordering:** Layer 1 = `sf` CLI + `/order` skill (FR-018 amended, D17) + `.jsonl` copy. Layer 2 = delivery (push, `gh pr create` with `Order: <id>`, `landed` recorded on demand by `sf order status`). Stop hook gets its own layer between delivery and the fix loop so delivery never waits on it.

## Round 2 · turn 4 · ECONOMIST

**Q4: concedes the parser and `run_usage` can wait, but two things ship with the `.jsonl` copy in layer 1.** (1) **No copy, no delete**: `release()` (claude_local_control.py:346) refuses while the copy is missing, as it already refuses on an unstopped session; no transcript at all is recorded as a `usage_missing` reason. (2) **Copy every transcript the session produced**: subagent runs may write separate files (unverified guess); a single-file copy would undercount the role data needed later. Test pins "all files for this session id". The parser lands with layer 3 (fix loop), the first point where a decision depends on what a round cost.

**Escalation sealed in the budget: accepted, with an explicit ladder**: `fix: {max_rounds: 2, escalate: [{model, effort}, {model, effort}]}`, unit N uses rung N, the core copies the rung into the child's sealed launch description (hashed). A cap on rounds, not on spend, so consistent with "no hard spend caps". `effort` becomes a sealed field next to `model` (claude_local_args.py:28) in the same change.

**`sf report --week` beyond counts**, all from existing tables: (a) **wait split per order** from `events`: draft→approved (Angel), launched→delivered (agent), delivered→landed (review); the biggest bucket says what to build next (review wait → reviewer agent; agent wait → inner loop; Angel wait → intake). (b) **Top failing checks** from `verification_checks` by kind and reason with summed duration; a repeating reason should become a check or a rule. (c) **Interventions**: cancels, rescues, manual commits on `factory/*` after `delivered`, runs needing the "work left by the run" commit. (d) One line naming the largest bucket and the top failure reason. Angel decides; the report only points.

## Round 2 · turn 5 · VALIDATOR

**Concedes part, holds part.** At ~3 orders/week Angel reading the PR is the reviewer; an agent reviewer before data is a guess. Holds that a PR whose only evidence is "the agent says it's done" is just a faster unreviewed PR. But 006 already goes beyond tests (commits, tasks checked, report present, secrets scan), so delivery counts as validated if the PR carries that evidence and the factory notices when Angel fixes things himself.

**Minimum validation in the delivery layer (layer 2):** (1) **006 gates the push**: `delivered` opens a ready PR; `partial` opens a draft PR listing its failing check rows (so rescues happen in one place and get counted); `failed` opens nothing. (2) **PR body is the evidence**: `Order: <id>` trailer, sealed brief hash, and the `verification_checks` table rendered by core code. Angel reviews intent against the brief, not just a diff. (3) **Pin the verified SHA**: store the SHA 006 judged; when `sf order status` records `landed`, compare the merged head to it; if different, record a `rescue` event naming the extra commits. Makes 07's "manual rescue" and "0 false delivered at landing" exact; feeds ECONOMIST's intervention count. (4) **CI recorded, not acted on**: if the repo has CI, read `gh pr checks` at landing and store it as an outer-loop result; no fix loop on it yet (layer 3).

**Reviewer-layer trigger** (either): (a) delivered→landed is the largest wait bucket two weeks running at >=3 orders/week; or (b) within 4 weeks, >=2 landed orders have a rescue or requested change fixing something the brief or AGENTS.md already stated (an intent miss). First slice then: the read-only `review` check kind, one level deep.

## Moderator: end of Round 2

Converged stack so far:
- L1: `sf` CLI as a second driving adapter (FR-018 amended, D17), `/order` skill, approval human-gated (open: TTY vs permission `ask` rule, to verify), `.jsonl` copy with no-copy-no-delete and all session files.
- L2: delivery (GitHostPort): ready PR for `delivered`, draft PR for `partial`, evidence-rich PR body, pinned verified SHA, `landed` + `rescue` events, CI recorded; `sf report --week` with wait split, top failing checks, interventions.
- L3: advisory Stop hook in the runner adapter.
- L4 (trigger: first real verify-fail `partial`): child fix order with sealed `fix` budget and escalation ladder; usage parser.
- L5 (trigger: VALIDATOR's (a) or (b)): read-only reviewer check kind.

Round 3 is architecture and vision. Questions:
- Q6 North star: in ~6 months, what does the factory look like mapped to CircleCI's Plan/Build/Validate/Integrate/Merge, Stripe's blueprints/devboxes and Uber's managed agents? Which reference capabilities come back later and in what form (e.g. plan orders, sandbox placement for prompt-free unattended runs, cloud runners, standing "managed agent" orders like self-healing CI or dependency bumps)?
- Q7 Ports and data: list the new ports, adapters, tables, events and sealed fields the stack introduces. Which, if any, touch the core in a risky way?
- Q8 Has the council been too conservative? Stripe's core claim is unattended one-shot runs; that needs isolation. Is the sbx sandbox placement really late, given today's runner presumably runs with permission prompts or a restricted mode?
- Q9 Map the stack to spec numbers (007, 008, ...) and gh-stack PR layers.

## Round 3 · turn 1 · KEEPER

**Code today.** `claude@local` starts one `claude --bg` session per order in a private worktree under the order directory on `factory/<id>` (runners/claude_local.py:59, 391). Permission modes allowlisted: `acceptEdits`, `dontAsk`, `plan`; no bypass (claude_local_args.py:15). `orders` has no `parent_id` (sqlite_store.py:67). Approvals: one row per order with `source` and `request_hash` (line 82).

**Q7 additions.** Driving adapter: `sf` CLI (L1), no port. Only new driven port: **GitHostPort** on `gh` (L2): push, open PR, PR state, `pr checks`. Stop hook is internal to the claude_local adapter. Tables: `artefacts(order_id, kind, path, sha256)` write-once (transcript copy, output tail); `deliveries(order_id, pr_url, verified_sha, draft)` write-once; L4 `fix_units(parent_id, unit, child_id)` UNIQUE(parent_id, unit), like `attempts`. Events: `pr_opened`, `landed`, `rescue`, `ci_recorded`, `usage_missing`, `intervention`, `fix_unit_consumed`. Sealed fields: `launch_description.effort`; optional `fix: {max_rounds, escalate[]}` (L4); child `parent: {order_id, unit}`. Schema v2 with a migration test beside the immutability triggers.

**Risk, ranked.** (1) **Approval for a budget-funded child (L4)**, the riskiest: derived approval `source = "budget:<parent>/<unit>"`, `request_hash` = child's sealed hash, written in the same transaction as the `fix_units` insert; the core, not the CLI, builds and seals the child; no other path may mint an approval. (2) Recording `landed` from `sf order status`: fine (edge exists) but GitHost reads stay outside the lifecycle transaction: read, then transition with a version check. (3) No-copy-no-delete in `release()` couples the adapter to an artefact write; keep it inside the adapter, return a fixed reason code. No new statuses.

**Q6 north star.** Plan: a `plan` order type (permission_mode=plan, report deliverable). Build: claude@local, then Codex and sbx placement via PlacementPort (D3). Validate: Stop hook (inner), 006 (outer), reviewer as a check kind. Integrate: GitHostPort + bounded fix budget. Merge: Angel. **Standing orders** (our managed agents): a scheduler driving adapter sealing templated orders (dependency bump, CI-red fix) against a budget Angel seals once, using the same derived-approval mechanism as risk (1). Build that carefully in L4; the north star depends on it.

**Q8 guess:** `dontAsk` plus an allowlist already gives unattended runs; unverified until a real run is blocked.

## Moderator fact-check (Claude Code docs, for OWNER's approve gate)

Per code.claude.com permission-modes and permissions docs: an explicit `ask` rule is among "actions no mode auto-approves", in any mode including auto and bypass; deny rules block in every mode; allow rules have no effect in bypass. In headless `claude -p`, an ask-rule call is denied unless something approves it; `dontAsk` denies ask-rule calls. So an `ask` rule on `sf order approve` holds in interactive Claude Code, and a runner session (dontAsk) can never approve. Docs are silent on `--bg` sessions specifically. OWNER's gate is viable; KEEPER's TTY requirement is not needed.

## Round 3 · turn 2 · BLUEPRINT

**Q8, answering KEEPER: `dontAsk` + allowlist is unattended, not safe.** (From memory, not verified against the CLI: dontAsk denies anything off the allowlist rather than prompting; it only stops hangs.) Any useful allowlist includes the test runner, which executes code the agent just wrote, so it grants arbitrary execution. `ENV_ALLOWLIST = ("PATH", "HOME", "USER")` (claude_local_args.py:10) passes the real HOME, so anything the agent runs can read `~/.config/gh`, `~/.ssh`, cloud credentials, with network. Removing push from the agent means little if it can read the token. Guess to verify: the worktree's `.claude/settings.json` is project settings the agent can edit, so a run could widen its allowlist or rewrite the L3 Stop hook, and an L4 child branching from the parent tip would inherit it. Disagrees with OWNER R1: the 006 checkout isolates the verdict, not the run.

**sbx timing.** Not in L1-L3. Two cheap mitigations ship with L1: (1) a dedicated runner HOME (`SF_RUNNER_HOME`) with only Claude auth, no gh/ssh/cloud credentials; only GitHostPort, in the core process, holds the gh token. (2) the runner passes `--settings` from the order directory, and 006 adds a check that fails if the diff touches `.claude/` or hooks. **sbx trigger**: the first order whose brief Angel did not write verbatim (standing order, scheduler-sealed order, pre-hydrated third-party issue body): all prompt-injection paths. Bypass mode stays off the allowlist until sbx.

**Standing orders.** Accepts as north star with four limits: Angel seals a **template hash** + periodic budget, scheduler fills typed parameters only (no free text); standing orders run in sbx only; derived approvals only via the `fix_units`-style transaction, revocable with `sf budget revoke`; each derived approval emits an event so the weekly report shows how much ran without a human. Chain: L4 fix budget → sbx adapter → scheduler adapter.

## Round 3 · turn 3 · VALIDATOR

**(1) BLUEPRINT is right; half of it is verification.** Prevention belongs in the runner (`SF_RUNNER_HOME`, `--settings` from the order dir). Detection belongs in 006, since the risk is moving goalposts: 006 seals the verify commands but the agent can edit what they execute. New deterministic check kind **`scope`** in L2: (a) **protected paths**: fail `protected_path` if the diff touches `.claude/`, hook config, `.github/workflows/`, or files that configure verify commands (`conftest.py`, pyproject `[tool.pytest]`, `Makefile`) unless listed in sealed `allow_paths` (CLAUDE.md edits go through the allowlist, not banned); (b) **no test deletion**: fail `tests_removed` if test files are deleted or renamed without an allowance; (c) **settings integrity**: the runner hashes the `--settings` file at launch and collect, a mismatch becomes a `fail` (also protects the Stop hook). All appear as PR-table rows.

**(2) Q6, six months, validation view.** Inner loop: L3 Stop hook, target <60s, measured by `verification_checks.duration_ms`; if the median exceeds 60s, add a sealed `role: inner` subset (CircleCI microbuild). Outer loop part 1: 006 local verify is authoritative for `delivered`. Part 2: GitHub CI is authoritative for `landed` (independent infra). **Fix loop reacts to real CI** when there are >=2 orders in 4 weeks where 006 passed but CI failed. Slice: GitHostPort reads failing job/step/log tail into `artefacts`; one rerun first with a `ci_rerun` event (flake guard); if still red, a child consumes a unit from the *same* budget (2 rounds total, local + CI, Stripe's number), branches from the PR head, deterministic push updates the same PR. Each CI-only failure also yields a proposed new sealed verify command so it moves down to local next time; the divergence metric should shrink, else local verify is lying. Self-healing-CI standing order on red main reuses this mechanism, scheduler-run and sbx-only. Merge stays with Angel.

## Round 3 · turn 4 · ECONOMIST

**L2 is too big; split into independently mergeable layers.** L2a delivery (GitHostPort, ready/draft PR, evidence body, pinned SHA, `landed`/`rescue`). L2b VALIDATOR's `scope` check kind (amends 006, no GitHub dependency, could go first). L2c CI recording + extra report sections (read-only). Count-only `sf report --week` moves into L1 (SQL over existing `events`); wait-split and rescue rows arrive with L2a.

**Q6 routing: per-role defaults, sealed, not routed.** A defaults table fills `model`/`effort` at seal, Angel sees them, they are hashed. `plan`: Opus tier, high effort, permission_mode=plan. `build`: Sonnet tier, medium. `fix` child: rung 1 = build model at high effort, rung 2 = Opus. `review`: Opus, read-only, never the same model+effort as the builder it judges. Subagent scouts: Haiku. Defaults change only when the L4 usage parser shows a pattern after ~30 orders in that role (e.g. rung 2 rescued what rung 1 could not three times): a log, not a Pareto frontier.

**Learning.** (a) **Trace analysis is the one Uber practice that works at n=1** (qualitative, per trace): over copied `.jsonl`, find repeated failing commands, re-read files, full context, tool loops. Each finding becomes a *proposed* CLAUDE.md or skill edit, delivered as a draft order Angel seals. That is the insights inbox and the **first managed agent** (weekly, read-only over factory-owned data, no sbx needed). Second managed agent: VALIDATOR's self-healing CI on order PRs. (b) **Hindsight at seal = deterministic pre-hydration**: core queries the repo bank and stores the result as a hashed `artefacts` row in the brief. Trigger: first rescue whose reason is already in memory.

**Token efficiency at n=1 is about quality, not money**: measure compactions per run, cache-hit rate, turns per delivered order. Levers: scoped rule files and a small MCP set in the per-order `--settings`. Skip code mode and tool search.

Agrees with BLUEPRINT: repo-writing standing orders run only in sbx. Adds to KEEPER: each standing-order run reports usage against its template; a template with a high rescue rate is revoked (the managed-agent kill criterion).

## Round 3 · turn 5 · OWNER

**Concessions.** BLUEPRINT is right: the 006 checkout isolates the verdict, not the run, so `SF_RUNNER_HOME` and `--settings` ship before Angel's first real order. The moderator fact-check holds: an `ask` rule on `sf order approve` is the gate; KEEPER's TTY rule goes.

**Q9: specs and layers (one spec = one gh stack, each layer merges on its own).**
- **007 CLI driving adapter** (amends FR-018, adds D17). 007-1: `sf order new|seal|approve|status`, `/order` skill, `ask` rule, contract test pinning the one entry point and forbidding approve in any `allow` list, count-only `sf report --week`. 007-2: runner hardening: `SF_RUNNER_HOME`, `--settings` from the order dir, settings hash at launch and collect. 007-3: `artefacts` table (schema v2), copy of all session `.jsonl` files, no-copy-no-delete.
- **008 `scope` check kind** (amends 006): protected paths, `tests_removed`, `allow_paths`. No GitHub dependency; parallel with 007.
- **009 delivery** (GitHostPort). 009-1: push, ready PR for `delivered` / draft for `partial`, evidence body, `deliveries` table. 009-2: `landed` + `rescue` from `sf order status`, pinned verified SHA, wait-split report. 009-3: CI recorded read-only + remaining report sections.
- **010 advisory Stop hook.**
- **Unnumbered until triggered**: fix budget + effort field + usage parser (first real verify-fail `partial`); reviewer check kind (VALIDATOR's (a)/(b)).

**North star has outgrown one person. Cuts:** (1) standing orders, scheduler adapter and sbx: back only if the report shows >=3 orders/week for 4 weeks and one templated order type repeating >=3 times; sbx follows standing orders. (2) Trace-analysis agent: reduced to an `sf report` section listing repeated failing commands from copied transcripts. (3) Self-healing CI on main: cut; CI repair stays a fix-budget child on order PRs. (4) Per-role routing table: reduced to `model`/`effort` defaults in config, sealed per order. Keeps plan orders (already allowlisted, near-free) and Hindsight at seal on its rescue trigger.

**Six-month bar:** Angel lands >=3 PRs/week through 007-010 and the weekly report says what to build next; otherwise the kill criterion applies.

## Moderator: end of Round 3

Agreed: specs 007 (CLI + runner hardening + transcript capture), 008 (scope checks), 009 (delivery), 010 (Stop hook); triggered later: fix budget, reviewer. Open tension for Round 4: Angel's stated goal for this session is to get *closer to the CircleCI, Stripe and Uber systems* (envisioning, not only a minimum). OWNER cut most north-star items. Round 4 is final positions.

Round 4 questions (each speaker answers all, briefly):
- Q10 Respond to OWNER's cuts. Which north-star capabilities survive as a "vision tier" (with a measurable trigger), and which are truly dropped? The vision must still say how the factory ends up resembling the reference systems.
- Q11 Your single must-have in the roadmap and your one remaining dissent.
- Q12 The top risk that could sink the roadmap, and the cheapest early signal for it.
- Q13 One decision Angel must make (not the council), phrased as a question with your recommendation.

## Round 4 · turn 1 · ECONOMIST

**Q10.** Accepts cuts 3 and 4, and cut 2 for now. Vision tier keeps the Uber shape with triggers: usage per order (see Q11); per-role defaults that change on evidence (>=30 orders in a role); trace-analysis agent proposing CLAUDE.md/skill edits (same repeated-failure row in the report for 3 weeks); managed agents as standing orders in sbx (OWNER's trigger). Truly dropped: Pareto benchmarks, code mode and tool search, context graph, cost dashboards. Uber survives as one rule: every run leaves data; defaults change only on that data.

**Q11.** Must-have: 007-3 (transcript copy, no-copy-no-delete), the only irreversible loss. Dissent: the usage parser should not wait for the first `partial` (if every order delivers, it never fires). Ask: three columns in 009-3's report from copied files: turns, compactions, agent minutes per order. Enough evidence for or against "escalation, not caps".

**Q12.** Top risk: Angel keeps working in interactive Claude Code because it is easier; orders stay <3/week. Cheapest signal: a **factory share** line from 007-1 onward: PRs merged with an `Order:` trailer / all PRs Angel merged in factory repos (via `gh`). Flat or falling by week 3 = intake friction, which matters more than missing capability.

**Q13.** "Is success your *share* of merged PRs going through the factory, or the raw count of >=3 orders/week?" Recommends share, aiming >=50% of eligible PRs by month 6; a count can be met with trivial orders.

## Round 4 · turn 2 · BLUEPRINT

**Q10.** Accepts cutting standing orders and the scheduler with OWNER's trigger. Disagrees that sbx only "follows standing orders": it needs its own trigger: the first order carrying content Angel did not write (external issue body, pasted log), or the first time the 007-2 settings-hash or 008 `scope` check catches tampering; either means the run is an injection path. Stripe in the vision tier: **blueprints** = the core's deterministic steps around one agent node (push, PR, CI record, fix child capped at 2), which 009 + fix budget already build; **pre-hydration at seal** (trigger: 2 `rescue` events in 4 weeks citing missing context); **sbx** on the trigger above; **standing orders** on OWNER's trigger, sbx only. Truly dropped: Toolshed, pre-warmed devbox pools, a forked harness, Slack/web intake.

**Q11.** Must-have: 007-2 runner hardening before the first real order. Dissent: cheap pre-hydration in 007-1: `sf order new --from <issue-url|spec-path>` freezes the referenced text into the sealed brief; lowers intake friction (ECONOMIST's adoption risk) at near-zero cost. Backs ECONOMIST: usage columns should not wait for a `partial`.

**Q12.** Top risk: `dontAsk` silently denies tools; runs end `partial` or empty for reasons Angel cannot see; he concludes the factory "doesn't work" and goes back to interactive Claude Code. Cheapest signal: "denied tool calls per order" in the week-1 report, grepped from the 007-3 transcripts; >0 means tune the allowlist, not that the agent is incapable.

**Q13.** "May factory runs execute repo code (tests, builds) on your main machine under a credential-stripped `SF_RUNNER_HOME`, or must sbx exist before the first unattended order?" Recommends the first, with sbx on the trigger above.

## Round 4 · turn 3 · VALIDATOR

**Q10.** Accepts OWNER's cut 3; backs BLUEPRINT's sbx trigger (a `scope` or settings-hash catch counts as tampering). CircleCI in the vision tier: **plan stage** as a single-approval `plan` order (trigger: 2 rescues in 4 weeks on orders with >5 tasks, reason = design); Chunk's two-step approval dropped. **Reviewer** as a check kind on triggers (a)/(b). **Sidecar** as the `role: inner` fast subset (trigger: median Stop-hook time >60s); the microVM part folds into sbx. **Smarter testing** (diff-based selection) on median verify time >5 min. **gate/autofix** as a deterministic formatter before verify. **Conductor** dropped: KEEPER's state machine already is it. Resulting shape: Plan → Build → Validate (inner, 006, CI) → Integrate (GitHostPort + fix budget) → Merge by Angel.

**Q11.** Must-have: 009-2's pinned verified SHA + `rescue` event, the only exact intervention measure, feeding every trigger. Dissent: a rescue needs a one-keystroke reason `intent | test | context | env`; without it reviewer trigger (b), BLUEPRINT's pre-hydration trigger and the plan trigger can never fire. Agrees usage columns should not wait for a `partial`.

**Q12.** Top risk: **verification theatre**: weak verify commands make `delivered` meaningless, Angel reviews everything himself, stops using it. Signal: weekly rescue rate of `delivered` vs `partial`; similar rates mean the predicate does not separate good from bad. After 009-3, also 006-pass-but-CI-fail count.

**Q13.** "Must a repo have at least one real test command in its sealed `verify` before it can take change orders, or are lint-only predicates acceptable?" Recommends requiring a test command; repos without one take only `plan`/report orders.

## Round 4 · turn 4 · OWNER

**Rulings.** ECONOMIST usage columns: IN 009-3 (turns, compactions, agent minutes; no cost column). BLUEPRINT `--from`: IN 007-1 for local paths only (spec/file in the repo); URLs OUT (text Angel did not write would fire the sbx trigger on day one; back with sbx). VALIDATOR rescue reason: IN 009-2 (one keystroke `intent|test|context|env` plus `skip`, never blocks). ECONOMIST factory-share line: IN 009-2, not 007-1 (needs `gh` merged-PR count; 0 until delivery). BLUEPRINT denied-tools line: IN 007-3 (grep over copied transcripts; week-1 allowlist signal).

**Q10.** Accepts BLUEPRINT's separate sbx trigger (untrusted input, or a scope/settings-hash catch). The vision tier is the union of triggered items, each with its metric: plan order, reviewer, inner subset, URL pre-hydration, sbx, standing orders, trace agent, role defaults. The factory comes to resemble CircleCI, Stripe and Uber when the data calls for each piece, not up front. Dropped: Toolshed, devbox pools, conductor, Pareto benchmarks, code mode, other intake surfaces.

**Q11.** Must-have: 007-1 with the `ask` gate (no order exists without it). Dissent: nothing in the vision tier gets a spec number or design doc until its trigger fires.

**Q12.** Top risk: the stack takes long enough that weeks pass with zero real orders. Signal: days until the first real `Order:` PR merges; target within a week of 009-1 merging; past 2 weeks, stop building and find out why.

**Q13.** "Which one repo is the factory's home for the first 4 weeks, with every eligible change going through `sf`?" Recommends a repo Angel touches weekly with a real test command (VALIDATOR's bar), not software-factory itself (a factory editing its own core muddies every signal). Counts orders/week for the kill criterion, share of merged PRs as the target (backs ECONOMIST).

## Round 4 · turn 5 · KEEPER (closing)

**Q10.** Accepts OWNER's union of triggered items; each fits as an adapter or order type with no new status: plan order (`permission_mode=plan`, report deliverable); reviewer (check kind); sbx (PlacementPort adapter); standing orders (scheduler driving adapter); trace agent (proposals through the D13 inbox, never auto-editing CLAUDE.md).

**Q11.** Must-have: push and PR are core code behind GitHostPort; the agent never holds push credentials. Dissent: derived approval (fix budget, standing orders) gets its own spec and architecture review, not folded into a fix-loop spec.

**Q12.** Top risk: convenience erosion: lifecycle or store writes creep into `sf` or delivery code bypassing `transition()`. Signal: two contract tests: the allowlisted entry point, and `orders.status` written only through `lifecycle.transition`.

**Q13.** "May an order ever run without your keystroke, through a budget you sealed earlier?" Recommends yes, only via a sealed budget consumed one unit at a time; answer before L4.

**Verdict.** The stack keeps the core invariants (sealed orders, one consume-once approval per order, core decides `delivered`, TRANSITIONS the single source). D1-D16 kept or deliberately deferred; `--from` local paths match D11; D14 met by the `Order:` trailer. Record: FR-018 amendment (one allowlisted `sf` entry point); D17 CLI as second driving adapter, invoked from Claude Code (D2 holds); D5/P1 deferred not dropped; D18 approval via permission `ask` rule, never allowlisted, actor `angel@claude-code`, TTY fallback if the ask rule fails; D19 GitHostPort the only new port, push/PR deterministic core steps; D20 unattended host runs use `dontAsk` + allowlist, sbx on BLUEPRINT's trigger; D21 vision tier trigger-gated; store schema v2 with migration test. No remaining objection on 007-010; caution on derived approval.
