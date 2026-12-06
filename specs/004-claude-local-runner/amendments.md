# Amendments — 
started: 2026-12-04

## Applied

### A-001 · amend · FR-007
date: 2026-12-04
issue: S4 row 37
impact: Tasks T010-T015, T029-T030, T049-T054 (PR 1 and 2) and T078-T092 (PR 4) cite FR-007/FR-013/SC-005; none started, all regenerable; PR 2-4 rebase.

#### was
```markdown
- **FR-007**: The session MUST run with the permission mode and the spend cap, an integer number of cents (the core refuses floats at seal), taken from the sealed
  launch description's `args`. A launch description whose cap is absent, non-numeric, zero or negative,
  or above 500 cents, MUST be refused at launch. A permission mode of `bypassPermissions`, or any value outside the set the
  plan allows, MUST be refused at launch. Refused at launch means: no session and no checkout is
  created, the source repository's `git branch --list` is unchanged, and the core sees an exception (its unknown-outcome path); the order then reaches `failed`
  with `LAUNCH_NOT_FOUND` through resolve after the launch grace.
- **FR-008**: `lookup(order_id)` MUST return the handle of the session started for that order id if
  exactly one exists, `None` if none exists, and MUST raise (the core's inconclusive path) if the
  session listing cannot be read within its timeout, is not valid, or lists more than one session for
  the order id. `lookup` MUST NOT start, stop, resume or modify any session or checkout.
- **FR-009**: The runner MUST NOT copy any text produced by the CLI, git, or the operating system
  (stdout, stderr, exit message, path, exception message) into a return value, a raised exception's
  message or chain, a log the model can read, or any store file. Failures surface only as a bare
  exception carrying no runner text; the core maps it to its fixed reason codes.
- **FR-010**: Every external command the runner runs (the CLI, git) MUST have an enforced timeout, run
  without a shell, and receive arguments as a list; a timeout is a failure under FR-009.
- **FR-011**: The runner MUST only touch paths inside the factory-owned directory and the sealed
  repository's git metadata; it MUST refuse an order id that is not a safe single path component, and
  MUST NOT follow a symlink when creating or reusing a checkout directory.
- **FR-012**: The default test suite (`uv run pytest -q`) MUST cover FR-003 to FR-011 with a stand-in
  `claude` executable (a script that records how it was invoked and its environment, and can be told to
  fail, hang or print a canary), starting no real session and spending nothing.
- **FR-013**: The acceptance task MUST ask Angel for an interactive confirmation that shows the cap before
  it starts any session, and MUST refuse to run without one. The acceptance test MUST then drive create, approve, seal, dispatch, lookup after a simulated
  crash, `late_handle`, and the canary check against the real CLI on a real `factory.db`. It MUST run
  only when an explicit opt-in is set, MUST be excluded from the default collection (not skipped), and
  MUST fail rather than pass when the CLI is missing or not logged in under the opt-in. Teardown is part
  of the test: it MUST stop every session it started with the stop method S4 records, assert 0 sessions
  remain for its order ids, and remove its worktrees; a teardown failure fails the run.
- **FR-014**: The task wrapper, after pytest actually ran against the real CLI, MUST append one line to
  `specs/004-claude-local-runner/acceptance-runs.md`: date, CLI version, recorded spend, duration, and
  pass or fail. A declined confirmation or a missing opt-in runs no pytest and writes no line. The file is the checked-in gate for issue #16.
- **FR-015**: Issue #16 MUST be closed by this feature's final pull request, and the follow-ups it
  cannot cover MUST each have a GitHub issue linked from that pull request: Codex, pi and Kimi
  harness runners, the sandbox placement, cloud runners, and validating runner args at seal time.
```

#### now
```markdown
- **FR-007**: The session MUST run with the permission mode taken from the sealed launch description's
  `args`. A permission mode of `bypassPermissions`, or any value outside the set the plan allows, MUST be
  refused at launch. No per-order spend cap is sealed, passed or enforced: orders may run full
  development cycles, and cost is bounded by the context an order carries, by limits chosen per flow,
  and by a model and effort policy, all of which are follow-up work (FR-015). Refused at launch means:
  no session and no checkout is created, the source repository's `git branch --list` is unchanged, and
  the core sees an exception (its unknown-outcome path); the order then reaches `failed` with
  `LAUNCH_NOT_FOUND` through resolve after the launch grace.
- **FR-008**: `lookup(order_id)` MUST return the handle of the session started for that order id if
  exactly one exists, `None` if none exists, and MUST raise (the core's inconclusive path) if the
  session listing cannot be read within its timeout, is not valid, or lists more than one session for
  the order id. `lookup` MUST NOT start, stop, resume or modify any session or checkout.
- **FR-009**: The runner MUST NOT copy any text produced by the CLI, git, or the operating system
  (stdout, stderr, exit message, path, exception message) into a return value, a raised exception's
  message or chain, a log the model can read, or any store file. Failures surface only as a bare
  exception carrying no runner text; the core maps it to its fixed reason codes.
- **FR-010**: Every external command the runner runs (the CLI, git) MUST have an enforced timeout, run
  without a shell, and receive arguments as a list; a timeout is a failure under FR-009.
- **FR-011**: The runner MUST only touch paths inside the factory-owned directory and the sealed
  repository's git metadata; it MUST refuse an order id that is not a safe single path component, and
  MUST NOT follow a symlink when creating or reusing a checkout directory.
- **FR-012**: The default test suite (`uv run pytest -q`) MUST cover FR-003 to FR-011 with a stand-in
  `claude` executable (a script that records how it was invoked and its environment, and can be told to
  fail, hang or print a canary), starting no real session and spending nothing.
- **FR-013**: The acceptance task MUST ask Angel for an interactive confirmation that names the model and
  states that the run is a paid real session before it starts any session, and MUST refuse to run
  without one. The acceptance test MUST then drive create, approve, seal, dispatch, lookup after a
  simulated crash, `late_handle`, and the canary check against the real CLI on a real `factory.db`. It
  MUST run only when an explicit opt-in is set, MUST be excluded from the default collection (not
  skipped), and MUST fail rather than pass when the CLI is missing or not logged in under the opt-in.
  Teardown is part of the test: it MUST stop every session it started with the stop method S4 records,
  assert 0 sessions remain for its order ids, and remove its worktrees; a teardown failure fails the run.
- **FR-014**: The task wrapper, after pytest actually ran against the real CLI, MUST append one line to
  `specs/004-claude-local-runner/acceptance-runs.md`: date, CLI version, token usage, duration, and
  pass or fail. A declined confirmation or a missing opt-in runs no pytest and writes no line. The file is the checked-in gate for issue #16.
- **FR-015**: Issue #16 MUST be closed by this feature's final pull request, and the follow-ups it
  cannot cover MUST each have a GitHub issue linked from that pull request: Codex, pi and Kimi
  harness runners, the sandbox placement, cloud runners, validating runner args at seal time, per-flow
  turn and time limits, and a model and effort escalation policy.
```

#### why
S4 row 37 (2026-12-03 spike): --bg ignored a $0.0001 --max-budget-usd and finished a 941-token answer, so a sealed cap cannot be enforced in the only mode that is listable. Angel ruled that orders must do real work, including full development cycles, and that cost is bounded by context, per-flow turn limits and model/effort policy, not a strict per-order spend cap.

### A-002 · amend · SC-005
date: 2026-12-04
issue: S4 row 37
impact: Tasks T010-T015, T029-T030, T049-T054 (PR 1 and 2) and T078-T092 (PR 4) cite FR-007/FR-013/SC-005; none started, all regenerable; PR 2-4 rebase.

#### was
```markdown
- **SC-005**: One on-demand acceptance run against the real CLI passes, with 0 sessions left after
  teardown, recorded spend not above its cap, and a line appended to `acceptance-runs.md`; issue #16 is closed by the final pull request.
- **SC-006**: Before PR 2 begins, `s4-findings.md` exists and every S4 row the plan relies on is
  either verified or resolved by a decision rule in `plan.md`; any outcome outside those rules amends
  this spec first. (Amended 2026-12-04: the plan was written on partial findings, with the live spike
  gated before PR 2.)
```

#### now
```markdown
- **SC-005**: One on-demand acceptance run against the real CLI passes, with 0 sessions left after
  teardown and a line appended to `acceptance-runs.md` recording the token usage read from the session
  transcript; issue #16 is closed by the final pull request.
- **SC-006**: Before PR 2 begins, `s4-findings.md` exists and every S4 row the plan relies on is
  either verified or resolved by a decision rule in `plan.md`; any outcome outside those rules amends
  this spec first. (Amended 2026-12-04: the plan was written on partial findings, with the live spike
  gated before PR 2.)
```

#### why
S4 row 37 (2026-12-03 spike): --bg ignored a $0.0001 --max-budget-usd and finished a 941-token answer, so a sealed cap cannot be enforced in the only mode that is listable. Angel ruled that orders must do real work, including full development cycles, and that cost is bounded by context, per-flow turn limits and model/effort policy, not a strict per-order spend cap.

### A-003 · amend · T007
date: 2026-12-04
issue: PR 23 Codex review

#### was
```markdown
- [ ] T007 [GREEN] Add the 64 KiB bound, anonymous stdout capture and `stderr=DEVNULL` to `run_bounded` — `src/software_factory/runners/_proc.py` (pairs: T006)
```

#### now
```markdown
- [ ] T007 [GREEN] Add a per-call `max_bytes` bound (default 64 KiB), anonymous stdout capture and `stderr=DEVNULL` to `run_bounded` — `src/software_factory/runners/_proc.py` (pairs: T006)
```

#### why
Codex review of PR 23 (2026-12-04): a 64 KiB stdout bound would truncate valid session listings that grow with finished sessions, so every later launch would fail before starting a session.

### A-004 · amend · T036
date: 2026-12-04
issue: PR 23 Codex review

#### was
```markdown
- [ ] T036 [GREEN] Implement the listing parser (`claude agents --json --all`, 1 MiB bound) and `launch` start-and-parse-id — `src/software_factory/runners/claude_local.py` (pairs: T035)
```

#### now
```markdown
- [ ] T036 [GREEN] Implement the listing parser (`claude agents --json --all`, called with `max_bytes=1 MiB` so a listing above 64 KiB still parses) and `launch` start-and-parse-id — `src/software_factory/runners/claude_local.py` (pairs: T035)
```

#### why
Codex review of PR 23 (2026-12-04): a 64 KiB stdout bound would truncate valid session listings that grow with finished sessions, so every later launch would fail before starting a session.

### A-005 · amend · T006
date: 2026-12-04
issue: PR 23 Codex review

#### was
```markdown
- [ ] T006 [RED] Write failing test: stdout is read through an anonymous temporary file and truncated at 64 KiB; a child printing 1 MiB returns at most 64 KiB; stderr never appears in the return — `tests/unit/test_claude_local_proc.py::test_stdout_bounded_and_stderr_discarded` (FR-009, FR-010)
```

#### now
```markdown
- [ ] T006 [RED] Write failing test: stdout is read through an anonymous temporary file; with the default `max_bytes` (64 KiB) a child printing 1 MiB returns at most 64 KiB, with `max_bytes=1 MiB` a 200 KiB child output comes back whole; stderr never appears in the return — `tests/unit/test_claude_local_proc.py::test_stdout_bounded_and_stderr_discarded` (FR-009, FR-010)
```

#### why
Codex review of PR 23 (2026-12-04): a 64 KiB stdout bound would truncate valid session listings that grow with finished sessions, so every later launch would fail before starting a session.

### A-006 · amend · T051
date: 2026-12-04
issue: PR #23 Codex P1

#### was
```markdown
- [ ] T051 [RED] Write failing test: a well-formed 40-hex `base_sha` absent from the repository raises `RunnerError`, `git worktree add` leaves no checkout, the stub records 0 starts, no receipt exists and the branch list is unchanged; through `OrderCore` with the clock past the launch grace the order ends `failed` with `LAUNCH_NOT_FOUND` — `tests/integration/test_claude_local_launch.py::test_absent_base_sha_refused_and_order_fails_after_grace` (FR-004, FR-007; US2 scenario 5)
```

#### now
```markdown
- [ ] T051 [RED] Write failing test: a well-formed 40-hex `base_sha` absent from the repository raises `RunnerError`, `git worktree add` leaves no checkout, the stub records 0 starts, no receipt exists and the branch list is unchanged — `tests/integration/test_claude_local_launch.py::test_absent_base_sha_refused` (FR-004, FR-007; US2 scenario 5)
```

#### why
PR 2's lookup raises until PR 3, so OrderCore.resolve records resolution_inconclusive and the order never reaches failed; asserting that outcome in PR 2 makes the layer fail its own suite gate and breaks AGENTS.md independent mergeability.

### A-007 · amend · T063
date: 2026-12-04
issue: PR #23 Codex P1

#### was
```markdown
- [ ] T063 [RED] Write failing test (real process kill with `tests/support/procs_kill.py` and `tests/integration/_crash_helpers.py`, clock injected past the 60 s launch grace): kill between launch and commit, restart, resolve; the order is `running` with the same handle and the stub recorded exactly one start; repeated for 20 orders in fresh stores, 10 of them crashed. A second test forges a `late_handle` race through the store (as 003 FR-008b does) and ends with the stored handle equal to the listed `id`; a third lists a session with `state: done` and still gets its `id` — `tests/integration/test_claude_local_crash.py::test_crash_between_launch_and_commit_finds_the_session` (FR-003, FR-008, SC-001; US3)
```

#### now
```markdown
- [ ] T063 [RED] Write failing test (real process kill with `tests/support/procs_kill.py` and `tests/integration/_crash_helpers.py`, clock injected past the 60 s launch grace): kill between launch and commit, restart, resolve; the order is `running` with the same handle and the stub recorded exactly one start; repeated for 20 orders in fresh stores, 10 of them crashed. A second test forges a `late_handle` race through the store (as 003 FR-008b does) and ends with the stored handle equal to the listed `id`; a third lists a session with `state: done` and still gets its `id`; a fourth launches with a well-formed 40-hex `base_sha` absent from the repository and, through `OrderCore` with the clock past the launch grace, the order ends `failed` with `LAUNCH_NOT_FOUND` — `tests/integration/test_claude_local_crash.py::test_crash_between_launch_and_commit_finds_the_session` (FR-003, FR-004, FR-008, SC-001; US2 scenario 5, US3)
```

#### why
The absent-base-SHA order-fails assertion depends on lookup, which lands in PR 3; it moves here so PR 2 stays independently green.

### A-008 · amend · T027
date: 2026-12-04
issue: PR #23 Codex P2

#### was
```markdown
- [ ] T027 [RED] Write failing test: the recorded argv is exactly `<abs claude> --bg --model <model> --permission-mode <mode> --setting-sources "" --strict-mcp-config -n factory/<order_id> -- <brief>` with `cwd` the order worktree, the brief after `--`, and cents converted to dollars without a float in the sealed value — `tests/integration/test_claude_local_launch.py::test_argv_has_isolation_flags_and_brief_after_separator` (FR-005, FR-006, FR-007)
```

#### now
```markdown
- [ ] T027 [RED] Write failing test: the recorded argv is exactly `<abs claude> --bg --model <model> --permission-mode <mode> --setting-sources "" --strict-mcp-config -n factory/<order_id> -- <brief>` with `cwd` the order worktree, the brief after `--`, and no `--max-budget-usd` or other budget flag anywhere in it — `tests/integration/test_claude_local_launch.py::test_argv_has_isolation_flags_and_brief_after_separator` (FR-005, FR-006, FR-007)
```

#### why
A-001 removed max_budget_cents, so no sealed value exists to convert; the test must instead prove no budget flag reaches the argv.

### A-009 · amend · T062
date: 2026-12-04
issue: implement audit --strict

#### was
```markdown
- [ ] T062 [VERIFY: check] PR 2 suite is green with 0 skipped
```

#### now
```markdown
- [ ] T062 [VERIFY: check] PR 2 suite is green with 0 skipped (FR-012, SC-004)
```

#### why
The strict pre-submit audit refuses a [VERIFY] task that cites no FR or SC; this one verifies SC-004 without naming it.

### A-010 · amend · T075
date: 2026-12-04
issue: implement audit --strict

#### was
```markdown
- [ ] T075 [VERIFY: check] PR 3 suite is green with 0 skipped
```

#### now
```markdown
- [ ] T075 [VERIFY: check] PR 3 suite is green with 0 skipped (FR-012, SC-004)
```

#### why
The strict pre-submit audit refuses a [VERIFY] task that cites no FR or SC; this one verifies SC-004 without naming it.

### A-011 · amend · T089
date: 2026-12-04
issue: implement audit --strict

#### was
```markdown
- [ ] T089 [VERIFY: check] PR 4 suite is green with 0 skipped
```

#### now
```markdown
- [ ] T089 [VERIFY: check] PR 4 suite is green with 0 skipped (FR-012, SC-004)
```

#### why
The strict pre-submit audit refuses a [VERIFY] task that cites no FR or SC; this one verifies SC-004 without naming it.

### A-012 · amend · T092
date: 2026-12-04
issue: implement audit --strict

#### was
```markdown
- [ ] T092 [VERIFY: attest] The quickstart works on a clean checkout (US2, US6)
```

#### now
```markdown
- [ ] T092 [VERIFY: attest] The quickstart works on a clean checkout (US2, US6; SC-001, SC-005)
```

#### why
The strict pre-submit audit refuses a [VERIFY] task that cites no FR or SC; the quickstart walks US2 and US6, which SC-001 and SC-005 measure.

### A-013 · amend · | `model` | string |
date: 2026-12-04
issue: Codex review P2 on PR 23

#### was
```markdown
| `model` | string | existing core rule (non-empty); passed as `--model` |
```

#### now
```markdown
| `model` | string | a full model id of the form `claude-<name>-<version>` (for example `claude-sonnet-5-5`); an alias such as `haiku` is refused because it can resolve to a different model than sealed (S4 rows 3 and 12); passed as `--model`
```

#### why
S4 rows 3 and 12 showed the alias haiku ran Sonnet 5.5, so a sealed non-empty model string does not guarantee the model that runs and the cost; research.md R5 already requires a full id but the argument contract only required non-empty.

