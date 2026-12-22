# Data Model: Scope Check

## `deliverable_predicate.allow_paths` (sealed)

A list of strings, in the order given. Absent means `[]`. Validation is FR-009; matching is FR-008.
`sf order new` always writes the field. Drafts made without it stay valid.

## `Change` (port value, `verifier.py`)

| Field | Type | Meaning |
|---|---|---|
| `path` | `str` | Repository-relative, decoded with `surrogateescape` |
| `base_mode` | `str` | Git mode at `base_sha`; `000000` when absent |
| `head_mode` | `str` | Git mode at `head_sha`; `000000` when absent |

A mode starting `100` is a regular file.

## `scope` rows (`verification_checks`, kind `scope`)

Appended after `pr` and after `settings` when present.

| Case | Rows | `outcome` | `reason` | `ref` | `found` |
|---|---|---|---|---|---|
| nothing offends | 1 | `pass` | null | null | null |
| offending paths | 1 per path, at most 100 | `fail` | `protected_path_changed` or `test_removed` | escaped path | total offending |
| `branch` failed | 1 | `not_evaluated` | `branch_failed` | null | null |
| invalid `allow_paths` | 1 | `fail` | `invalid_predicate` | null | null |
| base not an ancestor | 1 | `not_evaluated` | `commits_failed` | null | null |
| git read error | 1 | `fail` | `check_error` | null | null |

The cases after the first two are listed in precedence order (`branch_failed`, `invalid_predicate`,
`commits_failed`, `check_error`). Rows are sorted by the raw path's
bytes. `needed`, `exit_code` and `duration_ms` are always null.

## Schema version 4

`verification_checks.kind` admits `scope`. No column, table or index changes. Existing rows are
copied unchanged (research R6).
