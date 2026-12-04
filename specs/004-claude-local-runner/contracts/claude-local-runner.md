# Contract: `claude@local` runner

Implements `software_factory.runner.Runner` unchanged.

```python
class ClaudeLocalRunner:
    def __init__(self, *, root=None, claude="claude", git="git", env=None, clock=None) -> None: ...
    def launch(self, order_id: str, launch_description: dict) -> str: ...
    def lookup(self, order_id: str) -> str | None: ...
```

## `launch(order_id, launch_description) -> handle`

| Input | Outcome |
|---|---|
| valid args, no receipt | create worktree, write receipt, start session; return handle |
| valid args, receipt for the same base SHA and branch, session listed | return the existing handle; start nothing |
| any invalid arg, unsafe `order_id`, bad repo or SHA, CLI missing, non-zero exit, timeout, unparsable output | raise `RunnerError()` (no text); nothing created if the failure precedes any start |

Calls made, in order: `git cat-file`, `git worktree add`, receipt write, `claude --bg ...`
(or `claude -p ...` per R1). Each bounded (R6).

## `lookup(order_id) -> handle | None`

| Listing state | Outcome |
|---|---|
| exactly one entry with the order's session id | return the handle |
| none, and no receipt or no checkout | return `None` |
| none, receipt present | return `None` (the core marks `failed`) |
| more than one, unreadable, timeout, invalid JSON | raise `RunnerError()` |

Reads only; starts, stops and writes nothing.

## Acceptance task

`task acceptance:claude-local`: prints the cap, requires `yes` on a TTY, requires
`SF_ACCEPTANCE=1`, runs `tests/acceptance`, appends one line to `specs/004-claude-local-runner/acceptance-runs.md`.
