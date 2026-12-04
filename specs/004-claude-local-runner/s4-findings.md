# S4 findings: what the local Claude Code CLI exposes

Status: **round 1 of the live spike done** (Angel's Mac, macOS, 2026-12-03); round 2 pending (see the end of this file). Rows marked `[verified: help]` come from `claude --help` and the subcommands'
`--help` on CLI 2.1.336 (Linux cloud container, 2026-12-04). Rows marked `[verified: run]` come from a
command that was actually run. Everything else is `[unverified]` until task T001 runs the live spike
on Angel's machine. Per spec User Story 1 scenario 3 and SC-006, no `[unverified]` row may be relied
on by the plan without a stated fallback; the plan's "S4 decision rules" name each fallback.

CLI under test: `claude --version` printed `2.1.336 (Claude Code)` `[verified: run]`.

## Starting a session

| Question | Answer | Status |
|---|---|---|
| Caller-chosen session id | `--session-id <uuid>` "Use a specific session ID for the conversation (must be a valid UUID)" | [verified: help] |
| Caller-chosen name | `-n, --name <name>` display name; "part of the session name works in place of the id" for `attach`/`logs` | [verified: help] |
| Background start | `--bg, --background`: "Start the session in the background and return immediately. Prints the id that `claude attach`, `logs`, `stop` and `rm` take" | [verified: help] |
| Is the id `--bg` prints the one given to `--session-id`? | | [unverified] |
| Does `--bg` accept a prompt and run unattended to completion? | | [unverified] |
| Headless one-shot | `-p, --print`, `--output-format json`, `--no-session-persistence` (print only) | [verified: help] |
| Model | `--model <model>` | [verified: help] |
| Permission mode | `--permission-mode` choices: `acceptEdits`, `auto`, `bypassPermissions`, `manual`, `dontAsk`, `plan`; `--permission-prompts none` denies anything that would prompt (print only) | [verified: help] |
| Spend cap | `--max-budget-usd <amount>`, help says "(only works with --print)" | [verified: help] |
| Does the cap apply to a `--bg` session? | help implies **no** | [unverified] |
| Settings isolation | `--setting-sources <user,project,local>`, `--settings`, `--strict-mcp-config`, `--bare` (skips hooks, CLAUDE.md discovery, keychain reads; "Anthropic auth is strictly ANTHROPIC_API_KEY or apiKeyHelper") | [verified: help] |
| Which settings, hooks and MCP config a `-p`/`--bg` session inherits from the checkout | | [unverified] |

## Finding a session again

| Question | Answer | Status |
|---|---|---|
| Listing | `claude agents --json` prints active sessions (interactive and background) as a JSON array; `--all` adds completed background sessions; `--cwd <path>` filters | [verified: help] |
| Keys per entry | `pid`, `cwd`, `kind`, `startedAt`, `sessionId`, `name`, `status` (observed on this session's own interactive entry: `kind: "interactive"`, `status: "busy"`) | [verified: run] |
| Is a `-p` session listed? | | [unverified] |
| Are finished, stopped and post-reboot sessions kept in `--all`, and for how long? | | [unverified] |
| Same id started twice | | [unverified] |

## Stopping and cleaning up

| Question | Answer | Status |
|---|---|---|
| Stop | `claude stop <id>`: "Its conversation is kept; resume it later with `claude attach <id>`" | [verified: help] |
| Remove | `claude rm <id>`: "removes a background session from the list and deletes its worktree"; works on already-exited sessions | [verified: help] |
| Output | `claude logs <id\|name>` prints recent terminal output (never used by the runner: constitution V) | [verified: help] |
| `--bg` and worktrees | `-w, --worktree [name]` makes the CLI create its own worktree; `claude rm` deletes "its worktree". The runner does **not** use `-w`: it creates the worktree itself to control the base SHA and branch name. Whether `rm` touches a worktree the CLI did not create | [unverified] |

## Spend reporting

Where a session's spend is reported (`--output-format json` result? `claude agents --json`? the
transcript?): [unverified]. FR-014 and SC-005 need it; T001 answers it.


## Round 1 results (live, CLI 2.1.336 on macOS arm64, login method `claude.ai`)

Spike script: `s4-spike.sh` (project files). Every row below is `[verified: run]`.

| # | Observation | Consequence for the plan |
|---|---|---|
| 1 | `claude -p --output-format json` reports spend in `total_cost_usd` and per-model `modelUsage[...].costUSD`; `terminal_reason: budget_exhausted`, `subtype: error_max_budget_usd`, `is_error: true`, `errors: ["Reached maximum budget ($0.05)"]` | Spend source for print mode is known. |
| 2 | A single trivial turn cost **$0.1227** (about 42k cache tokens of fixed context), so a $0.05 cap stopped the call at the first turn. The cap is checked after a call, so it can be overshot by one turn. | Caps below roughly $0.15 are useless; the acceptance default of 100 cents is above one turn but not by much. The ceiling check is advisory, not a hard stop. |
| 3 | `--model haiku` produced `modelUsage` for `claude-sonnet-5-5` | The alias did not give haiku. Round 2 checks a full model id; the runner must verify the sealed model is what ran (spec US2 scenario 3). |
| 4 | A `-p` run with `--session-id` and `-n` did **not** appear in `claude agents --json --all`; only interactive sessions are listed | Print mode has no verifiable post-start lookup source: **print mode is disallowed** (R1 rule). |
| 5 | `claude --bg` in a fresh git repo fails: `Workspace not trusted. Run claude in <dir> once and accept the trust prompt, then retry.` (exit not recorded) | **New blocker.** Every order's worktree is a new directory. See "Trust" below. |
| 6 | `claude agents --json --all` entry keys: `pid, cwd, kind, startedAt, sessionId, name, status` | Listing parser keys confirmed. |
| 7 | `--setting-sources ""` together with `--strict-mcp-config` ran and answered `ok` | The flags are accepted. That they exclude user hooks, allow rules and the settings `env` block is **not yet shown**. |
| 8 | `-- <brief starting with --permission-mode=bypassPermissions ...>` was accepted as the prompt (the run reached the budget error, not an option error) | `--` works as the separator in `-p`; its effect on `--bg` and on the permission mode is not yet shown. |
| 9 | `claude stop <id>` and `claude rm <id>` on an id that was never started: `No session matching ...` | Their behaviour on a real session is not yet shown. |
| 10 | `claude auth status` reports `authMethod: claude.ai` (OAuth), not an API key | `ANTHROPIC_API_KEY` stays out of the allowlist; the login is stored by the OS (macOS Keychain). Whether a stripped environment still logs in is not yet shown. |

### Trust (blocker from row 5)

`--bg` refuses to start in a directory the operator has not trusted. The runner cannot answer the
prompt, and writing the trust flag into the operator's `~/.claude.json` is a change to their state
that the factory should not make silently. Candidate resolutions, to be checked in round 2:

1. Angel trusts the factory root (`~/.software-factory/runners`) once, by running `claude` there and
   accepting; if trust is inherited by child directories, every order's worktree is covered. The
   runner checks for the trust failure and refuses with the `workspace_not_trusted` stage word.
2. Worktrees of an already-trusted repository are trusted (Angel's own `.claude/worktrees/*` sessions
   suggest it); then the factory root could live inside the trusted repo. Rejected for 004: it puts
   factory state in the repository.
3. Pre-write the trust flag: rejected unless 1 fails.

### Still `[unverified]` after round 1 (round 2 script)

`--bg` prompt unattended; `--bg` and the cap; same-id twice; retention in `--all`; stop and rm on a
real session; whether `rm` touches a runner-made worktree; trust inheritance; haiku alias; env-allowlist
login on macOS; settings exclusion effect.
