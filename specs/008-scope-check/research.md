# Research: Scope Check

Checked 2026-12-22 on the operator Mac (git 2.56.1).

## R1: Reading the net difference

**Decision**: `git diff-tree -r -z --no-renames --full-index --ignore-submodules=none --end-of-options <base> <head>`,
through the adapter's existing `_read` (hooks off, `--literal-pathspecs`, `--no-replace-objects`).

**Spike** (scratch repository): each record gives old mode, new mode, status and the raw path.

| Change | Reported as |
|---|---|
| rename `web.test.ts` to `web.spec.ts` | `D web.test.ts` + `A web.spec.ts`, also with `diff.renames=true` |
| file replaced by a symlink | `T`, `100644` to `120000` |
| executable bit | `M`, `100644` to `100755` |
| new symlink `.claude` | `A .claude`, mode `120000` |
| new gitlink | `A sub`, mode `160000`, also with `diff.ignoreSubmodules=all` |

**Alternatives**: `git diff` (porcelain, configuration changes its output); two `ls-tree` listings
(reads the whole tree twice).

**Note**: macOS refuses a non-UTF-8 file name on disk, so the adapter test for one builds the tree
with `git mktree`.

## R2: Reading whether a named path existed at base

**Decision**: the port gains one method, `changes(repo, base, head)`. For FR-004(b), only a changed
path can offend, so the check asks the existing `file_kind(repo, base_sha, argument)` only for the
arguments that equal a changed path ignoring case. Any answer but `absent` means the argument existed
at base, and so does a changed path equal to it ignoring case whose base mode is not `000000` (a
command that spells `Scripts/verify.sh` still runs on macOS). The diff alone is not enough: a case-variant copy is added while the named file is
unchanged.

## R3: The seal covers `allow_paths`

**Confirmed in code**: `hashing.request_hash` serializes every field of the request, and the seal
builds `deliverable_predicate` as `{"branch": ..., **draft}`. `core._scan_draft` reads only
`verify`, and no step refuses an unknown predicate key.

A non-UTF-8 value (a surrogate from `argv`) would raise inside `request_hash`, so validation runs
before the order is created and again at seal.

## R4: What a `claude@local` session can change

**From the Claude Code docs** (`permission-modes.md`, "Protected paths"), not tried live:

- In `dontAsk`, writes to protected paths are denied whatever the allow rules say. These include
  `.claude`, `.husky`, `.pre-commit-config.yaml` and the lefthook files.
- `rm` and `mv` are neither read-only commands nor covered by an `Edit(...)` rule, so they are
  denied. This supports the spec's assumption about test removal.
- `.github/workflows/`, `conftest.py` and `Makefile` are not protected paths. So `scope` is the
  only guard for them, and the acceptance run's workflow edit is possible.

**Consequence**: `scope` is a second layer for `.claude` and `.husky` on `claude@local`, and the
only layer for the rest and for other runners.

**Found while reading**: lefthook also reads `.lefthook.yml` and `.lefthook.yaml`; FR-003 now lists
them. Its `.toml` and `.json` variants were not checked and are not listed.

## R5: Uncommitted work enters the diff

`collect` runs `git add -A` and commits leftovers (`claude_local_control._commit_leftovers`), so an
untracked, unignored file the session left is judged like any other change. This is wanted. An
ignored file is not committed and not judged; it is also not delivered.

## R6: Store migration

**Decision**: schema version 4 rebuilds `verification_checks` with the kind `scope`, the same way
version 3 admitted `settings`. Version 3's statements freeze their own kind list first, so widening
the live list cannot change them. The chain becomes 1: v2+v3+v4, 2: v3+v4, 3: v4.

**Effect to know about**: `sf` on the operator Mac is an editable install. The first `sf` command
run on the new code migrates the real store (backup `.v3.bak`). Code from before this change then
refuses the store.

## R7: How the paths are printed

**Decision**: `scope.escape` turns every byte outside `[A-Za-z0-9._/@+-]` into `\xNN`. Stored `ref`
values are escaped and cut at 200 characters; `order new` and `order seal` print entries escaped and
uncut. Matching always uses the raw path.

**`order status`**: `_print` writes `key=value` lines and renders a list as JSON, which would double
every backslash. So the failing rows are separate keys, `scope_fail_1` to `scope_fail_10`, then
`scope_more=+N more`.
