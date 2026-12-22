# Contract: `sf` changes

Only the differences from `specs/007-order-cli/contracts/cli.md`. Exit codes do not change.

## `sf order new ... [--allow-path P]...`

- Repeatable, one value each. P is the raw repository-relative path.
- Refusal: `INVALID_FIELD` with `field=allow_paths`, before any order or event exists, for a value
  FR-009 refuses, or one naming a directory at `base_sha` without a trailing `/`.
- The directory test is `git cat-file -t <base_sha>:<entry>` answering `tree`, through `cli._git`.
- Added output line: `allow_paths=<entries>`.

## `sf order seal ID`

- Added output line: `allow_paths=<entries>`, read back from the sealed request.

## How `<entries>` is printed

A small list type that `cli._plain` recognises before its JSON rendering of lists.

- Each entry escaped (research R7), uncut, separated by one space.
- An empty list prints `allow_paths=[]`. No entry can print as `[]`, because `[` is escaped.
- With `--json`, `allow_paths` is an array of the escaped strings.

## `sf order status ID`

For a verified order with failing `scope` rows, after the `checks_*` lines:

```text
scope_fail_1=protected_path_changed .github/workflows/ci.yml
scope_fail_2=test_removed tests/test_a.py
scope_more=+140 more
```

A failing row with no path prints its reason alone (`scope_fail_1=check_error`) and no `scope_more`.
A `not_evaluated` row has no line; it shows in `checks_not_evaluated`.

At most 10 `scope_fail_N` lines, in row order. `scope_more` appears only when `found` exceeds the
lines shown, and N is `found` minus that number. With `--json` they are keys of the same names.
