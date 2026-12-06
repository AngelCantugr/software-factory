# Contract: `claude@local` runner

Implements `software_factory.runner.Runner` unchanged.

```python
class ClaudeLocalRunner:
    RUNNER_ID = "claude@local"

    def __init__(self, *, root=None, claude="claude", git="git", env=None, sleep=time.sleep,
                 timeouts=DEFAULT_TIMEOUTS) -> None: ...
    # root defaults to $SF_RUNNER_ROOT, then ~/.software-factory/runners; the caller registers
    # {RUNNER_ID: ClaudeLocalRunner(...)} in the core's runners dict
    def launch(self, order_id: str, launch_description: dict) -> str: ...
    def lookup(self, order_id: str) -> str | None: ...
```

## `launch(order_id, launch_description) -> handle`

| Input | Outcome |
|---|---|
| valid args, no receipt, no listed session for the order | create worktree, start `--bg`, parse the printed `id`, write receipt, return the `id` |
| a session named `factory/<order_id>` with the order's worktree as `cwd` is already listed | return its `id`; start nothing (the CLI does not deduplicate) |
| any invalid arg, unsafe `order_id`, bad repo or SHA, CLI missing, non-zero exit, timeout, unparsable output | raise `RunnerError()` (no text); nothing created if the failure precedes any start |

Also: worktree present with no receipt, same SHA and branch -> reuse; different -> `RunnerError()`,
touch nothing. A non-zero exit from `claude --bg` is an uncertain outcome (checkout stays); only failures before the CLI is invoked remove what the launch created. Receipt present, session not listed -> `RunnerError()` unless S4 shows a same-id
relaunch is refused or reuses the session.

Calls made, in order: `claude agents --json --all` (idempotency check), `git cat-file`, `git worktree
add` (hooks disabled), `claude --bg ...`, then the receipt write (the handle is known only after the
CLI prints it). Each bounded (R6); piped stdout is read up to 64 KiB.

## `lookup(order_id) -> handle | None`

| Listing state | Outcome |
|---|---|
| exactly one entry with `name == factory/<order_id>` and `realpath(cwd)` equal to the order's worktree | return its `id` |
| none, and no receipt or no checkout | return `None` |
| none, receipt present | retry 3 times (1 s, injectable `sleep`), then `None` (the core marks `failed`); a session that was only slow to appear is left running and stopped by hand |
| more than one, unreadable, timeout, invalid JSON | raise `RunnerError()` |

Reads only; starts, stops and writes nothing.

## Acceptance task

`task acceptance:claude-local` runs `scripts/acceptance_claude_local.py`:

| Opt-in | Confirmation | CLI | Exit | pytest | line appended |
|---|---|---|---|---|---|
| no | not asked | any | 0, prints why | no | no |
| yes | no TTY or not `yes` | any | 2 | no | no |
| yes | `yes` | missing or not logged in | 1 | runs, fails | yes, `fail` |
| yes | `yes` | works | pytest's | runs | yes, pass or fail |
