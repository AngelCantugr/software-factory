# Research: Verification and Result Storage

Each item: decision, rationale, alternatives. Nothing here needs a paid spike; the one external
dependency (git plumbing) is exercised on real temporary repositories before anything calls it.

## R1: Schema version 2 and the forward migration

**Decision**: `SCHEMA_VERSION = 2`. A fresh store creates all tables. `_ensure_ready` migrates a store
whose `user_version` is 1 inside the same `BEGIN EXCLUSIVE` it already uses: create the three tables,
the indexes and the triggers, then `PRAGMA user_version = 2`, then `COMMIT`. A store above 2 stays
`STORE_SCHEMA_UNSUPPORTED`; one below 1, or any other mismatch, stays `STORE_CORRUPT`. DDL and
`user_version` are transactional in SQLite, so a failure rolls back to version 1, unchanged (FR-011).

**Rationale**: 002 already refuses a newer version, so the old build refuses a v2 file with no change.
One exclusive transaction means two processes opening a v1 file at once migrate it once.

**Alternatives**: a separate migration command (a human step, and the gateway would hit a half-migrated
file); `ALTER TABLE` on existing tables (nothing existing changes).

**Frozen v1**: `_schema()` is split into `_SCHEMA_V1` (the current statement list, frozen) and
`_SCHEMA_V2` (the additions). A fresh store runs both; a version 1 store runs only the second. Tests build
genuine v1 files from `_SCHEMA_V1` with `user_version = 1`.

**Tests**: fault points `migrate:before` and `migrate:after`; a v1 file with 1,000 orders in every
status compared row for row before and after (SC-006); two concurrent openers.

## R2: One commit for verification, checks, status and event

**Decision**: `SqliteStore.commit` gains an optional `verification=` argument, like `request=`. When
given, in the same transaction and after the version check: insert the `verifications` row and every
`verification_checks` row, delete the `verify_claims` row for the order, then the existing status
update and event insert. The event type must be `delivered` or `partial` and the status change
`running -> delivered|partial`, else `STORE_IMMUTABLE` (as `late_handle` is checked today). The claim
is deleted `WHERE order_id = ? AND token = ?` and one row must go, else the commit raises
`StoreConflict` (the claim fence of R3); an existing verification is the same path, so a stale holder
re-reads and finds the stored verdict instead of surfacing an error.

Two triggers hold the invariants in the store, as 002 does: an update that sets an order to
`delivered` or `partial` is refused unless a `verifications` row with that outcome exists, and an
insert into `verification_checks` is refused unless the order is `running`.

**Rationale**: 002's seam is "one `commit` per event"; this keeps it. A kill at any point leaves either
the old state or the whole new one (SC-003). The version check is what makes a concurrent cancel win.

**Alternatives**: a separate `commit_verification` method (a second write path to keep in step with
`commit`'s checks); writing checks first and the status after (a crash between them is exactly the
state 002 removed).

## R3: The claim, its identity, and takeover

**Decision**: `verify_claims(order_id PRIMARY KEY, token, holder_pid, holder_started_at, claimed_at,
command_pgid, command_started_at)`. `token` is a random per-call value (as the dispatch marker's
`process_token`). `claim_verification(order_id, holder, now, dead)` runs in one `BEGIN IMMEDIATE`:
re-read the order; refuse unless `running`, `run_finished` present and no verification; if a claim row
exists and `dead` (a decision computed by the core **before** the transaction, for the row it just
read, and re-confirmed here by comparing the row's token) is not true, raise `VERIFY_IN_PROGRESS`;
otherwise insert or replace the row. Nothing blocks or spawns inside the transaction.

Liveness and stopping sit behind the `Verifier` port (`holder_alive`, `stop_group`), so the core does no
process I/O (constitution IV) and the takeover tests can use a fake. A holder is **gone** when no
process has its pid and start time; an in-process holder (same pid as the caller) is judged from a set
of live tokens, never by signal, so a leaked claim of a thread that died is dead. Start time comes from
`/proc/<pid>/stat` field 22 or, on macOS, `ps -o lstart= -p <pid>` with `LC_ALL=C TZ=UTC`; both reads
live in `process_identity.py`, which `core.py` and the adapter import (it moves `core._pid_start`).

Takeover rule, every case: a claim whose holder is gone is taken over. A claim whose holder is alive
and older than `claim_seconds` (4000) is taken over only after `stop_group(command_pgid,
command_started_at)` stops the recorded command group and the leftover checkout is removed. Only that
recorded group is signalled, and only if its start time is readable and matches; the holder's own
group, and any pid whose start time cannot be read, are never signalled.

Fencing: the verification commit deletes the claim `WHERE order_id AND token` and requires one row. A
stale holder whose claim was taken over, or whose claim was removed by a refusal, loses with
`StoreConflict`; the core re-reads, a stored verification wins, and no error or second verdict
surfaces. `release_claim(order_id, token)` matches the token too.

**Rationale**: the spec's FR-009, the Codex note on it, and the review finding that a holder's process
group is not its commands' group (`start_new_session=True`).

**Alternatives**: a lock file (state outside the store); holding `BEGIN IMMEDIATE` across the commands
(blocks every writer for up to an hour); signalling the holder's group (hits the gateway or Angel's shell).

**Tests** (subprocess holders, as `tests/support/procs_kill.py`; an in-process fault cannot model a dead
holder): dead holder taken over; live holder under the limit refused; live holder over the limit has its
command group stopped, a sibling in the holder's group survives, and the stale holder's later commit
loses; unreadable start time is never signalled; two threads of one process.

## R4: Where verify gets the repository and the branch

**Decision**: the sealed request's `repo` (an absolute path for `claude@local`; the core does not parse
`launch_description.args`) and `base_sha` identify the repository and the base; `collect` gives the
branch (`Outputs.branch`) and whether a checkout exists. `checkout is None` is `OUTPUTS_UNAVAILABLE`.
The verifier reads git in `repo`, where the order's worktree branch lives.

**Rationale**: keeps the core free of runner kinds (constitution IV) and uses what 005 already returns.
If a later runner's repo is not a local path, the `Verifier` for that placement gets its own facts; the
port takes `repo` as an opaque string.

**Alternatives**: reading `args.repo` in the core (runner-specific); trusting the predicate's `branch`
alone (it is checked against `Outputs.branch`, which the factory composes).

## R5: Running commands, the throwaway checkout, and the trust it needs

**Decision**: the throwaway checkout is a shared clone, not a worktree: `git clone --shared
--no-checkout <repo> <root>/<order_id>/<token>` then `git checkout --detach <head_sha>` inside it. Every
adapter git call runs with the 005 hooks-off approach (`core.hooksPath` set to `/dev/null` **and** the
configuration-defined `hook.*` entries disabled, as `claude_local_control._hooks_off` does),
`core.fsmonitor=false`, `GIT_TERMINAL_PROMPT=0`, `GIT_CONFIG_NOSYSTEM=1`, and a timeout (30 s for
reads, 120 s for the clone and checkout). A clone writes no admin state into the user's repository, so
cleanup is only removing the directory, no repository lock is needed, and a runner-written `git
config`, `git branch` or `git tag` inside the checkout cannot change the user's repository. The
objects are shared by alternates, so the clone costs almost nothing.

Each sealed `cmd` is split with `shlex.split` (a `ValueError`, an empty argv or a non-string is
`invalid_predicate`, decided before any checkout is made) and run with `subprocess.Popen(argv,
cwd=<clone>, env={PATH, HOME, USER}, stdin/stdout/stderr=DEVNULL, start_new_session=True,
shell=False)`. `PATH` keeps only absolute entries (no `''` or `.`), so a runner-written executable at the
checkout root cannot shadow the sealed program. The wait is sliced (0.25 s) against the seconds left,
counted on the injected wall clock; at the limit, and after **every** command (also an exit 0 that left
background children), `os.killpg(pgid, SIGKILL)` runs, ignoring "no such process". The group id and its
start time are written to the claim row (through `record_command_group`) before the wait. The exit
code is `returncode` (negative for a signal); `FileNotFoundError` or `PermissionError` on start is
`not_started`.

Failures: a clone or checkout that cannot be made (disk full, a lock) is not a verdict; the adapter
raises, the core refuses `OUTPUTS_UNAVAILABLE`, stores nothing and releases the claim. A failure while
removing the directory in the `finally` is swallowed after the results exist. `<SF_VERIFY_ROOT>` is opened
with `safe_paths` semantics as the runner root is (absolute, not a symlink, owned by the user, 0700,
`realpath`'d); removal uses `shutil.rmtree` only where `rmtree.avoids_symlink_attacks` is true, else an
fd-relative walk, because commands can plant symlinks. Every claim first sweeps directories under the
root that belong to orders with no live claim, and removes empty `<order_id>` parents.

**Trust**: verification runs code the runner wrote, as Angel, with the real `HOME` (needed by test
runners for caches and configuration). That is the same order of trust as the order itself; the plan
justifies it in Complexity Tracking, and a sandbox adapter is the later fix.

**Alternatives**: `git worktree` (races the per-repository lock launch and release take, writes admin
state into the user's repository, and shares its config and refs with runner-written code); a copy
(loses the exact-commit guarantee); a sandbox (does not exist yet); capturing output (out of scope).

## R6: Reading facts from git

**Decision** (all `git -C <repo>` with the same environment and no shell; paths are validated first:
no NUL, backslash, leading `/` or `..` component):

| Fact | Command |
|---|---|
| branch resolves | `rev-parse --verify --quiet refs/heads/<branch>^{commit}` |
| base is an ancestor | `merge-base --is-ancestor <base> <head>` (exit 0 or 1; other exits are `check_error`) |
| commits past base | `rev-list --count <base>..<head>` |
| file kind and size at head | `ls-tree -l <head> -- <path>` (mode `100644`/`100755` blob; `120000` symlink and trees are `unsafe_path`; missing is absent) |
| file content | `cat-file -p <head>:<path>`, read up to 1 MiB; more is `check_error` |

**Rationale**: plumbing commands have stable output and need no checkout; `ls-tree` answers the
symlink and directory cases without following anything.

**Alternatives**: reading files from the throwaway checkout (a symlink would be followed); a git
library (a new dependency).

## R7: Row order, reason codes and the decision function

**Decision**: `verification_checks.evaluate(predicate, branch, repo, base_sha, verifier, budget)` is the
one signature (the collected `Outputs.branch` is an input; there is no separate `Facts` type). It is
pure over the `Verifier` port, so the default suite runs it on `FakeVerifier`. Rows come in the order
`branch`, `commits`, each `verify`, each `task`, `report`, `pr`, `seq` from 1. Reason codes are the closed
set in `data-model.md`, which the tests iterate, and the precedence table there is the single rule for
what an earlier failure does to a later row. `verifier.run_commands` raises only when the throwaway checkout cannot be made; that is
`OUTPUTS_UNAVAILABLE` with nothing stored (R5), never a verdict. A command that cannot start is a
returned `not_started` result. A git read that raises is `check_error` on its own row.

**Rationale**: one table drives code and tests (constitution VII); purity makes the seeded sweep and the
S3 replay cheap. The sweep generates fake repository facts (head present or absent, ancestry, counts,
file kinds), and PR 3 adds a small seeded sweep on real repositories.

## R8: Teardown amendment

**Decision**: in `teardown_order` (005 FR-014): accept `delivered` and `partial` with a handle and no
`released` event (stop = false, as for a finished run); refuse a `running` order with no stored
verification with `INVALID_TRANSITION`. `cancel_order` is unchanged and is the way out for a
permanently missing checkout.

**Rationale**: closes the stuck-`running` race found in review. A verify in progress holds a claim, so
teardown of a `running` order is refused whether or not it is claimed.

**Alternatives**: letting verify judge from the branch with no checkout (then `collect` could not
commit leftovers, and the spec's `OUTPUTS_UNAVAILABLE` would have no meaning).
