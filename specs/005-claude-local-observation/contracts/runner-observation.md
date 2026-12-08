# Contract: Runner observation operations

Added to the `Runner` protocol beside `launch` and `lookup`. Every failure of the `claude@local`
implementation is one argument-less `RunnerError` with no chain; the core treats any exception as
described below.

| Operation | Returns | Raises when | Core's reading of a raise |
|---|---|---|---|
| `poll(order_id, handle)` | `Poll` | listing fails, times out or does not parse | `unreadable`; nothing changes |
| `cancel(order_id, handle)` | `None` | the stop or the process kill is not confirmed | `stop_unconfirmed` |
| `collect(order_id, handle, launch_description)` | `Outputs` | unsafe path, wrong branch, nested `.git` or a git failure | nothing recorded; the outputs operation fails `OUTPUTS_UNAVAILABLE` |
| `release(order_id, handle, launch_description)` | `None` | a session is running, or removal is incomplete | `teardown_incomplete` |

## `claude@local`

**Input check, all four**: `order_id` is one safe path component and `handle` is a `str` of exactly 8
lowercase hex characters; otherwise raise before any external command. `collect` and `release` also need a
valid sealed launch description (`parse_launch_args`).

**A session of the order** is a listing entry with `name == factory/<order_id>` and
`realpath(cwd) == realpath(<root>/<order_id>/work)`, with an 8-hex `id`. Nothing else is ever stopped
or removed. `cancel` also kills processes working in the order's checkout (research R2).

**Commands** (list form, no shell, environment `PATH`, `HOME`, `USER`):

| Call | Timeout |
|---|---|
| `claude agents --json --all --cwd <checkout>` | 60 s (as 004), at most 1 MiB read |
| `claude stop <id>`, `claude rm <id>` | 30 s; exit status ignored, the next listing decides |
| `/usr/sbin/lsof -w -a -u <user> -d cwd -F pn` (macOS; Linux reads `/proc`) | 30 s, at most 1 MiB read |
| `git -C <repo> -c core.hooksPath=/dev/null -c core.fsmonitor=false worktree remove --force <checkout>` | 20 s |

- `poll`: states per research R1. Changes nothing.
- `cancel`: `stop`, `rm`, scan, `SIGKILL`, then list and scan again (research R2).
- `cancel` and `release`: hold the order's lock (the one `launch` holds), so they never interleave
  with a launch of the same order.
- `release`: refuses a symlink at the root, the order directory or the checkout. Skips the git step
  only when git no longer lists the checkout and the directory is absent. Keeps `receipt.json` and the
  branch. Succeeds when already done.
- `collect`: holds the order's lock. `checkout` is `<root>/<order_id>/work` when `lstat` shows a real
  directory, else `None` and no git runs. Otherwise it commits as research R4 says, and returns
  `branch` `factory/<order_id>`. A second call with nothing new makes no commit (changes added by hand
  since the run are committed by it).

**Bounds**: `Timeouts` gains an injectable `stop` (30 s). The order and repository locks are taken with
`LOCK_NB` and a bounded, injectable wait, then raise.
