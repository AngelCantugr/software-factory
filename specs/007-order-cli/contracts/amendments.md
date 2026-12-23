# Amendments — contracts
started: 2026-12-21

## Applied

### A-001 · revision · sf order new --intent
date: 2026-12-21
issue: PR #53 Codex P1

#### was
```markdown
| `sf order new --intent T (--brief T \| --from P) [--runner R] [--model M] --verify C... [--time-limit S]` | `create_order` | `order_id`, `status=draft`, `base_sha`, `uncommitted_changes` | `MISSING_FIELD(intent\|brief\|verify\|model)`, `UNSUPPORTED_SOURCE`, `INVALID_SOURCE`, `SOURCE_NOT_FOUND`, `SOURCE_TOO_LARGE`, `INVALID_FIELD(repo)` |
```

#### now
```markdown
| `sf order new --intent T (--brief T \| --from P) [--runner R] [--model M] --verify C... --report P [--time-limit S]` | `create_order` (predicate: `branch`, `min_commits_past_base: 1`, `verify`, `tasks: []`, `report_path` from `--report`, `pr: optional`) | `order_id`, `status=draft`, `base_sha`, `uncommitted_changes` | `MISSING_FIELD(intent\|brief\|verify\|report\|model)`, `UNSUPPORTED_SOURCE`, `INVALID_SOURCE`, `SOURCE_NOT_FOUND`, `SOURCE_TOO_LARGE`, `INVALID_FIELD(repo)` |
```

#### why
Spec 006's verifier checks a predicate's tasks list and report_path on every order and marks either one invalid_predicate when absent, so orders placed through sf order new could end partial at best (Codex P1 on PR 53); spec.md FR-003 was revised to match (A-001 there). Angel chose "Add a --report option to order new" on 2026-12-21.

### A-002 · revision · `{"permissions": {"deny": ["Bash(sf:*)", "Bash(git push:*)"]}}` in canonical JSON bytes.
date: 2026-12-22

#### was
```markdown
   `{"permissions": {"deny": ["Bash(sf:*)", "Bash(git push:*)"]}}` in canonical JSON bytes.
```

#### now
```markdown
   `{"permissions": {"allow": ["Edit(/work/**)"], "deny": ["Bash(sf:*)", "Bash(git push:*)", "CronCreate", "Monitor", "ScheduleWakeup"]}}` in canonical JSON bytes.
```

#### why
FR-011 (A-006) changed what the constant must allow and deny.

### A-003 · revision · sf order status ID
date: 2026-12-22

#### was
```markdown
| `sf order status ID` | `resolve` or `observe_order` (actor `core`, the only actor they accept), `verify_order`, `teardown_order` as the status calls for | `order_id`, `status`, `last_event`, `last_event_at`, check counts by outcome once verified, `teardown` (`done`, `refused:<code>`, `n/a`) | `ORDER_NOT_FOUND` |
```

#### now
```markdown
| `sf order status ID` | `resolve` or `observe_order` (actor `core`, the only actor they accept), `verify_order`, `teardown_order` as the status calls for | `order_id`, `status`, `last_event`, `last_event_at`, `run` while the order stays `running` (`running`, `waiting`, `finished`, `unknown`, `unreadable`), check counts by outcome once verified, `teardown` (`done`, `refused:<code>`, `n/a`) | `ORDER_NOT_FOUND` |
```

#### why
FR-005 (A-005): an order stopped at a prompt looked the same as one at work.

### A-004 · revision · sf order new
date: 2026-12-22

#### was
```markdown
| `sf order new --intent T (--brief T \| --from P) [--runner R] [--model M] --verify C... --report P [--time-limit S]` | `create_order` (predicate: `branch`, `min_commits_past_base: 1`, `verify`, `tasks: []`, `report_path` from `--report`, `pr: optional`) | `order_id`, `status=draft`, `base_sha`, `uncommitted_changes` | `MISSING_FIELD(intent\|brief\|verify\|report\|model)`, `UNSUPPORTED_SOURCE`, `INVALID_SOURCE`, `SOURCE_NOT_FOUND`, `SOURCE_TOO_LARGE`, `INVALID_FIELD(repo)` | (amended: A-001)
```

#### now
```markdown
| `sf order new --intent T (--brief T \| --from P) [--runner R] [--model M] --verify C... --report P [--time-limit S] [--allow-path P]...` | `create_order` (predicate: `branch`, `min_commits_past_base: 1`, `verify`, `tasks: []`, `report_path` from `--report`, `pr: optional`, `allow_paths` from `--allow-path` in the given order) | `order_id`, `status=draft`, `base_sha`, `uncommitted_changes`, `allow_paths` (each entry escaped as 008 FR-012 sets out, uncut, separated by one space, `[]` when empty; an array with `--json`) | `MISSING_FIELD(intent\|brief\|verify\|report\|model)`, `UNSUPPORTED_SOURCE`, `INVALID_SOURCE`, `SOURCE_NOT_FOUND`, `SOURCE_TOO_LARGE`, `INVALID_FIELD(repo\|allow_paths)` | (amended: A-001, A-004)
```

#### why
008 FR-011: `order new` takes `--allow-path`, repeatable, stores the values as the predicate's `allow_paths` (008 FR-010), refuses an invalid one before any order exists, and lists what it stored.

### A-005 · revision · sf order seal ID
date: 2026-12-22

#### was
```markdown
| `sf order seal ID` | `seal_order` | `order_id`, `status=sealed`, `request_hash` | the core's seal refusals |
```

#### now
```markdown
| `sf order seal ID` | `seal_order` | `order_id`, `status=sealed`, `request_hash`, `allow_paths` (read back from the sealed request, printed as for `order new`) | the core's seal refusals | (amended: A-005)
```

#### why
008 FR-011: `order seal` prints the sealed `allow_paths`, an empty list shown explicitly, so the operator sees what was sealed.

### A-006 · revision · FR-006 (`../spec.md`)
date: 2026-12-22

#### was
```markdown
- **FR-006**: Every command MUST print only fixed fields built from ids and structured data (order
  id, status, event type and time, request hash, check counts by outcome, refusal code), never
  runner, transcript or command output (constitution V). With `--json` the same fields MUST be
  printed as one JSON object.
```

#### now
```markdown
- **FR-006**: Every command MUST print only fixed fields built from ids and structured data (order (amended: contracts A-006)
  id, status, event type and time, request hash, check counts by outcome, refusal code, and each
  `allow_paths` entry that `order new` and `order seal` print, escaped as 008 FR-012 sets out but
  not cut), never runner, transcript or command output (constitution V). With `--json` the same
  fields MUST be printed as one JSON object.
```

#### why
008 FR-011 has `order new` and `order seal` print operator-given paths; FR-006 admits each as a fixed field only in its escaped form (008 FR-012).

### A-007 · revision · sf order status ID
date: 2026-12-22

#### was
```markdown
| `sf order status ID` | `resolve` or `observe_order` (actor `core`, the only actor they accept), `verify_order`, `teardown_order` as the status calls for | `order_id`, `status`, `last_event`, `last_event_at`, `run` while the order stays `running` (`running`, `waiting`, `finished`, `unknown`, `unreadable`), check counts by outcome once verified, `teardown` (`done`, `refused:<code>`, `n/a`) | `ORDER_NOT_FOUND` | (amended: A-003)
```

#### now
```markdown
| `sf order status ID` | `resolve` or `observe_order` (actor `core`, the only actor they accept), `verify_order`, `teardown_order` as the status calls for | `order_id`, `status`, `last_event`, `last_event_at`, `run` while the order stays `running` (`running`, `waiting`, `finished`, `unknown`, `unreadable`), check counts by outcome once verified, then for failing `scope` rows `scope_fail_1` to `scope_fail_10` (in row order: the reason and the escaped path, or the reason alone for a row without a path) and `scope_more` (`+N more`, N being `found` minus the lines shown, only when above 0), `teardown` (`done`, `refused:<code>`, `n/a`) | `ORDER_NOT_FOUND` | (amended: A-003, A-007)
```

#### why
008 FR-015: `order status` names the reason and path of each failing `scope` row. A `not_evaluated` row has no line; it is counted in `checks_not_evaluated`.

### A-008 · revision · FR-006 (`../spec.md`)
date: 2026-12-22

#### was
```markdown
  `allow_paths` entry that `order new` and `order seal` print, escaped as 008 FR-012 sets out but
  not cut), never runner
```

#### now
```markdown
  `allow_paths` entry that `order new` and `order seal` print, escaped as 008 FR-012 sets out but
  not cut, and the path of each failing `scope` row that `order status` prints, escaped and cut at
  200 bytes as 008 FR-012 sets out; amended: contracts A-008), never runner
```

#### why
008 FR-015 has `order status` print the offending path, which the session may have named; FR-006 admits it only in the escaped, bounded form of 008 FR-012.

### A-009 · revision · Out of Scope (`../spec.md`)
date: 2026-12-22

#### was
```markdown
- The `scope` check kind for protected paths and deleted tests (spec 008).
```

#### now
```markdown
- Retired: the `scope` check kind for protected paths and deleted tests is built by spec 008. (amended: contracts A-009)
```

#### why
008 builds the `scope` check kind, so the entry no longer holds.
