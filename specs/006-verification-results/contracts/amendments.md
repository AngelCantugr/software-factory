# Amendments — contracts
started: 2026-12-22

## Applied

### A-001 · revision · FR-004 table (`../spec.md`)
date: 2026-12-22

#### was
```markdown
  | `pr` | predicate | never `pass` in this feature | `optional`: `skipped` `pr_optional`; `required`: `not_evaluated` `no_git_host` |
```

#### now
```markdown
  | `pr` | predicate | never `pass` in this feature | `optional`: `skipped` `pr_optional`; `required`: `not_evaluated` `no_git_host` |
  | `scope` | offending path, stored after `pr` (and after 007's `settings`), at most 100; one row when none offends or it cannot judge | every path that differs between `base_sha` and the head is neither protected nor a removed test file (008 FR-003 to FR-007), or `allow_paths` covers it (008 FR-008) | `fail` `protected_path_changed` or `test_removed` (the total offending stored as `found`), `invalid_predicate` or `check_error`; `not_evaluated` `branch_failed`, or `commits_failed` when `base_sha` is not an ancestor of the head | (amended: contracts A-001)
```

#### why
008 FR-001 adds the `scope` check kind: `sf` verification judges the tree difference for protected paths and removed tests, with the precedence of 008 FR-013.

### A-002 · revision · User Story 1, acceptance scenario 1 (`../spec.md`)
date: 2026-12-22

#### was
```markdown
   verification and 7 check rows are stored (`branch`, `commits`, `verify` 0, `task` T1, `task` T2,
   `report`, and `pr` as `skipped` with reason `pr_optional`), and one `delivered` event exists.
```

#### now
```markdown
   verification and 8 check rows are stored (`branch`, `commits`, `verify` 0, `task` T1, `task` T2,
   `report`, `pr` as `skipped` with reason `pr_optional`, and `scope` as `pass`), and one `delivered` event exists. (amended: contracts A-002)
```

#### why
008 FR-017: every verification gains at least one `scope` row.

### A-003 · revision · SC-002 (`../spec.md`)
date: 2026-12-22

#### was
```markdown
  list) + 1 (report) + 1 (pr), with `skipped` and `not_evaluated` rows present rather than omitted.
```

#### now
```markdown
  list) + 1 (report) + 1 (pr) + 1 (`settings`, only when the collected outputs report it; 007) + the `scope` rows (1, or 1 per offending path up to 100) (amended: contracts A-003), with `skipped` and `not_evaluated` rows present rather than omitted.
```

#### why
008 FR-012 appends `scope` rows. The `settings` row of 007 is named too, so that the formula equals the stored count.

### A-004 · revision · Closed sets, `kind` (`../data-model.md`)
date: 2026-12-22

#### was
```markdown
| `kind` | `branch`, `commits`, `verify`, `task`, `report`, `pr` |
```

#### now
```markdown
| `kind` | `branch`, `commits`, `verify`, `task`, `report`, `pr`, `scope` | (amended: contracts A-004)
```

#### why
008 FR-001 adds the `scope` check kind (schema version 4, 008 FR-016).

### A-005 · revision · Closed sets, `reason` (`../data-model.md`)
date: 2026-12-22

#### was
```markdown
| `reason` | `branch_mismatch`, `branch_missing`, `too_few_commits`, `base_not_ancestor`, `wrong_exit_code`, `timed_out`, `not_started`, `invalid_predicate`, `task_absent`, `task_unchecked`, `task_file_absent`, `report_missing`, `report_empty`, `unsafe_path`, `check_error`, `branch_failed`, `commits_failed`, `no_git_host`, `pr_optional` |
```

#### now
```markdown
| `reason` | `branch_mismatch`, `branch_missing`, `too_few_commits`, `base_not_ancestor`, `wrong_exit_code`, `timed_out`, `not_started`, `invalid_predicate`, `task_absent`, `task_unchecked`, `task_file_absent`, `report_missing`, `report_empty`, `unsafe_path`, `check_error`, `branch_failed`, `commits_failed`, `no_git_host`, `pr_optional`, `protected_path_changed`, `test_removed` |
```

#### why
008 FR-005 and FR-007 add two reasons. This row was edited with the `scope` implementation (008 T039, T040), because the tests read it.

### A-006 · revision · Reason-to-kinds table, `scope` reasons (`../data-model.md`)
date: 2026-12-22

#### was
```markdown
| `unsafe_path` | `task`, `report` | `fail` |
```

#### now
```markdown
| `unsafe_path` | `task`, `report` | `fail` |
| `protected_path_changed`, `test_removed` | `scope` | `fail` | (amended: contracts A-006)
```

#### why
008 FR-005 and FR-007: the two reasons appear on `scope` rows only.

### A-007 · revision · Reason-to-kinds table, `branch_failed` and `commits_failed` (`../data-model.md`)
date: 2026-12-22

#### was
```markdown
| `branch_failed`, `commits_failed` | `commits`, `verify`, `task`, `report` | `not_evaluated` |
```

#### now
```markdown
| `branch_failed`, `commits_failed` | `commits`, `verify`, `task`, `report`, `scope` | `not_evaluated` | (amended: contracts A-007)
```

#### why
008 FR-013: `scope` is `not_evaluated` `branch_failed` when `branch` failed, and `commits_failed` when `base_sha` is not an ancestor of the head. The Precedence table is unchanged; 008 FR-013 gives the precedence for `scope`.

### A-008 · revision · `ref`, `found` and `needed` (`../data-model.md`)
date: 2026-12-22

#### was
```markdown
`ref` is the `verify` index (as text), the task id as sealed, or NULL. `found` and `needed` are set for
`commits` (and nowhere else). `exit_code` and `duration_ms` are set for `verify` rows that ran.
```

#### now
```markdown
`ref` is the `verify` index (as text), the task id as sealed, the escaped path of a `scope` `fail` row that
names one (008 FR-012), or NULL. `found` and `needed` are set for `commits`; `found` is also set on the
`scope` `fail` rows that name a path (the total number of offending paths). Neither is set anywhere else.
`exit_code` and `duration_ms` are set for `verify` rows that ran. (amended: contracts A-008)
```

#### why
008 FR-012: a `scope` `fail` row stores the offending path in `ref` and the total number of offending paths in `found`.

### A-009 · revision · Derived state, row count (`../data-model.md`)
date: 2026-12-22

#### was
```markdown
| row count of a verification | 1 + 1 + `verify` entries (or 1 if not a list) + task ids (or 1 if not a list) + 1 + 1 |
```

#### now
```markdown
| row count of a verification | 1 + 1 + `verify` entries (or 1 if not a list) + task ids (or 1 if not a list) + 1 + 1, + 1 `settings` row when the outputs report it (007), + the `scope` rows (1, or 1 per offending path up to 100) | (amended: contracts A-009)
```

#### why
Same change as A-003.
