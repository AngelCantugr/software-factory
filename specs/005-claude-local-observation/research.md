# Research: Claude Local Observation

Sources: `specs/004-claude-local-runner/s4-findings.md` (S4, observed on CLI 2.1.336), the CLI's help
on 2.1.337, the Claude Code docs pages `agent-view`, `permissions`, `permission-modes` and `headless`
(read through Context7 on 2026-12-07), and one local git check. **S7 has not run.** "Docs" below means
documented but not observed; each such row has a rule for what happens if S7 sees otherwise.

## R1: Session states (poll and cancel)

**Decision**: map the listing's `state` like this.

| `state` listed | `poll` | stopped? (cancel, and release after `stop`) | source |
|---|---|---|---|
| `working` | `running` | no | S4 row 21 |
| `blocked` | `running` | no | docs |
| `done` | `finished` | yes, once no `pid` and no `status` | S4 rows 21, 31 |
| `stopped` | `finished` | same | docs |
| `failed` | `failed` | same | docs |
| anything else, or missing | `unknown` | no | spec FR-003 |

Only the single session whose `id` equals the stored handle decides `finished` or `failed`. No match,
two matches, or one match with another `id` is `unknown`.

**Why `stopped` reads as finished**: it means the run ended, which is all `run_finished` claims (spec
Edge Cases). The factory's own stops never get here, because the status is recorded first.

**S7 rules**: a value S7 cannot produce stays out of the table (so `RUN_FAILED` becomes unreachable
for `claude@local` if no failed session can be shown, and `s7-findings.md` says so). A different value
for one of the six situations changes the row. If an externally killed or post-restart session keeps
`working`, nothing changes: the time limit ends it.

## R2: Confirming a kill

**Decision** (spec FR-004): `cancel` runs `claude stop <id>` then `claude rm <id>` for every matching
session, ignores both exit statuses, then kills the processes still working in the checkout, then lists
and scans again. It succeeds only when every matching entry is gone, or is in a stopped state (R1) with
no `pid` and no `status` key, and the second scan finds no process. Anything else raises.

**The scan**: processes of the current user whose working directory resolves to `<root>/<order_id>/work`
or a path inside it. Linux reads `/proc/<pid>/cwd`; macOS runs `/usr/sbin/lsof -w -a -u <user> -d cwd
-F pn`. The factory's own process and its ancestors are never signalled. Each match gets `SIGKILL`; a
process that is already gone is not an error. A symlink at the root, the order directory or the checkout
means nothing is signalled and `cancel` raises, so a planted link cannot point the kill elsewhere. A
scan that cannot run or parse raises. Whether a process whose checkout was deleted under it still shows
that path is `[unverified]`.

**Rationale** (`s7-findings.md`): `stop` ends only the foreground command, a background command ends at
`rm`, and a detached process survives both. Every detached process seen still had its working directory
in the checkout, though nothing forces that.

**Alternatives considered**: signalling the session's process group (each tool command has its own
group); the session's process tree (a detached process has left it).

## R3: Removing a session and its checkout

**Decision**: `release` refuses unless every matching entry's `state` is `done`, `stopped` or `failed`
(a finished session may still list `pid` and `status: idle` until it is stopped), then runs
`claude stop <id>` and `claude rm <id>` with no extra flags, confirms none is listed, then runs
`git worktree remove --force <checkout>` under the per-repository lock. It never runs
`git worktree prune` and never deletes a branch.

**Rationale**: `rm` removes only a worktree the CLI created (docs; S4 row 33), so the factory removes
its own. `git worktree remove --force` also succeeds when the directory was already deleted by hand,
and leaves other worktrees' stale entries alone (checked locally with git 2.56.1 on 2026-12-07).
`prune` would touch Angel's other worktrees.

**S7 rules**: if `rm` deletes or moves the runner's worktree or branch, amend the spec before PR 2. If
`--cwd <path>` lists nothing for a deleted checkout, the new operations list without `--cwd` and
filter by name and realpath themselves (they already filter).

## R4: Committing (spec FR-005)

**Decision**: the factory commits, in `collect`. Sessions get no new permission and `launch` is
unchanged.

1. Raise if any entry named `.git` exists below the checkout's top level (walked without following
   symlinks).
2. Find the checkout's git directory from the sealed repository: the one under
   `<git-common-dir>/worktrees/*` whose `gitdir` file names the checkout. Never read the checkout's own
   `.git` file.
3. With `--git-dir=<that> --work-tree=<checkout>` and `-c core.hooksPath=/dev/null
   -c core.fsmonitor=false -c commit.gpgsign=false -c diff.ignoreSubmodules=all`: require HEAD to be
   `refs/heads/factory/<order-id>`; if `status --porcelain` prints anything, `add -A`, then
   `commit --no-verify -m "factory/<order-id>: work left by the run"`.

**Rationale**: no allowed mode lets a session commit (docs). Pre-approving `git add` and `git commit`
for the session was the first design and was rejected at review: the session can write inside its
checkout, including the `.git` file that tells git where its configuration is, so it could make git run
a program of its choosing; and a pre-approved command is a capability the sealed approval never
covered. The factory's commit takes its configuration from Angel's repository, outside the session's
reach, and needs no permission rule to be trusted.

**Alternatives considered**: the pre-approved session commit (above); `bypassPermissions` (no limit on
the session); no commit (nothing survives teardown).

**Costs**: one commit per run, with a fixed message and no session-written history. Repository hooks do
not run. Filters Angel's own git configuration defines still run; one that calls a script inside the
checkout would run the session's version of that script. `.gitignore` decides what is left out, and the
session can edit `.gitignore`.

**Checked locally** (git 2.56.1, 2026-12-07): with the checkout's `.git` file pointed at a git directory
holding a clean filter, the commit above ran no filter and landed on the branch; `git worktree remove`
then refuses that checkout, so it ends as `teardown_incomplete`.

**S7 rule**: none of this depends on the CLI. SC-007 tests it with real git.

## R5: Last-activity time

**Decision**: the modification time of the session transcript,
`$HOME/.claude/projects/<checkout realpath with / and . and _ as S7 shows>/<sessionId>.jsonl`, read
with `lstat` only; `sessionId` must be a UUID. Missing, not a regular file or any error gives none.

**Rationale**: the listing has `startedAt` but no activity field (docs, S4 row 21). The transcript path
is S4 row 35. It decides nothing, so a wrong or missing value is harmless.

**S7 rules**: the spike records the exact mangling; if no stable path exists, last activity is always
none.

## R6: Port shape

**Decision**: `poll(order_id, handle)`, `cancel(order_id, handle)`,
`collect(order_id, handle, launch_description)` and `release(order_id, handle, launch_description)`. The order id travels with the handle, as in `launch`
and `lookup`. `collect` and `release` need the sealed repository, and get it from the sealed launch
description whose hash the core has just checked.

**Alternatives considered**: handle only, with the runner scanning receipts (a scan, and a receipt
becomes load-bearing); storing the repository in the receipt (a second, unhashed copy).

## R7: Recording things once

**Decision**: every run event (`run_finished`, `released`, `stop_unconfirmed`,
`teardown_incomplete`) is written with the store's `commit`, with the status unchanged, not with
`append_event`.

**Rationale**: `commit` checks and bumps the order version, so "read the events, see none, write one"
is atomic against every other writer, which `append_event` is not. No schema change: `events.type` is
free text.

## R8: Where the time limit lives

**Decision**: `launch_description.time_limit_seconds`, checked and defaulted in `seal_order` before
the hash is computed. It is counted from `approval.at`, the moment of dispatch.

**Alternatives considered**: a new top-level sealed field (wider change to the draft fields and the
store for the same guarantee).

## R9: Acceptance

**Decision**: a new test file, `acceptance/test_claude_local_observe_real.py`, run by the same wrapper
with a chosen target and runs file, as `task acceptance:claude-local-observe`. The wrapper's default
target becomes the 004 test file, so neither task pays for the other's sessions. The finished order is told to
write one file and not to commit. The cancel order is cancelled straight after dispatch, and the timeout
order has a 5-second limit observed as soon as it passes, so neither depends on a session blocking.
Both briefs ask for a long task (`sleep 600`, not pre-approved). Token usage is read just before each
stopping call.

**S7 rule**: if a background session answers its own unanswered prompt and ends (reads `done`) within
5 seconds, the timeout order gets a longer brief that needs only edits.
