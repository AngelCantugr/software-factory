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

**Tests**: fault points `migrate:before` and `migrate:after`; a v1 file with 1,000 orders in every
status compared row for row before and after (SC-006); two concurrent openers.

## R2: One commit for verification, checks, status and event

**Decision**: `SqliteStore.commit` gains an optional `verification=` argument, like `request=`. When
given, in the same transaction and after the version check: insert the `verifications` row and every
`verification_checks` row, delete the `verify_claims` row for the order, then the existing status
update and event insert. The event type must be `delivered` or `partial` and the status change
`running -> delivered|partial`, else `STORE_IMMUTABLE` (as `late_handle` is checked today).

**Rationale**: 002's seam is "one `commit` per event"; this keeps it. A kill at any point leaves either
the old state or the whole new one (SC-003). The version check is what makes a concurrent cancel win.

**Alternatives**: a separate `commit_verification` method (a second write path to keep in step with
`commit`'s checks); writing checks first and the status after (a crash between them is exactly the
state 002 removed).

## R3: The claim and takeover

**Decision**: `verify_claims(order_id PRIMARY KEY, holder_pid, holder_started_at, claimed_at)`.
`claim_verification(order_id, holder, now, is_dead)` runs in one `BEGIN IMMEDIATE`: re-read the order;
refuse unless `running`, `run_finished` present and no verification; if a claim row exists and
`is_dead(row)` is false, raise `VERIFY_IN_PROGRESS`; otherwise insert or replace the row. `is_dead` is a
cheap function from the core (no blocking inside the transaction).

A holder is gone when no process has that pid, or the pid's start time differs from
`holder_started_at`. Start time comes from `/proc/<pid>/stat` field 22 (the same read the dispatch
marker uses, `core._pid_start`); on macOS from `ps -o lstart= -p <pid>`. Where start time cannot be read,
the holder counts as alive until the claim is older than 4000 s; then the core signals the holder
(`SIGKILL` to its process group, ignoring "no such process") and removes the leftover checkout before
taking over, so age alone never frees a live holder (spec FR-009).

**Rationale**: the spec's FR-009 and the Codex review of the spec. Reusing the dispatch marker's
identity pair avoids a second liveness idea.

**Alternatives**: a lock file (state outside the store); SQLite `BEGIN IMMEDIATE` held across the
commands (blocks every other writer for up to an hour).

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

## R5: Running commands, and the trust it needs

**Decision**: `git -c core.hooksPath=/dev/null worktree add --detach <root>/<order_id>/<token> <head_sha>`
(hooks off, as 005's commit), then each sealed `cmd` split with `shlex.split` and run with
`subprocess.Popen(argv, cwd=<worktree>, env={PATH,HOME,USER}, stdin=DEVNULL, stdout=DEVNULL,
stderr=DEVNULL, start_new_session=True, shell=False)`. The wait is bounded by
`min(command limit, time left of the total)`; on timeout `os.killpg(pgid, SIGKILL)` then wait. Exit
code is `returncode` (negative for a signal). A `FileNotFoundError` or `PermissionError` on start is
`not_started`; an empty argv is `invalid_predicate`. The worktree is removed in a `finally`
(`git worktree remove --force`, then the directory if still there, never `prune`, never the branch).

**Rationale**: matches 004/005's subprocess rules, kills the whole group so a hung test runner's
children go too, and keeps output out of the factory entirely. The risk (runner-written code runs as
Angel with `HOME`) is the same order of trust as the order itself and is named in the spec; the plan
justifies it against principle V in Complexity Tracking.

**Alternatives**: a sandbox (no sandbox adapter exists; it is the placements feature); a copy of the
tree instead of a worktree (loses the exact-commit guarantee and is slower); capturing a bounded tail
of output (secret-handling rules the spec puts out of scope).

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

**Decision**: `verification_checks.evaluate(predicate, facts, run_commands)` is pure: it takes the
sealed predicate dict, a `Facts` reader and a command runner callable, and returns `(outcome,
rows)`. Rows are produced in the order `branch`, `commits`, each `verify`, each `task`, `report`, `pr`,
with `seq` from 1. Reason codes are a closed set in one table (`data-model.md`) that the tests iterate.
The invalid-predicate rules are checked first, per part, and an earlier `fail` turns later rows into
`not_evaluated` with that check's reason (`branch_failed`, `commits_failed`) except where the part is
itself invalid and nothing earlier failed.

**Rationale**: one table drives code and tests (constitution VII); purity makes the seeded sweep and the
S3 replay cheap.

## R8: Teardown amendment

**Decision**: in `teardown_order` (005 FR-014): accept `delivered` and `partial` with a handle and no
`released` event (stop = false, as for a finished run); refuse a `running` order with no stored
verification with `INVALID_TRANSITION`. `cancel_order` is unchanged and is the way out for a
permanently missing checkout.

**Rationale**: closes the stuck-`running` race found in review. A verify in progress holds a claim, so
teardown of a `running` order is refused whether or not it is claimed.

**Alternatives**: letting verify judge from the branch with no checkout (then `collect` could not
commit leftovers, and the spec's `OUTPUTS_UNAVAILABLE` would have no meaning).
