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


## Round 2 results (live, same Mac)

All `[verified: run]`.

| # | Observation | Consequence |
|---|---|---|
| 11 | `--bg` in a git repo **inside** a folder whose trust was accepted (plain folder, not a repo) still failed: `Workspace not trusted ... <child>` (assuming the prompt was accepted; the script cannot check) | Trusting the factory root does **not** cover its children. Trust appears to be per repository or directory, not inherited. |
| 12 | `--model claude-haiku-5-5` ran `claude-haiku-5-5` (`modelUsage` key matches) at **$0.0064** per trivial turn; the alias `haiku` ran Sonnet 5.5 | The runner passes the sealed model verbatim and the sealed value must be a full model id; aliases are not allowed. The acceptance test can assert the `modelUsage` key equals the sealed model. |
| 13 | `env -i PATH=... HOME=...` (nothing else) gave `Not logged in` (`api_error: no_credential`) in 75 ms | **The login lives outside the config directory (macOS Keychain) and a PATH+HOME-only environment cannot reach it.** The allowlist needs more variables; round 3 finds the minimal set. |
| 14 | `-- --permission-mode=bypassPermissions Reply ...` in plan mode: completed, `permission_denials: []`, answered `ok` | `--` makes the brief a positional prompt; no option error. |
| 15 | `--setting-sources "" --strict-mcp-config`: a project `.claude/settings.json` `env` block (`S4_CANARY=leaked`) did **not** reach the session. Without the flags it did (`canary=leaked`) | Settings isolation works for the `env` block and the flags are confirmed. |
| 16 | A cap of $0.50 on a $0.0064 turn completed normally (`terminal_reason: completed`) | Caps of a few tens of cents are workable with haiku. The earlier $0.12 turn was Sonnet. |
| 17 | `stop`, `rm`, `logs`, same-id, `--bg` cap: no session ever started | Still `[unverified]`; blocked behind trust. |

### Open after round 2

1. **Trust.** Does a `git worktree` of an already-trusted repository (placed outside the repo) start with
   `--bg`? If yes, the prerequisite is "the sealed repo is one Angel has already trusted in Claude Code",
   and the runner refuses with `workspace_not_trusted` otherwise. If no, `claude@local` cannot start
   `--bg` unattended and this spec must be reconsidered.
2. **Allowlist.** Which variables beyond `PATH` and `HOME` make the Keychain login work.
3. The rows in 17.


## Round 3 results (live, same Mac; the pasted log stops inside step 5)

All `[verified: run]` unless marked.

| # | Observation | Consequence |
|---|---|---|
| 18 | `git worktree add -b factory/spike <root>/wt HEAD` of a repo Angel had trusted, placed **outside** the repo, then `claude --bg` there: **started** (`backgrounded · 6e76eb0d · factory/spike-bg`) | **Trust resolved by a prerequisite**: the sealed repo must be one Angel has already trusted in Claude Code; a worktree of it inherits that. The runner cannot and does not grant trust. If the repo is not trusted, `--bg` fails with a `Workspace not trusted` message; the runner treats any `--bg` failure as `cli_exit_nonzero` (it never reads the text). |
| 19 | `--bg` **ignores `--session-id`**: `warning: --bg manages the session id; ignoring --session-id` | R2's fallback applies: the handle is the id the CLI assigns. |
| 20 | `--bg` honours `-n/--name`; the listing shows it as `name` | `lookup` finds sessions by name `factory/<order_id>` and by `cwd`. |
| 21 | Listing entry keys with `--bg`: `pid, id (8 hex), cwd, kind: "background", startedAt, sessionId (uuid), name, status, state` (`state`: `working` then `done`). `cwd` is the realpath (`/private/var/...` on macOS) | The handle is `id`. Compare `cwd` after `realpath`. `state` is not used for lookup. |
| 22 | Finished sessions stay in `agents --json --all` (`state: done`) | `lookup` returning `None` means never launched, within the retention window. Retention length: `[unverified]`. |
| 23 | **Same name started twice gave two sessions** (`6e76eb0d` and `72331f8e`, both `factory/spike-bg`); the CLI neither refused nor reused | The CLI gives no idempotency. `launch` must check the listing for the order's name and cwd before starting and refuse if one exists; two matches in `lookup` is inconclusive (the spec already says so). |
| 24 | `--bg --max-budget-usd 0.50 --setting-sources "" --strict-mcp-config -n ... -- "<brief>"` was accepted; the session ran to `state: done` | The flags and the `--` separator are accepted by `--bg`. Whether the cap is **enforced** in `--bg` is `[unverified]` (the help says print-only); the acceptance test must assert spend against the cap, and the runner must not claim a hard cap. |
| 25 | `claude logs` prints raw terminal escape output | Never read by the runner. |

## Round 3 tail (live, same Mac)

| # | Observation | Consequence |
|---|---|---|
| 26 | `claude stop <full sessionId uuid>` and `claude rm <full sessionId uuid>` both failed: `No session matching '<uuid>'`. The session stayed listed. Stop and rm by the short `id` or by name were **not** tried | The runner and the acceptance teardown must address sessions by the short `id` only. Whether `stop`/`rm` work on the short `id` is `[unverified]`; one more small spike run (round 4) checks it. |
| 27 | `claude logs <name>` accepts a name; output is raw escape sequences | Not read by the runner (as row 25). |
| 28 | After the sessions finished, `git worktree list` of the source repo still lists `.../root/wt [factory/spike]`; the directory was untouched | The CLI does not clean up worktrees. Teardown removes the worktree and branch itself with `git worktree remove` (R8a). Whether `rm` of a session touches the worktree is `[unverified]` (it was never reached); the teardown order stays stop, rm, then `git worktree remove`. |
| 29 | `--max-budget-usd 0.50` with `--bg` was accepted and the $0.006 turn finished; enforcement was not exercised | Unchanged from row 24: no hard cap is claimed for `--bg`. The acceptance test measures spend and fails closed. |
| 30 | Env bisect (print mode, cap 0.50). Env of `PATH`, `HOME` plus `USER=<name>`: **logged in**, ok, $0.0064. Adding `LOGNAME`, and then `SHELL`, `TMPDIR`, `__CF_USER_TEXT_ENCODING`, each gave `Not logged in` (`no_credential`, cost 0) | **Unexplained.** `USER` alone sufficed once; adding more variables then broke it, which is not a plausible dependence. Likely flakiness (Keychain access or a first-run effect). The allowlist is `PATH`, `HOME`, `USER` (plus `LANG`/`LC_*` as already planned); `LOGNAME` stays out. A repeat of the bisect in a fixed order, run twice, is part of round 4. |

Not run: the spend grep for a `--bg` transcript (below). Not tried: retention length (needs time).

## Round 4 results (live, same Mac)

| # | Observation | Consequence |
|---|---|---|
| 31 | `claude stop <short id>` printed `stopped 9c686aa8`; the listing then showed `state: done`, no `status` key | `stop` by short `id` works and is idempotent-looking; teardown uses the short id. |
| 32 | `claude rm <short id>` printed `removed 9c686aa8`; `agents --json --all --cwd` then returned `[]` | After `rm`, `lookup` returns `None`: retention is until `rm`, not a timer (a finished session stays listed until removed). The runner never calls `rm` itself. |
| 33 | After `rm`, `git worktree list` still listed the worktree (`factory/spike4`) | **Confirmed**: `rm` does not touch worktrees. Teardown order is stop, rm, `git worktree remove`, `git branch -D`. |
| 34 | Env bisect twice: `PATH`+`HOME`+`USER` logged in both times (result `ok`/`Ok`, ~$0.005-0.006); adding `LOGNAME` gave `Not logged in` both times | **Deterministic**: `LOGNAME` must not be in the allowlist (row 30 is explained: the variable after `USER` breaks the login). The allowlist is `PATH`, `HOME`, `USER`; any addition needs a live check before it is added. |
| 35 | A transcript exists for a `--bg` session at `~/.claude/projects/<cwd with / and . replaced by ->/<sessionId>.jsonl` | A possible spend source. The grep failed (`maximum repetition exceeds 255`), so whether it holds `usage` is `[unverified]`. |

| 36 | The `--bg` transcript's assistant messages carry `"usage":{"input_tokens":2,"cache_creation_input_tokens":65224,"cache_read_input_tokens":0,"output_tokens":78,...}` (haiku, one "ok" turn). No dollar field was seen in the grep | A `--bg` session's spend is readable as **tokens**, not dollars. The acceptance wrapper can record summed token counts and an estimate from a checked-in price constant; a dollar cap check is an estimate, not a measurement. |

| 37 | `--bg --max-budget-usd 0.0001` with a prompt asking for a 300-word explanation: the session ran to `state: done` and produced a full answer (**941 output tokens**), far past a $0.0001 cap. No `budget` message in the transcript; no dollar field (`costUSD`, `total_cost`) either | **`--bg` does not enforce `--max-budget-usd`.** The cap is advisory in this mode. FR-007 and US5 cannot claim a hard cap with `--bg`; see the decision recorded in `plan.md`. Spend is readable only as tokens (row 36). |

### Open: spend of a `--bg` session

A `-p` call's `total_cost_usd` does not measure a `--bg` session. Where the background session's spend
can be read is `[unverified]`; the acceptance gate fails closed until it is. Candidate check (Angel's
Mac): `grep -l <sessionId> ~/.claude/projects/*/*.jsonl` for a finished `--bg` session, then look for
`usage` or `costUSD` in that transcript. Not yet run.
