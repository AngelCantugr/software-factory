# Amendments — 005-claude-local-observation
started: 2026-12-07

## Applied

### A-001 · amend · FR-004
date: 2026-12-07
impact: T021-T024 (PR 2) not started; PR 3-5 rebase

#### was
```markdown
- **FR-004**: `cancel` MUST kill every session of the order and return normally only when the listing
  shows none of them running; no matching session is success. Calling it again MUST succeed with the
  same end state. If it cannot confirm the stop it MUST raise.
- **FR-005**: `collect` MUST commit anything uncommitted in the checkout (tracked changes and
  untracked files that are not ignored) to `factory/<order-id>`, then return that branch name and the
  checkout directory, or "checkout absent" without running git. With nothing uncommitted it makes no
  commit. Both returned values MUST be composed by the factory from its own root and the order id,
  never taken from CLI or session output. The commit MUST run no hook and take no git configuration
  from the checkout: the git directory comes from the sealed repository, never from a file in the
  checkout, and signing is off. (Filters Angel's own configuration defines still run; research R4.) A checkout that holds a nested `.git`, or is not on `factory/<order-id>`,
  MUST raise and commit nothing. It MUST NOT merge or push.
- **FR-006**: `release` MUST remove the order's sessions from the CLI listing, then the checkout
  directory and its git worktree entry, including uncommitted changes. It MUST NOT delete the branch,
  MUST refuse while a session of the order is running, and MUST succeed when already done.
- **FR-007**: `cancel` and `release` MUST act only on sessions whose name is `factory/<order-id>` and
  whose working directory is that order's checkout, and only on paths inside the factory-owned root
  (plus the sealed repository's git metadata), without following symlinks.
- **FR-008**: A time limit in whole seconds, `time_limit_seconds` in the launch description, MUST be
  sealed with each order and covered by its request hash. Allowed values are 1 to 86400; any other
  value or type is refused at seal with `INVALID_FIELD`. A draft that names none is sealed with 21600.
- **FR-009**: The core MUST provide an observe operation (actor `core`) for one order. For a `running`
  order whose run is not recorded finished, it MUST apply:
```

#### now
```markdown
- **FR-004**: `cancel` MUST run `claude stop` and then `claude rm` for every session of the order, then
  kill every process of Angel's user whose working directory is the order's checkout or inside it,
  except the factory's own process and its ancestors. It returns normally only when the listing shows
  none of the sessions running and a new scan finds no such process; no matching session and no such
  process is success. Calling it again MUST succeed with the same end state. If it cannot confirm both,
  including when processes cannot be scanned or the checkout path holds a symlink (it then signals no
  process), it MUST raise. A process that has moved its working directory outside the checkout is out
  of scope and may keep running.
- **FR-005**: `collect` MUST commit anything uncommitted in the checkout (tracked changes and
  untracked files that are not ignored) to `factory/<order-id>`, then return that branch name and the
  checkout directory, or "checkout absent" without running git. With nothing uncommitted it makes no
  commit. Both returned values MUST be composed by the factory from its own root and the order id,
  never taken from CLI or session output. The commit MUST run no hook and take no git configuration
  from the checkout: the git directory comes from the sealed repository, never from a file in the
  checkout, and signing is off. (Filters Angel's own configuration defines still run; research R4.) A checkout that holds a nested `.git`, or is not on `factory/<order-id>`,
  MUST raise and commit nothing. It MUST NOT merge or push.
- **FR-006**: `release` MUST remove the order's sessions from the CLI listing, then the checkout
  directory and its git worktree entry, including uncommitted changes. It MUST NOT delete the branch,
  MUST refuse while a session of the order is running, and MUST succeed when already done.
- **FR-007**: `cancel` and `release` MUST act only on sessions whose name is `factory/<order-id>` and
  whose working directory is that order's checkout, and only on paths inside the factory-owned root
  (plus the sealed repository's git metadata), without following symlinks.
- **FR-008**: A time limit in whole seconds, `time_limit_seconds` in the launch description, MUST be
  sealed with each order and covered by its request hash. Allowed values are 1 to 86400; any other
  value or type is refused at seal with `INVALID_FIELD`. A draft that names none is sealed with 21600.
- **FR-009**: The core MUST provide an observe operation (actor `core`) for one order. For a `running`
  order whose run is not recorded finished, it MUST apply:
```

#### why
The S7 spike on CLI 2.1.339 showed claude stop ends only the foreground command: a background command survives stop until rm, and a detached process survives both while the listing reads stopped. Signalling the session process group cannot work because each tool command gets its own group. Angel approved the change on 2026-12-08.

### A-002 · amend · SC-004
date: 2026-12-07
impact: T033, T034, T039 (PR 2) and T092, T093, T095 (PR 5) not started

#### was
```markdown
- **SC-004**: After every completed teardown there are 0 sessions listed for the order, 0 checkout
  directories and worktree entries, the branch tip is the same commit as before teardown (including a
  tip past the base), and the source repository's status and HEAD are unchanged.
- **SC-005**: One real-CLI acceptance run passes all three orders with 0 sessions and 0 checkouts left,
  and records its token usage.
- **SC-006**: The default suite passes with 0 skipped and 0 expected-to-fail tests and grows by less
  than 30 seconds on the 4-core reference environment.
- **SC-007**: In a real git repository with a hook and a rewritten `.git` file planted in the
  checkout, `collect` runs neither, and a clean checkout gains 0 commits.
```

#### now
```markdown
- **SC-004**: After every completed teardown there are 0 sessions listed for the order, 0 checkout
  directories and worktree entries, the branch tip is the same commit as before teardown (including a
  tip past the base), and the source repository's status and HEAD are unchanged. After every `cancel`
  that returns normally there are 0 processes of Angel's user working inside the checkout, other than
  the factory's own and its ancestors.
- **SC-005**: One real-CLI acceptance run passes all three orders with 0 sessions and 0 checkouts left,
  and records its token usage.
- **SC-006**: The default suite passes with 0 skipped and 0 expected-to-fail tests and grows by less
  than 30 seconds on the 4-core reference environment.
- **SC-007**: In a real git repository with a hook and a rewritten `.git` file planted in the
  checkout, `collect` runs neither, and a clean checkout gains 0 commits.
```

#### why
The S7 spike on CLI 2.1.339 showed claude stop ends only the foreground command: a background command survives stop until rm, and a detached process survives both while the listing reads stopped. Signalling the session process group cannot work because each tool command gets its own group. Angel approved the change on 2026-12-08.

### A-003 · revision · FR-003
date: 2026-12-22
impact: tests/integration/test_observation_poll.py::test_state_mapping rewritten (blocked is waiting); test_idle_working_session, test_a_subagent_file_going_away_is_activity and test_idle_finished_session_can_be_released added; test_unknown_is_distinct_from_unreadable, test_last_activity_from_transcript_mtime and test_claude_local_text.py still valid.

#### was
```markdown
- **FR-003**: `poll` MUST return exactly one of `running`, `finished`, `failed` or `unknown`, plus the
  last-activity time or none. That time is only ever a timezone-aware UTC time parsed from a structured
  field or a file timestamp; anything that does not parse is none. `finished` and `failed` MUST come only from state values the spike
  verified; an absent session, two matching sessions or any other value is `unknown`. A listing that
  cannot be read or parsed MUST raise, which is distinct from `unknown`. `poll` changes nothing.
- **FR-004**: `cancel` MUST run `claude stop` and then `claude rm` for every session of the order, then
  kill every process of Angel's user whose working directory is the order's checkout or inside it,
  except the factory's own process and its ancestors. It returns normally only when the listing shows
  none of the sessions running and a new scan finds no such process; no matching session and no such
  process is success. Calling it again MUST succeed with the same end state. If it cannot confirm both,
  including when processes cannot be scanned or the checkout path holds a symlink (it then signals no
  process), it MUST raise. A process that has moved its working directory outside the checkout is out
  of scope and may keep running.
- **FR-005**: `collect` MUST commit anything uncommitted in the checkout (tracked changes and
  untracked files that are not ignored) to `factory/<order-id>`, then return that branch name and the
  checkout directory, or "checkout absent" without running git. With nothing uncommitted it makes no
  commit. Both returned values MUST be composed by the factory from its own root and the order id,
  never taken from CLI or session output. The commit MUST run no hook and take no git configuration
  from the checkout: the git directory comes from the sealed repository, never from a file in the
  checkout, and signing is off. (Filters Angel's own configuration defines still run; research R4.) A checkout that holds a nested `.git`, or is not on `factory/<order-id>`,
  MUST raise and commit nothing. It MUST NOT merge or push.
- **FR-006**: `release` MUST remove the order's sessions from the CLI listing, then the checkout
  directory and its git worktree entry, including uncommitted changes. It MUST NOT delete the branch,
  MUST refuse while a session of the order is running, and MUST succeed when already done.
- **FR-007**: `cancel` and `release` MUST act only on sessions whose name is `factory/<order-id>` and
  whose working directory is that order's checkout, and only on paths inside the factory-owned root
  (plus the sealed repository's git metadata), without following symlinks.
- **FR-008**: A time limit in whole seconds, `time_limit_seconds` in the launch description, MUST be
  sealed with each order and covered by its request hash. Allowed values are 1 to 86400; any other
  value or type is refused at seal with `INVALID_FIELD`. A draft that names none is sealed with 21600.
- **FR-009**: The core MUST provide an observe operation (actor `core`) for one order. For a `running`
  order whose run is not recorded finished, it MUST apply:
```

#### now
```markdown
- **FR-003**: `poll` MUST return exactly one of `running`, `waiting`, `finished`, `failed` or `unknown`,
  plus the
  last-activity time or none. That time is only ever a timezone-aware UTC time parsed from a structured
  field or a file timestamp; anything that does not parse is none. `finished` and `failed` MUST come only from state values the spike
  verified, except that a `working` or `blocked` session is `finished` when no turn is running (listed
  `status` `idle`, or neither `pid` nor `status` listed) and its transcript and every subagent transcript
  have been unchanged for at least 300 seconds. Any other `blocked` session is `waiting`;
  an absent session, two matching sessions or any other value is `unknown`. A listing that
  cannot be read or parsed MUST raise, which is distinct from `unknown`. `poll` changes nothing.
- **FR-004**: `cancel` MUST run `claude stop` and then `claude rm` for every session of the order, then (amended: A-001)
  kill every process of Angel's user whose working directory is the order's checkout or inside it,
  except the factory's own process and its ancestors. It returns normally only when the listing shows
  none of the sessions running and a new scan finds no such process; no matching session and no such
  process is success. Calling it again MUST succeed with the same end state. If it cannot confirm both,
  including when processes cannot be scanned or the checkout path holds a symlink (it then signals no
  process), it MUST raise. A process that has moved its working directory outside the checkout is out
  of scope and may keep running.
- **FR-005**: `collect` MUST commit anything uncommitted in the checkout (tracked changes and
  untracked files that are not ignored) to `factory/<order-id>`, then return that branch name and the
  checkout directory, or "checkout absent" without running git. With nothing uncommitted it makes no
  commit. Both returned values MUST be composed by the factory from its own root and the order id,
  never taken from CLI or session output. The commit MUST run no hook and take no git configuration
  from the checkout: the git directory comes from the sealed repository, never from a file in the
  checkout, and signing is off. (Filters Angel's own configuration defines still run; research R4.) A checkout that holds a nested `.git`, or is not on `factory/<order-id>`,
  MUST raise and commit nothing. It MUST NOT merge or push.
- **FR-006**: `release` MUST remove the order's sessions from the CLI listing, then the checkout
  directory and its git worktree entry, including uncommitted changes. It MUST NOT delete the branch,
  MUST refuse while a session of the order is running, and MUST succeed when already done.
- **FR-007**: `cancel` and `release` MUST act only on sessions whose name is `factory/<order-id>` and
  whose working directory is that order's checkout, and only on paths inside the factory-owned root
  (plus the sealed repository's git metadata), without following symlinks.
- **FR-008**: A time limit in whole seconds, `time_limit_seconds` in the launch description, MUST be
  sealed with each order and covered by its request hash. Allowed values are 1 to 86400; any other
  value or type is refused at seal with `INVALID_FIELD`. A draft that names none is sealed with 21600.
- **FR-009**: The core MUST provide an observe operation (actor `core`) for one order. For a `running`
  order whose run is not recorded finished, it MUST apply:
```

#### why
The second real order through `sf` ended its turn after 41 seconds and stayed listed as `working` for 38 minutes: the CLI sets that label with a separate model call that can fail (idle-findings.md). Nobody answers a background run, so its order would only time out and lose the work.

### A-004 · revision · A session waiting for a permission prompt or a question counts as `running` until the limit.
date: 2026-12-22

#### was
```markdown
- A session waiting for a permission prompt or a question counts as `running` until the limit.
```

#### now
```markdown
- A session waiting at a permission prompt reads `waiting`, and its order stays `running` until the limit. One
  that ended its turn with a question is finished once quiet (FR-003).
```

#### why
FR-003 (A-003) splits a run that waits from one at work, and reads a turn that ended with a question as over.

### A-005 · revision · | `Poll` |
date: 2026-12-22

#### was
```markdown
| `Poll` | `state`: `running`, `finished`, `failed` or `unknown`; `last_activity`: aware UTC `datetime` or `None` |
```

#### now
```markdown
| `Poll` | `state`: `running`, `waiting`, `finished`, `failed` or `unknown`; `last_activity`: aware UTC `datetime` or `None` |
```

#### why
FR-003 (A-003) splits a run that waits from one at work, and reads a turn that ended with a question as over.

