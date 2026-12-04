# S4 findings: what the local Claude Code CLI exposes

Status: **partial**. Rows marked `[verified: help]` come from `claude --help` and the subcommands'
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
