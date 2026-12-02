# Amendments — 002-factory-database
started: 2026-12-02

## Applied

### A-001 · deviation · than block forever
date: 2026-12-02
issue: PR #12 review (Codex P2, reviewer)
impact: FR-007 only; tasks T142-T145 already built this way, nothing to regenerate.

#### was
```markdown
  than block forever, and so MUST a writer whose update keeps losing to a newer `version` after 5 re-reads under one overall deadline of the same length; `STORE_BUSY` writes nothing, not even a `dispatch_refused` event, and sits outside the FR-019 check order of 001.
```

#### now
```markdown
  than block forever, and so MUST a writer whose update keeps losing to a newer `version` after 5 re-reads under one overall deadline of the same length. The deadline is checked between attempts, so an attempt that starts before it may wait one further store timeout; the wait is bounded by the 5 attempts, not by the deadline alone. `STORE_BUSY` writes nothing, not even a `dispatch_refused` event, and sits outside the FR-019 check order of 001.
```

#### why
The store applies wait_seconds as SQLite's per-connection busy timeout, so honouring one overall deadline across retries needs a per-call timeout in the store API. At review the owner accepted the bounded behaviour (five attempts at most) over widening the store API.

### A-002 · deviation · | `attempts` |
date: 2026-12-02
issue: PR #10 review
impact: data-model.md only; no task or test asserts a trigger for these rules.

#### was
```markdown
| `attempts` | `order_id` | `consumed_at`, `marker` (JSON `{pid, process_token, started_at, pid_start}` or NULL) | one per order (`ALREADY_DISPATCHED`); the marker is set only by the `dispatched` commit and cleared by `clear_marker` or by a commit that carries `launch_attempt` `null` (001 clears it in the commit that leaves `launching`); no delete |
```

#### now
```markdown
| `attempts` | `order_id` | `consumed_at`, `marker` (JSON `{pid, process_token, started_at, pid_start}` or NULL) | one per order (`ALREADY_DISPATCHED`); the marker is set only by the `dispatched` commit (enforced by `commit`, not by a trigger) and cleared by `clear_marker` or by a commit that carries `launch_attempt` `null` (001 clears it in the commit that leaves `launching`); no delete |
```

#### why
The review of PR #10 found that these rules are enforced by the store operations (commit, clear_marker), while the schema triggers cover only deletes, a second row and replacing events or requests; a direct edit of the column is not blocked. The owner accepted this for now rather than adding triggers.

### A-003 · deviation · | `responses` |
date: 2026-12-02
issue: PR #10 review
impact: data-model.md only; no task or test asserts a trigger for these rules.

#### was
```markdown
| `responses` | `order_id` | `handle`, `launched_at` | replaced only by a `late_handle` commit (earlier handle kept in that event's `extra`); no delete |
```

#### now
```markdown
| `responses` | `order_id` | `handle`, `launched_at` | replaced only by a `late_handle` commit (enforced by `commit`, not by a trigger; earlier handle kept in that event's `extra`); no delete |
```

#### why
The review of PR #10 found that these rules are enforced by the store operations (commit, clear_marker), while the schema triggers cover only deletes, a second row and replacing events or requests; a direct edit of the column is not blocked. The owner accepted this for now rather than adding triggers.

### A-004 · deviation · | `events` |
date: 2026-12-02
issue: PR #10 review
impact: data-model.md only; no task or test asserts a trigger for these rules.

#### was
```markdown
| `events` | `(order_id, seq)` | `version`, `type`, `actor`, `reason`, `from_status`, `to_status`, `at`, `request_hash`, `approval_source`, `extra` | no update or delete (`STORE_IMMUTABLE`); `seq` gap-free |
```

#### now
```markdown
| `events` | `(order_id, seq)` | `version`, `type`, `actor`, `reason`, `from_status`, `to_status`, `at`, `request_hash`, `approval_source`, `extra` | no update or delete (`STORE_IMMUTABLE`); `seq` gap-free (assigned by the store, not enforced by a trigger) |
```

#### why
The review of PR #10 found that these rules are enforced by the store operations (commit, clear_marker), while the schema triggers cover only deletes, a second row and replacing events or requests; a direct edit of the column is not blocked. The owner accepted this for now rather than adding triggers.

