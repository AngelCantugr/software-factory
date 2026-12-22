# Contract: runner home, settings file, markers

## Construction

`ClaudeLocalRunner(root, runner_home, artefact_root, ...)`: `runner_home` and `artefact_root` are required
keyword arguments (no default). Tests pass temp directories; the 21 existing constructions in
`tests/integration/test_claude_local_*.py`, `test_observation_poll.py`, `test_observation_release.py` and
the two `acceptance/` tests gain them in PR 3. `LocalGitVerifier(root, runner_home=...)` likewise; the
`Verifier` port is unchanged (the core knows nothing about homes).

## Launch (spec FR-008 to FR-012)

Before `claude --bg`, and before any process is started. Steps 1 and 1b are the first statements of
`_launch`, ahead of `_checkout_root` and every `git` call; `launch` re-raises `RunnerRefused` unchanged
(every other exception is still wrapped in a bare `RunnerError`). `sf` builds the runner with `root` = the
data dir (`$SF_HOME` or the password-database home's `.software-factory`), never `Path.home()`.

1. `runner_home` missing on disk → `RunnerRefused("RUNNER_HOME_UNSET")`; containing any FR-010 location
   (checked with `lstat`, never followed) → `RunnerRefused("RUNNER_HOME_UNSAFE")`. The core commits
   `launching -> failed` with that reason (data model). Nothing prints a path.
1b. `<runner home>/.claude/.credentials.json` missing, not a regular file (`lstat`) or not 0600 →
   `RunnerRefused("RUNNER_AUTH_MISSING")`. A free file check at every launch; the launch never repairs
   the mode (setup does).
2. Write `<order dir>/settings.json` (0600) with the constant
   `{"permissions": {"allow": ["Edit(/work/**)"], "deny": ["Bash(sf:*)", "Bash(git push:*)", "CronCreate", "Monitor", "ScheduleWakeup"]}}` in canonical JSON bytes. (amended: A-002)
2a. Under a runner-home-wide lock (`realpath(runner_home)`, not the order lock), read-modify-write the
   trust flag for the worktree into `<runner home>/.claude.json` (R11), then re-read it and raise a bare
   `RunnerError` if the flag is missing. `release` removes the entry under the same lock.
3. Launch environment: `PATH`, `USER`, `HOME=<runner home>`, `SF_RUNNER_CONTEXT=1`, set explicitly for
   the `--bg` call only. `ENV_ALLOWLIST` is unchanged.
4. Command: the existing arguments plus `--settings <order dir>/settings.json`. `--setting-sources ""`
   stays; R3 step 4 proves the deny rules still apply with it.

## Which `HOME` each subprocess uses (R11)

| Subprocess | `HOME` |
|---|---|
| `claude --bg`, `claude agents --json --all`, `claude stop`, `claude rm`, `_last_activity` | runner home |
| factory git calls (worktree, branch reads, leftovers commit with `-c user.name/-c user.email`) | operator home, as today |

`cancel` runs `claude stop` only and confirms the stop; `claude rm` runs only in `release` (R10).

## Collect

`Outputs.settings_unchanged` = SHA-256 of the file equals SHA-256 of the constant's canonical bytes;
`False` when different, unreadable, a symlink **or absent** (a RED test: file deleted after launch →
`fail`, `SETTINGS_CHANGED`). The expected value is never stored where the agent can write.

## Verification

`verification_checks.evaluate(..., outputs)` appends a `settings` row last when `outputs.settings_unchanged
is not None`: `pass`, or `fail` with reason `SETTINGS_CHANGED`. `local_git` splits `_base_environment()`:
sealed verify **commands** get `HOME=<runner home>` (FR-008a); its own git reads and the throwaway clone
keep the operator home (the 006 assertion at `test_local_git_verifier.py` for git reads stays).

## Setup (`runner_home.setup`, PR 3; reached by `sf runner setup` from PR 5)

Create `runner_home` (0700); write missing `config.json` keys only; write `<runner home>/.gitconfig` with
only `user.name` and `user.email` copied from the operator's global git config; write
`hasCompletedOnboarding` and the factory-root trust flag into `<runner home>/.claude.json`. Then, if the
credentials file is absent, print the one sign-in step and stop with `RUNNER_AUTH_MISSING`:

```text
HOME=<runner home> claude        # sign in when asked, then /exit
                                  # if macOS shows "Keychain Not Found", click Cancel, never "Reset To Defaults"
```

Setup never starts `claude auth login` itself (on macOS it cannot save under another `HOME`, R3). When the
file exists, set its mode to 0600 (the factory owns the runner home; R3 did not record the mode Claude
writes), then run the real probe and report `auth=ok`.

## The real auth probe (dispatch pre-check and setup)

`claude -p --model <default model> --setting-sources "" --strict-mcp-config --permission-mode dontAsk
'Reply with exactly the word READY.'` with `HOME=<runner home>`, cwd the runner home, environment as for a
launch, 60 s timeout. Exit 0 with `READY` in stdout → ok. Output or stderr containing `API Error: 401`,
`Failed to authenticate` or `Not logged in` → `RUNNER_AUTH_MISSING`. Anything else, timeout included →
`RUNNER_PROBE_FAILED` (`next=retry`; nothing about signing in). No output text is printed or stored; the
matchers are constants with a fixture test each. Idempotent. Until PR 5, `scripts/spike_runner_home.sh`
(PR 1) is the documented way to create and sign in the runner home, and PR 3 updates
`scripts/acceptance_claude_local.py` to read `runner_home` from `config.json`.

The credentials file is Claude's own login for the runner, readable by every run (it is in the run's
`HOME`): it grants Claude usage on Angel's account, nothing on git hosts or clouds. FR-010's list does not
include it.

## Residuals (recorded, not fixed here)

- The agent can edit `settings.json` and restore it before collect; detecting that needs a baseline (inode,
  ctime) held in the store, i.e. a port change, deferred to the `sbx` trigger.
- Absolute-path reads of the operator's home are not blocked (US2 scenario 6).
