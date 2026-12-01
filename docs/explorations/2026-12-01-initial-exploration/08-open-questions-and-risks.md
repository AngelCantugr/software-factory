# 08. Open questions and risks

## Open questions

Q1. What does OAuth protect? (Angel decided to keep it, D5; the purpose is not settled.)

With Ampersand gone, the work plugin's OAuth (a client logging into a remote service) has no
counterpart. In the new shape the gateway is a long-running HTTP service on the loopback interface,
which any local process can call. Candidate purposes, not mutually exclusive:

- a. Close the side door. Only a client holding a token can call `dispatch`; if the model's shell
  cannot read Claude Code's stored token, a `curl` from Bash cannot dispatch, and the prompted MCP
  call becomes the only path through the factory. Depends on where Claude Code keeps MCP OAuth
  tokens and whether sandboxed Bash can read them [unverified].
- b. Scoped tokens for runners. A sandboxed or cloud runner gets a narrow, order-scoped token (for
  example "report insights and status for order X") to call back into the gateway, instead of the
  factory pulling everything after the fact. Depends on reachability from sandboxes (Docker's MCP
  gateway) and from the cloud [unverified].
- c. Multiple surfaces. Later driving adapters (GitHub, TickTick, the vault, the work proof of
  concept with the OMG gateway) authenticate as distinct clients with distinct scopes, which is
  the "AI governance" story.
- d. Credential custody. The gateway holds runner credentials so sessions never do (the token
  gateway pattern from Angel's notes).

Also open: is the gateway its own authorization server, or does it delegate (for example to GitHub
OAuth)? Lesson 2 in 02 applies: do one live OAuth round trip with Claude Code before building around
it.

Q2. How is the gateway run and kept alive (launchd agent, `task up`, something else), and what
happens to running orders when it restarts? Recovery must resolve `launching` orders by lookup.

Q3. Store location and backup. Proposed per-user (P2); confirm, and decide whether the vault gets a
read-only mirror of the registry and how often.

Q4. Language and dependencies. Python by default; MCP SDK or hand-written JSON-RPC; which OAuth
library. The repo allows dependencies, but the work plugin's lockfile pinned a corporate mirror;
pin public indexes only.

Q5. Sandbox lifecycle. One sandbox per order, or a daily sandbox with one clone per order? Who
cleans up, and how is guest-only work preserved before removal?

Q6. The deliverable predicate for each work type, and where verify commands run for each placement.

Q7. Brief template per work type, and how much of the work plugin's worker skills (issue work, SDD
slice, unattended delivery) becomes template text.

Q8. Does the factory replace `engineering-core:implement-issue --mode background`, `recon:handoff`
and the agent-results inbox in the marketplace? If yes, their pending deletions become a
substitution.

Q9. Should the vault notes (`Factory/README.md`, `Factory/decisions.md`) be amended to record D6,
D10 and P2? Not done; Angel's call.

## Risks

| # | Risk | Why it matters | Mitigation |
|---|---|---|---|
| R1 | Thin demand. Two earlier dispatch-plus-inbox tools in this marketplace went unused. | The factory becomes the third. | The kill criterion in 07; attach the factory to launches Angel already makes; measure weekly. |
| R2 | Environment defense outgrows the product, as in the work plugin (4.7k of 10.9k lines). | The gateway, OAuth, sandboxes and cloud runners each invite defensive code. | One runner end to end first; each phase gets a design; gates are tests, not prose. |
| R3 | The permission prompt on `dispatch` does not fire in auto mode, or the MCP tool name rule does not match. | The governance story rests on it. | Spike S1. |
| R4 | OAuth is built before its purpose is clear (Q1) or before a live round trip works. | Repeats the work plugin's lesson 2. | Spike S2; decide Q1 first. |
| R5 | A model with Bash bypasses the factory and launches a runner directly. | No local mechanism prevents it on a single-user machine. | State the guarantee honestly (04); Q1 option a narrows the HTTP side door. |
| R6 | Local runners run with full user permissions; a worktree is not a sandbox. | An unattended run can touch anything Angel can. | Prefer sandbox placement for unattended work; spike S4 on what `--bg` and `-p` honour. |
| R7 | Memory poisoning through insights. | Bad memories flow into future briefs and cannot be deleted. | Staging, manual inbox, recalled memories shown at approval (06). |
| R8 | Cloud runners cannot be observed except through GitHub. | Status is coarse; cancel may not exist. | Deliverable-first observation; spike S5. |
| R9 | Name collision with the work plugin `software-factory`. | Notes, memories and the shared `personal` Hindsight bank can mix the two. | Say "personal factory" vs "work plugin" in notes; tag memories with the repo bank, not `personal`, where possible. |
| R10 | Cost runaway in unattended or cloud runs. | No per-order budget yet. | Record cost per order from the start; check budget caps per runner (S4). |

## Spikes (cheapest experiment per risk)

Each spike records its result as a checked-in file, not prose (02, do not repeat 3).

| # | Question | Experiment |
|---|---|---|
| S1 | Does an `ask` rule on a plugin MCP tool prompt in manual and auto mode? Is the HTTP server reachable and able to create worktrees and launch `claude` outside the Bash sandbox? | A throwaway plugin with a one-tool server that creates a worktree and writes a file; try manual, auto and bypass modes. 1-2 hours. |
| S2 | Can Claude Code complete an OAuth flow against a local MCP server, and where does it store the token (Q1a)? | A minimal local authorization server plus MCP server; connect, inspect storage, try a `curl` from sandboxed Bash. |
| S3 | Does the deliverable predicate catch the false-done case? | Replay it on a toy repo: a failing-test-only commit must give `partial`; failing test plus fix must give `delivered`. 1 hour. |
| S4 | What do `claude --bg` and `claude -p` expose for status, permission mode and budget? | Launch a trivial background session, read `claude agents --json` keys, stop it; check budget flags. 30 minutes. |
| S5 | What can the Claude cloud and Codex cloud interfaces report and cancel? | Submit one trivial task to each; record the handle, status and cancel surface. |
| S6 | Can a runner inside `claude-daily` clone at a SHA, run headless, push a branch, and (optionally) reach a host MCP server through Docker's MCP gateway? | `sbx exec` a scripted run end to end. |
