# Research: Order CLI, Runner Hardening and Transcript Capture

Spikes were run on 2026-12-15 in a Claude Code cloud session (Claude Code 2.1.347, uv 0.11.32). Anything that
needs Angel's own machine is marked and gated in the plan.

## R1. Claude Code session marker (spec assumption, FR-004)

- **Decision**: `operator_prompt` requires `CLAUDECODE=1` in the process environment **and** no runner
  marker. There are three runner markers (FR-004, contracts/cli.md step 1): `SF_RUNNER_CONTEXT` set
  (every launch sets it); a `HOME` other than the account's home from the password database (a runner's
  `HOME` is the runner home); an ancestor process working under the runner root.
- **Evidence**: `CLAUDECODE=1` is set in the Bash tool environment of this session. A nested `claude -p`
  run started from it is itself a Claude Code session, so the marker cannot tell an operator session from
  a runner session: only the factory's own markers can. The R3 cloud dry run (step 5) confirmed that a
  variable set at launch reaches a `--bg` session's Bash tool; the Mac run re-checks it.
- **Ancestry walk**: kept as the third signal, reusing `_parent_pid` and `_proc_directories` /
  `_lsof_directories` from `claude_local_control`. An unreadable ancestry is not a marker. It does not
  cover a re-parented process (the deviation row in the plan).
- **Marker spike fails**: per the spec, every dispatch takes the typed-confirmation path.

## R2. How a permission denial appears (spec assumption, FR-018)

- **Decision**: a denial is a `user` transcript line whose `message.content` holds a `tool_result` block
  with `is_error: true` and text starting `Permission to use <Tool> has been denied because Claude Code is
  running in don't ask mode.`; the same line carries a top-level `toolUseResult` string starting `Error:
  Permission to use`. Count a line as a denial when it has such a block (`is_error` true and the text
  prefix `Permission to use `, containing ` has been denied`).
- **Evidence**: two real `claude -p --permission-mode dontAsk` runs (one `Bash` call denied each); the
  JSON result also lists them under `permission_denials`. Subagent transcripts were not produced in this
  spike, so their path stays `[unverified]` (R6).
- **Consequence**: a transcript whose lines parse as transcript JSON but hold no denial block counts `0`;
  `unknown` (FR-018) is only for a file with no parseable transcript line or a line over the bound;
  wording for a deny rule or a different mode is unverified, so the count matches only the prefix and
  `has been denied`, and a fixture with both wordings is a PR 5 test.
- **Alternatives rejected**: reading `permission_denials` from the run's JSON (not available for `--bg`
  sessions, which the factory uses); regex over free text (fragile).

## R3. Claude authenticates from a stripped runner home (spec assumption, FR-008 to FR-011)

- **Decision**: retired **before the tasks stage**, not at merge (constitution VIII; plan review). PR 1
  ships `scripts/spike_runner_home.sh`; Angel runs it once on the operator Mac and its PASS or FAIL lines
  are pasted below under "Result", a checked-in result (constitution VII). Tasks are generated only on
  PASS. On FAIL, a section R3b records what failed and the plan is revised before anything is built.
- **What the script proves**, each step printing one fixed `PASS <step>` or `FAIL <step>` line and no
  secret: (1) an empty runner home created 0700; (2) the auth step (`HOME=<runner home> claude` login,
  or `claude setup-token` if login under a different `HOME` cannot reach the keychain) leaves
  `claude auth status` green under that `HOME`; (3) a one-line `claude -p` answers under that `HOME`;
  (4) a `--bg` session launched with `--setting-sources "" --settings <file>` where the file denies
  `Bash(echo:*)` has that call denied (the per-order deny rules are honoured with no other setting
  source); (5) a `SF_RUNNER_CONTEXT=1` variable set at launch is visible to that session's Bash tool
  (closes R1's open half); (6) `claude agents --json --all` under the runner `HOME` lists the session and
  under the operator `HOME` does not (decides which `HOME` poll, stop and rm use, R11); (7) after
  `claude stop`, the session's `.jsonl` still exists, and after `claude rm` whether it does (R10).
- **Cloud dry run (2026-12-15, Linux, Claude Code 2.1.347, auth from the environment so steps 1 to 3 do
  not speak for macOS)**: `4` trust is **not** inherited from a trusted factory root, and a per-worktree
  `hasTrustDialogAccepted` flag written into the runner home's `.claude.json` is honoured; `4c` the
  `--settings` deny rule is honoured with `--setting-sources ""` (denial text `Permission to use Bash with
  command echo hello has been denied.`, a second wording R2's rule already matches); `5` a launch variable
  reaches the session's Bash tool; `6` the session is listed only under the runner `HOME`; `7a`/`7b` the
  transcript survives both `stop` and `rm`. Step 1 failed for a cloud-only reason: the container's own
  startup writes `.aws` and `.boto` into whatever `HOME` Claude runs under, which is exactly what FR-010's
  check exists to catch. The cloud environment also sets `CLAUDE_CODE_IGNORE_PERSISTED_TRUST`, so the
  dry run left it out. A second dry run with the hardened script (4c asserts the deny-rule wording and
  the absence of the don't-ask wording; 5 uses a value that appears only in the launch environment; 6
  fails unless the session is listed under the runner home only) printed `R3 RESULT: PASS`.
- **Result (operator Mac, 2026-12-15, Claude Code 2.1.347, macOS arm64)**: `R3 RESULT: PASS`, after four
  runs that fixed the script, not the design:

  ```text
  PASS  1 runner home exists, 0700, no credential locations
  INFO  2 auth source: a credentials file inside the runner home
  PASS  2 claude auth status is signed in under the runner home
  PASS  2b factory root trusted under the runner home
  PASS  3 claude -p answers under the runner home
  INFO  4 trust is not inherited from the factory root; writing the trust flag for this worktree in the runner home
  PASS  4 a per-worktree trust flag in the runner home is honoured
  PASS  4c the --settings deny rule is honoured with --setting-sources ""
  PASS  5 SF_RUNNER_CONTEXT-style variables reach the session's Bash tool
  PASS  6 session listed only under the runner home
  PASS  7a transcript still present after a confirmed stop
  INFO  7b transcript still present after a confirmed rm
  R3 RESULT: PASS
  ```

- **What the Mac runs taught (design consequences)**:
  - `claude auth login` under the runner home cannot save to the macOS keychain ("Couldn't save your
    login"; a "Keychain Not Found" dialog offers "Reset To Defaults", which must **never** be clicked:
    it can replace the operator's login keychain). Claude ended up authenticated from a plaintext
    `<runner home>/.claude/.credentials.json` written during the interactive first-run session; the exact
    step that wrote it is `[unverified]`. So the runner home holds Claude's own credential as a file
    (FR-009 already expects that), and `runner setup` must (a) never start `claude auth login` on macOS,
    (b) guide one interactive first run under the runner home and then check that the credentials file
    exists, is a regular file, 0600, and that `claude -p` answers, and (c) print a warning never to click
    "Reset To Defaults".
  - A `claude setup-token` token passed as `CLAUDE_CODE_OAUTH_TOKEN` was accepted by `auth status` but
    every model call returned `401 OAuth access token has expired`; the token path is dropped. An auth
    check must therefore make a real call (`claude -p` with a one-word reply, bounded), never rely on
    `auth status` alone; this is the probe for `RUNNER_AUTH_MISSING`.
  - First-run onboarding state (`hasCompletedOnboarding`) and the trust flags are written by the factory
    into the runner home's `.claude.json`, so no interactive Claude screen is part of a launch.
  - Bun (the `claude` binary) fails with `EINVAL ... kqueue` when its stdio is an explicit `/dev/tty`
    redirect; the factory never does that (it launches `--bg` with no terminal).
- **Alternatives**: keep the real `HOME` and mount a read-only credential-free view of it (rejected: needs
  a sandbox, D20); use `CLAUDE_CONFIG_DIR` only (rejected for credentials: git, gh, ssh still read `HOME`).

## R4. Packaging a console script without a runtime dependency (FR-001)

- **Decision**: `[project.scripts] sf = "software_factory.cli:main"`, `[tool.uv] package = true`, and
  `[build-system]` with `uv_build` (build-time only; runtime dependencies stay empty). Install with
  `uv tool install --editable .`.
- **Evidence**: a throwaway project with exactly this layout built, ran under `uv run sf` and installed
  `sf` on `PATH` with `uv tool install --editable .`, offline of any new runtime dependency.
- **Consequence**: `tests/contract/test_no_entry_points.py` is rewritten to pin exactly
  `[project.scripts] sf` and no `__main__.py`, server import or other script (FR-001).
- **Alternatives rejected**: a shell shim (`bin/sf`) that runs `python -m` (a `__main__` is a second entry
  point and needs a path baked in); `argparse` plus `python -m software_factory.cli` (same).

## R5. The ask rule and the settings Claude Code reads (FR-004)

- **Decision**: `runner setup` merges `{"permissions": {"ask": ["Bash(sf order dispatch:*)"]}}` into the (amended: A-003)
  user-scope `settings.json` (created if absent; read-modify-write keeping every other key; written to a
  temp file and renamed, with the file's mode kept). A symlinked settings file whose target already holds
  the rule is left as it is (nothing to write); one that would need the rule written through the link
  is refused with the code `USER_SETTINGS_LINKED`, never replaced; the file is re-read just
  before the rename and the write is abandoned (`USER_SETTINGS_CHANGED`) if Claude Code changed it.
- **Which files are read**: user scope, plus the current repository's `.claude/settings.json` and
  `.claude/settings.local.json` (where a "don't ask again" answer is written). The user home is taken from
  the password database (`pwd.getpwuid(os.getuid()).pw_dir`), never from `HOME`, so a session that points
  `HOME` elsewhere cannot substitute a settings file, and the data directory is found the same way.
- **What counts as a conflict** (refused `PROMPT_RULE_CONFLICT` at setup, `PROMPT_RULE_MISSING` at
  dispatch): any `allow` entry matching the dispatch command (`Bash`, `Bash(*)`, `Bash(sf:*)`,
  `Bash(sf order:*)`, the exact rule) **or** any wrapper or interpreter allow rule that could run it
  without a prompt: `Bash(uv:*)`, `Bash(uv run:*)`, `Bash(uvx:*)`, `Bash(env:*)`, `Bash(bash:*)`,
  `Bash(sh:*)`, `Bash(zsh:*)`, `Bash(python:*)`, `Bash(python3:*)`, `Bash(xargs:*)`, `Bash(exec:*)`,
  `Bash(nohup:*)`, `Bash(timeout:*)`, `Bash(command:*)`. The list is a constant with a test per entry.
- **Residuals** (named in the plan's deviation row): managed (enterprise) settings are not read; how
  Claude Code matches compound commands (`cd x && sf order dispatch`) against an `ask` rule is
  `[unverified]` and the acceptance run records one attempt.
- **Evidence**: Claude Code permission documentation (checked 2026-12-15): an explicit `ask` rule prompts
  in every mode; `dontAsk` and headless runs deny it.
- **Alternatives rejected**: project-scope rule only (does not apply in the home repo, D24); a
  `PreToolUse` hook (a script the agent could be steered to edit).

## R6. Where transcripts live (FR-013)

- **Decision**: `<runner home>/.claude/projects/<mangled checkout path>/<session id>.jsonl` for the main
  transcript, matching `_last_activity` in `runners/claude_local_control.py` with `HOME` now the runner
  home. Subagent transcripts are saved by listing the same project directory for files named for the
  session id and for a `<session id>/` subdirectory; their exact layout is `[unverified]` and PR 4's first
  task records a real one in `acceptance-runs.md`; the code saves every regular file under both.
- **Consequence**: the saved set is "every regular file found, none followed through a symlink", so an
  unexpected layout loses nothing it can see and a missed layout is reported by `usage_missing`.

## R7. Teardown ordering for transcripts

- **Decision**: capture is a **required** `Runner` method, `save_transcripts(order_id, handle,
  launch_description) -> Saved`, called by the core inside `RunControl._stop_and_release`, the one
  choke point that teardown, auto-teardown from `observe_order` and `cancel_order` all reach. Order:
  `cancel` (stop only, see R10) → request-hash check → `save_transcripts` → commit artefact rows and
  events → `release` (which removes sessions). The adapter is constructed with the artefact root and
  returns relative paths, hashes, sizes and fixed problem codes; the core builds no path and validates
  `Saved` as untrusted, as it does `Poll`.
- **Alternatives rejected**: saving inside `release` (the core could not record rows before removal
  without a second call anyway, and failure reporting would be mixed with teardown failure); an optional
  method found by `hasattr` (a runner without it would skip FR-013 silently, a capability branch in the
  core, principle IV); the core reading transcript files (principle IV).

## R8. The `settings` check needs a table rebuild

- **Decision**: `verification_checks.kind` has a `CHECK (kind IN (...))`. SQLite cannot alter a CHECK, so
  the version 3 migration rebuilds the table. Statement order, inside the one `BEGIN EXCLUSIVE` migration
  transaction: create `verification_checks_new` with no triggers; `INSERT ... SELECT` every row; `DROP` the
  old table; `RENAME` the new one; recreate its index and triggers; `PRAGMA foreign_key_check` and
  `PRAGMA integrity_check` must return nothing / `ok` before `COMMIT`. Triggers come last because
  `checks_only_while_running` would abort the copy of rows of `delivered` and `partial` orders. The rebuild
  is safe with `foreign_keys = ON` because no table references `verification_checks`; a test asserts that.
- **Frozen v2**: `_SCHEMA_V2` is currently built from the live `_CHECK_KINDS`; PR 2 freezes a separate
  `_CHECK_KINDS_V2` tuple so adding `settings` cannot change the frozen v2 statements.
- **Chain**: `_ensure_ready` migrates 1→2→3 and 2→3 in one transaction each run; a fresh file applies
  V1, V2, V3. `migrate:before` and `migrate:after` stay reachable on both paths. The existing v1→v2 test
  keeps passing (it now lands at 3); a new v2→v3 test seeds 1,000 orders with check rows.
- **Backup**: before an in-place upgrade the store copies itself with the `sqlite3` backup API to
  `<store>.v<old>.bak` (0600); newer schemas are refused and there is no downgrade, so this is the rollback.
- **Alternatives rejected**: recording a settings tamper under an existing kind (a false statement in the
  stored result); a separate table (a second place to read for one verdict).

## R9. The weekly week boundary

- **Decision**: ISO weeks in the operator's local timezone, computed from stored UTC timestamps converted
  with the machine's local offset at report time. Tests inject the clock and the offset.
- **Alternatives rejected**: UTC weeks (Monday 00:00 in Monterrey is not Monday 00:00 UTC; the boundary
  scenario in US4 would pass or fail by timezone).

## R10. Does removing a session delete its transcript

- **Decision**: the design does not depend on the answer. `claude_local`'s `cancel` today runs `claude
  stop` **and** `claude rm`; after this feature `cancel` runs `stop` only and confirms the stop, and
  `rm` runs only in `release`, after transcripts are saved. `release` already stops and removes every
  listed session, so nothing is left behind.
- **Evidence**: cloud dry run (R3 7a, 7b): the `.jsonl` survives both `stop` and `rm` on Linux. Kept
  anyway: the order costs nothing and does not depend on an undocumented behaviour.
- **Test**: a RED test on the fake runner pins call order `cancel, save_transcripts, release` for each
  of the three teardown paths.

## R11. Which `HOME` each adapter subprocess uses

- **Decision**: every `claude` subprocess the adapter runs (`--bg`, `agents --json --all`, `stop`, `rm`)
  and `_last_activity` use the runner home as `HOME`, because a session's state lives under the `HOME` it
  was launched with (confirmed by R3 step 6). Factory git calls (worktree add, leftovers commit, branch
  reads) keep the operator `HOME` and pass identity explicitly (`-c user.name=software-factory -c
  user.email=factory@localhost`) for the leftovers commit. Agent commits inside the session read the
  runner home's `.gitconfig`, which `runner setup` writes with only `user.name` and `user.email` copied
  from the operator's global git config; FR-009's "nothing the factory did not put there" counts it.
- **`SF_RUNNER_CONTEXT`** is set explicitly in the launch environment only, never added to
  `ENV_ALLOWLIST` (that would copy an operator's own value into poll, stop and release, and change the
  environments 005 tests pin).
- **Workspace trust**: `--bg` refuses an untrusted directory (004 s4-findings "Trust"), and trust is
  per directory (R3 dry run). The runner home's `.claude.json` is factory-owned, so the objection 004 had to
  pre-writing the flag (it changed Angel's own state) no longer applies: the adapter writes
  `projects[<realpath of the worktree>].hasTrustDialogAccepted = true` into the runner home's
  `.claude.json` before each launch (read-modify-write, temp and rename, mode kept, under a runner-home-wide
  lock, re-read after the rename)
  and removes the entry in `release`. A launch whose start still reports the trust message raises a bare
  `RunnerError` as today.
- **In-flight orders**: an order launched before PR 3 lives under the operator `HOME`; PR 3's merge note
  says to drain (finish or cancel) in-flight orders first. No receipt migration.
