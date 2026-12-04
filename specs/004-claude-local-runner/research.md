# Research: Claude Local Runner

> **Amended 2026-12-04 after S4 rounds 1-3 (see `s4-findings.md`).** These supersede the text below
> where they differ:
> - **Mode is `--bg` only.** `-p` sessions are not listed, so print mode is disallowed (R1 fallback
>   removed). The cap is passed to `--bg`; enforcement there is unverified, so spend is checked after
>   the fact and the cap is described as a soft limit.
> - **Handle (R2).** `--bg` ignores `--session-id`, so the handle is the short `id` the CLI prints and
>   the listing shows. `lookup` matches `name == "factory/<order_id>"` and `realpath(cwd)` equal to the
>   order's worktree; one match returns its `id`, none returns `None`, more than one is inconclusive.
>   The deterministic uuid5 is dropped.
> - **Idempotency (R3).** The CLI starts a second session for a repeated name, so `launch` first lists
>   and, for exactly one session matching the order's name and cwd, returns its `id` and starts nothing
>   (FR-003); more than one match is `RunnerError`. The receipt records the handle after a successful
>   start.
> - **Trust (new).** The sealed repo must already be trusted in Claude Code; a worktree of it inherits
>   that. The runner never writes trust. Trusting a parent folder does not help.
> - **Model.** The sealed `model` must be a full model id; aliases (`haiku`) can resolve to a different
>   model and are refused at launch.
> - **Environment (R5).** `PATH`+`HOME` alone cannot reach the macOS login; the allowlist is
>   `PATH`, `HOME`, `USER` (rounds 3-4: `USER` alone logs in; adding `LOGNAME` breaks it, twice).
> - **Spend.** `-p --output-format json` reports `total_cost_usd`, but a `-p` call does not measure the
>   `--bg` sessions under test. The acceptance gate (FR-014, SC-005) therefore needs a spend source
>   attributable to the background session itself; S4 has not found one (candidate: the session
>   transcript's usage records under the CLI's projects directory, undocumented). Until S4 does, the
>   acceptance run **fails closed**: it cannot record a pass.

Decisions that resolve the plan's unknowns. S4 facts cite `s4-findings.md`; a decision that rests on
an `[unverified]` row has a decision rule that T001 applies once the live spike has run.

## R1. Launch mode: detached `--bg` versus detached `-p`

- **Decision**: Prefer `claude --bg` (S4: it returns immediately, prints a session id, and is listed by
  `claude agents --json`). Use `claude -p` run as a detached child only if T001 shows the spend cap does
  not apply to `--bg` sessions (the help says `--max-budget-usd` is print-only).
- **Rationale**: An uncapped real run is never allowed (spec FR-007). Findability is the other half of
  the guarantee, and `agents --json` is the one listing the CLI documents.
- **Alternatives**: always `-p` (cap guaranteed, but a `-p` session may not appear in `agents`, so lookup
  would rest on transcript files, which are an undocumented layout); a factory-written supervisor
  (rejected: constitution VIII, more code defending the environment than doing the job).
- **Decision rule** (applied in T001, recorded in `s4-findings.md`): cap honoured with `--bg` -> mode
  `bg`. Otherwise -> mode `print` is allowed **only if** S4 also names a verifiable post-start source for
  `lookup` (the session appears in `claude agents --json --all`, or a documented transcript path exists
  for the session id). The pre-start receipt alone is never evidence of a launch (a crash after writing
  it and before starting the CLI would look like a success). If neither exists, `claude@local` ships
  with `--bg` only, a capless `--bg` is refused, and the spec is amended.

- **S4 rows with rules** (also in plan.md): `--bg` prompt unattended; same id started twice; whether a
  `-p` session is listed; `agents --all` retention; where spend is reported. Spend fails closed: if it
  cannot be read, the acceptance run fails and records no pass.
- **Print-mode spawn**: a detached child (`start_new_session=True`, stdout and stderr to the null
  device, no wait). The 60 s bound covers only the start handshake that the mode's lookup source
  allows; the cap is the CLI's own. Stop method for a detached print session: `claude stop` with the
  id if it is listed; if it is not listed, print mode is not allowed.

## R2. Handle and session id

- **Decision**: The session id is `uuid5(NAMESPACE_URL, "software-factory:order:" + order_id)`, passed
  with `--session-id`, and the session name is `factory/<order_id>`. The handle is that id.
- **Rationale**: A deterministic id makes `launch` idempotent and `lookup` exact (find by id, not by a
  fuzzy name): FR-003 and FR-008 follow from it. The core stores whatever string `launch` returns.
- **Alternatives**: id chosen by the CLI and found by name (fuzzy, breaks FR-008 on name collisions).
- **Rule**: if T001 shows `--bg` ignores `--session-id`, the handle becomes the id the CLI prints,
  `lookup` matches on `name == "factory/<order_id>"`, and a two-match listing stays inconclusive.

## R3. Receipt directory (crash between worktree and session)

- **Decision**: Under the factory-owned root (`<root>/<order_id>/`), `launch` writes
  `receipt.json` (`{"order_id", "session_id", "base_sha", "mode"}`, no runner text) with `O_NOFOLLOW`
  and mode 0600 **before** it starts the CLI, and `lookup` returns a handle only when the session
  listing also contains that id. A receipt without a session is "not launched" (`None`).
- **Rationale**: It gives `launch` an idempotency anchor (FR-003, reuse only the same base SHA and
  branch) and gives `lookup` something to check when the listing is slow to show a fresh session.
- **Alternatives**: no receipt (the worktree directory alone could serve, but cannot say whether the
  CLI was ever started).

## R4. Isolated checkout

- **Decision**: `git -C <repo> worktree add -b factory/<order_id> <root>/<order_id>/work <base_sha>`
  (a worktree, per spec FR-004). The branch is created by the same command, so a refused launch that
  stops earlier leaves the branch list untouched (spec SC-003). On an uncertain outcome (CLI timeout)
  the worktree stays; on a certain pre-start failure `git worktree remove --force` and
  `git branch -D factory/<order_id>` undo only what this launch created.
- **Rationale**: One git command, base SHA and branch fixed by the sealed order. A clone would copy
  the whole repository and break "uses the repository's own object store".
- **Alternatives**: `claude -w` (the CLI picks name and base: rejected, spec FR-004); a clone.
- **Validation**: `repo` must be an absolute path to an existing directory that `git rev-parse
  --git-dir` accepts; `base_sha` must be 40 hex and `git cat-file -e <sha>^{commit}`.

## R4a. Settings isolation (Principles I and V)

- **Decision**: Required, not best effort. The session is started with user, project and local
  settings and MCP config excluded (candidate flags: `--setting-sources` with an empty value or a
  factory-owned empty `--settings` file, plus `--strict-mcp-config`; T001 records the exact flags that
  work). The stub asserts those flags in argv. If isolation cannot be achieved, `claude@local` refuses
  to launch and the spec is amended; there is no "leave as is" branch.
- **Rationale**: the operator's settings can add hooks, MCP servers, allow rules and an `env` block
  that are not sealed or hashed.
- **Git hooks**: git runs with a minimal env and `-c core.hooksPath=/dev/null` so a source-repo
  `post-checkout` hook never runs during `git worktree add`.

## R4b. Argument hardening

- The brief is passed after a `--` separator (or on stdin if T001 shows `--` is not honoured); the stub
  test asserts a brief starting with `--permission-mode=bypassPermissions` reaches argv only as the
  positional prompt. `model` must match `^[A-Za-z0-9][A-Za-z0-9._:/-]*$` (cannot start with `-`) and
  is passed as `--model=<value>`. Brief length is capped at 100 KiB (below Linux's 128 KiB single-argument
  limit); a longer brief is refused at launch.
- `claude` and `git` are resolved to absolute paths with `shutil.which` against the allowlisted PATH
  before the worktree exists, so a binary committed in the sealed repo is never executed.
- Git runs with `-c core.hooksPath=/dev/null -c core.fsmonitor=false`.
- `SF_RUNNER_ROOT` inside `args.repo` or inside the store root is refused. The per-order directory is
  created through `software_factory.safe_paths.open_root` (existing O_NOFOLLOW walk).
- `claude --bg` stdout is redirected to an anonymous, already-unlinked temporary file
  (`tempfile.TemporaryFile()`), never a named file, read once (bounded) after the launcher exits, so a
  crash leaves no runner text on disk; the crash-path canary check scans the whole runner root, not
  only the store; the process, not its group, is killed on timeout (the started session may live in
  its own group). T001 checks whether the daemon closes inherited stdout.
- Failure stage: `RunnerError` carries no text, but the runner writes a fixed-enum `last_failure` word
  (`worktree_add`, `cli_start_timeout`, `cli_exit_nonzero`, `listing_invalid`, ...) to
  `<root>/<order_id>/last_failure` (0600), so an operator can tell failures apart without runner text.
- Duplicated sealed inputs: `brief`, `repo` and `base_sha` exist as top-level sealed fields and again
  in `args` (both hashed). The order builder fills both from one value; a seal-time equality check is a
  core change and a follow-up issue (FR-015 list).

## R5. Environment allowlist

- **Decision**: One module constant `ENV_ALLOWLIST = ("PATH", "HOME", "LANG", "LC_ALL", "TERM",
  "TMPDIR", "CLAUDE_CONFIG_DIR", "XDG_CONFIG_HOME", "XDG_STATE_HOME")` plus
  `ANTHROPIC_API_KEY` **only** if T001 shows the operator's login is API-key based (the CLI under
  test reports `authMethod: oauth_token`, which lives in the config directory, so the key stays out
  by default). `git` gets its own minimal env (`PATH`, `HOME`, `GIT_*` unset).
- **Rationale**: Constitution V. Both directions are tested (spec US5 scenario 1).
- **Rule**: if T001 shows a needed credential variable is missing from this list, add it to the
  constant, never read the environment wholesale.

## R6. Bounded subprocesses and no runner text

- **Decision** (timeouts and the retry `sleep` are constructor parameters, defaulting to the constants, so tests inject small values; SC-004): One helper `run_bounded(argv, env, cwd, timeout)` using `subprocess.Popen` with
  `shell=False`, `stdin=DEVNULL`, stdout piped only when the caller needs a bounded parse (the `--bg`
  id, the `agents --json` listing), stderr always `DEVNULL`, `start_new_session=True`, kill on timeout.
  It returns `(returncode, bytes)` and never formats either into an exception. Failures are the single
  class `RunnerError()` raised **outside** any `except` block (a flag, as `core.py` does), so no
  `__cause__` or `__context__` carries text.
- **Rationale**: Constitution V and spec FR-009 to FR-010. Timeouts: 20 s for git, 60 s for the CLI
  start, 15 s for the listing (constants, one place).

## R7. Where sealed inputs live

- **Decision**: `launch_description` is `{"model": str, "args": {"permission_mode": str, "max_budget_cents":
  number, "brief": str, "repo": str, "base_sha": str, "branch": str}}`. The caller that builds the order
  copies the sealed values into `args` (they are covered by the request hash and secret-scanned at
  seal as part of `launch_description`). The runner refuses any other shape, any unknown key, and a
  `branch` other than `factory/<order_id>`.
- **Rationale**: Spec FR-005. `Runner` and the core are unchanged (constitution IV).
- **Alternative rejected**: extending `Runner.launch` with the sealed request (a core change).

## R8. Test stand-in and acceptance gating

- **Decision**: `tests/fakes/claude_stub.py` is a Python script installed on `PATH` as `claude` in each
  test's temp dir. It appends one JSON line per invocation (argv, selected env, cwd) to a log, answers
  `agents --json`, prints a fixed session id for `--bg`, and obeys `STUB_MODE` (`ok`, `fail`, `hang`,
  `canary`, `dup`, `badjson`, `delay`). The real-CLI acceptance test lives in a top-level `acceptance/` directory, outside
  `testpaths = ["tests"]` in `pyproject.toml` (no config change needed) (deselected, not skipped, constitution VII); `task acceptance:claude-local`
  runs it with `pytest acceptance/ -p no:cacheprovider` after the confirmation prompt.
- **Rationale**: Spec FR-012 and FR-013. A fake with call counts is the repo's existing pattern.

## R8a. Acceptance wrapper and result channel

- **Decision**: the wrapper is `scripts/acceptance_claude_local.py` (stdlib), run by
  `task acceptance:claude-local`. Order: no `SF_ACCEPTANCE=1` -> print why, exit 0, no pytest, no line;
  opt-in but no TTY or answer other than `yes` -> exit 2, no pytest, no line; else run
  `pytest acceptance -p no:cacheprovider` with `SF_ACCEPTANCE_RESULT=<tmp json>`; the test writes
  `{cli_version, spend_usd, seconds}` there; the wrapper appends one line (date, CLI version, spend,
  seconds, pass or fail from the exit code) to `acceptance-runs.md`. Default cap: 100 cents
  (`SF_ACCEPTANCE_CAP_CENTS`), shown in the prompt. Tested against the stand-in `claude` with stdin
  controlled.
- **Teardown**: `claude stop <id>`, then `claude rm <id>` (T001 confirms what `rm` does to a
  worktree the runner made; then `git worktree prune` replaces `remove`), then `git branch -D`;
  "0 sessions remain" refers to `claude agents --json --all`. The acceptance test uses random order ids
  and a per-run temporary `SF_RUNNER_ROOT` so deterministic session ids never collide with earlier runs.

## R9. Constitution II deviation for the paid acceptance run

- **Decision**: The deviation is the same one 001 FR-018 recorded, now for a real runner. Its
  justification (R5 of the exploration): a model with Bash can already run `claude` directly, so the
  factory's gate adds nothing against a model that has Bash; what the acceptance task can still
  guarantee is that **no run happens without Angel typing yes to a prompt that shows the cap**, which
  a model must allocate a pseudo-terminal to answer, which slows it but does not stop it; the real
  limits are the cap and the teardown. The task is a new command reachable from a model session and is
  listed as such in Complexity Tracking. Spend is capped by the CLI, and the run tears
  its sessions down.
- **Alternatives**: running it only in CI (no confirmation possible; rejected, spec Assumptions).
