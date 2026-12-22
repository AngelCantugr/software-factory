# Amendments — 007-order-cli
started: 2026-12-21

## Applied

### A-001 · revision · FR-003
date: 2026-12-21
issue: PR #53 Codex P1
impact: Blast radius — FR-003 (revision)
  shipped (16) — already merged, cannot be regenerated:
    T035     PR 3             tasks.md:85
    T036     PR 3             tasks.md:86
    T107     PR 5             tasks.md:224
    T108     PR 5             tasks.md:225
    T205     PR 5             tasks.md:226
    T206     PR 5             tasks.md:227
    T207     PR 5             tasks.md:228
    T109     PR 5             tasks.md:229
    T110     PR 5             tasks.md:230
    T111     PR 5             tasks.md:231
    T112     PR 5             tasks.md:232
    T113     PR 5             tasks.md:233
    T114     PR 5             tasks.md:234
    T193     PR 5             tasks.md:237
    T194     PR 5             tasks.md:238
    T195     PR 5             tasks.md:239
  tests asserting the superseded behavior — rewrite, retire, or confirm still valid:
    tests/unit/test_config.py::test_load_missing_file_and_keys
    tests/unit/test_cli_parse.py::test_order_new_creates_draft
    tests/unit/test_cli_parse.py::test_repeated_verify_keeps_every_command
    tests/unit/test_cli_parse.py::test_empty_verify_value_is_refused_missing_field
    tests/unit/test_cli_parse.py::test_order_new_brief_source_runner_and_time_limit
    tests/unit/test_cli_parse.py::test_order_new_source_refusals
    tests/unit/test_cli_parse.py::test_order_new_field_refusals
    tests/unit/test_seal.py::test_seal_fills_the_predicate_branch
    tests/unit/test_cli_parse.py::test_order_new_contract_pins
  a test that still passes here is the dangerous case, not one that fails

#### was
```markdown
- **FR-003**: `order new` MUST take: `--intent "<text>"` (required); exactly one brief source,
  `--brief "<text>"` or `--from <path>`; `--runner <id>` (default `claude@local`); `--model <name>`
  (default from the factory configuration; none configured and no flag → `MISSING_FIELD` naming
  `model`); one or more `--verify "<command>"` (required, D23); and
  optionally `--time-limit <seconds>` (default and maximum as in spec 001). The repository is the
  current working tree's root and `base_sha` its HEAD commit at creation. `--from` MUST read a
  regular file inside that working tree and freeze its content into the brief at creation, so the
  sealed hash covers the exact text. Refusals, each creating nothing: a URL →
  `UNSUPPORTED_SOURCE`; a path outside the repository or a symlink → `INVALID_SOURCE`; a missing
  file → `SOURCE_NOT_FOUND`; more than 256 KiB → `SOURCE_TOO_LARGE`; empty brief →
  `MISSING_FIELD` naming `brief`; no intent → `MISSING_FIELD` naming `intent`; no verify command →
  `MISSING_FIELD` naming `verify`; not a git repository or no commits → `INVALID_FIELD` naming
  `repo`. A working tree with uncommitted changes is not refused, but `order new` MUST print the
  fixed field `uncommitted_changes: true`, because the run's checkout starts at `base_sha` and will
  not see them. The deliverable predicate is the branch, at least one commit past base, and the verify
  commands; `pr` is `optional` until spec 009.
- **FR-004**: `order dispatch` MUST be the only command that dispatches, and the core's dispatch
  MUST remain fused with the approval (constitution II). Because orders are placed from the home
  repository (D24), not this one, the `ask` rule matching `sf order dispatch` MUST live in Claude
  Code's user-scope settings, which apply in every repository: `runner setup` MUST add it there
  (and print that it changed that file), and MUST refuse with `PROMPT_RULE_CONFLICT`, exit 2,
  changing nothing, if that file already holds an `allow` rule matching the command. Before
  recording `operator_prompt`, `order dispatch` MUST check that the user-scope settings hold the
  `ask` rule, and that neither the user-scope settings nor the current repository's project or local
  settings hold an `allow` rule that matches the command or a wrapper or interpreter able to run it
  (for example `uv run`, `env`, `bash`); otherwise it MUST refuse with `PROMPT_RULE_MISSING`, exit 2,
  recording nothing. The same conflict rule applies to `runner setup`'s `PROMPT_RULE_CONFLICT`. The
  user home these files are found under MUST come from the operating system's account record, not
  from `HOME`. A contract test MUST assert that no settings file shipped in the
  repository, written by `runner setup`, or written by the factory for a runner contains an `allow`
  rule matching the command. Every dispatch MUST follow a
  prompt Angel answered, and the recorded approval source MUST say which: `operator_prompt` when the
  process environment carries Claude Code's session marker and none of the factory's runner
  markers; otherwise `operator_terminal`, only after the command, attached to an interactive
  terminal, asked Angel to type the order id and he typed it exactly. Without an interactive
  terminal, or on a mismatch, it MUST refuse with `PROMPT_REQUIRED`, exit status 2, recording
  nothing. Before prompting or consuming the approval it MUST also check the configured runner home exactly
  as a launch would (FR-008, FR-010) and refuse with `RUNNER_HOME_UNSET` or `RUNNER_HOME_UNSAFE`,
  exit 2, with no status change; it MUST also make one real call to Claude under the runner home
  and refuse with `RUNNER_AUTH_MISSING` (not signed in) or `RUNNER_PROBE_FAILED` (no answer for
  another reason, such as no network), exit 2, approval not consumed; the launch-time check stays as
  the backstop. It MUST refuse with
  `RUNNER_CONTEXT`, recording nothing, when a runner marker is present: the marker variable every
  factory launch sets, a `HOME` other than the account's own home, or an ancestor process working
  inside the factory's runner directory. `operator_signal`
  is no longer recorded by any shipped path.
- **FR-005**: `order status` MUST, in one call: settle a `launching` order (resolve), observe a
  `running` one, verify one whose run has finished, tear down one that is `delivered`, `partial`,
  `failed` or `cancelled` and not yet released, and print the resulting status. On a `draft` or
  `sealed` order, or one already released, it MUST call no runner. A teardown refusal MUST be
  printed as its refusal code alongside the status, with exit status 2.
- **FR-005a**: `order teardown <id>` MUST run the core's teardown (with transcript capture) and
  print the order id and status, or the refusal code; it exists to retry a refused teardown.
- **FR-005b**: `order cancel <id>` MUST cancel a `sealed` or `running` order through the core
  (which stops and tears down a running session, saving transcripts first) and print the order id
  and `cancelled`; any other status, `launching` included, is refused with `INVALID_TRANSITION`,
  exit status 2, as the lifecycle table has no cancel edge from it.
- **FR-005c**: `order list` MUST print one line per order (id, repository, status, last event time),
  newest first, optionally filtered by `--repo` and `--status`; an empty result prints nothing and
  exits 0.
- **FR-006**: Every command MUST print only fixed fields built from ids and structured data (order
  id, status, event type and time, request hash, check counts by outcome, refusal code), never
  runner, transcript or command output (constitution V). With `--json` the same fields MUST be
  printed as one JSON object.
- **FR-007**: Exit status MUST be 0 on success, 2 on a refusal (with the refusal code printed), 64
  on a usage error and 1 on any other failure, with no traceback or exception text printed.
```

#### now
```markdown
- **FR-003**: `order new` MUST take: `--intent "<text>"` (required); exactly one brief source,
  `--brief "<text>"` or `--from <path>`; `--runner <id>` (default `claude@local`); `--model <name>`
  (default from the factory configuration; none configured and no flag → `MISSING_FIELD` naming
  `model`); one or more `--verify "<command>"` (required, D23); `--report <path>` (required, the
  repository-relative path of the report file the run must leave on its branch); and
  optionally `--time-limit <seconds>` (default and maximum as in spec 001). The repository is the
  current working tree's root and `base_sha` its HEAD commit at creation. `--from` MUST read a
  regular file inside that working tree and freeze its content into the brief at creation, so the
  sealed hash covers the exact text. Refusals, each creating nothing: a URL →
  `UNSUPPORTED_SOURCE`; a path outside the repository or a symlink → `INVALID_SOURCE`; a missing
  file → `SOURCE_NOT_FOUND`; more than 256 KiB → `SOURCE_TOO_LARGE`; empty brief →
  `MISSING_FIELD` naming `brief`; no intent → `MISSING_FIELD` naming `intent`; no verify command →
  `MISSING_FIELD` naming `verify`; no or empty report path → `MISSING_FIELD` naming `report`; not
  a git repository or no commits → `INVALID_FIELD` naming
  `repo`. A working tree with uncommitted changes is not refused, but `order new` MUST print the
  fixed field `uncommitted_changes: true`, because the run's checkout starts at `base_sha` and will
  not see them. The deliverable predicate is the branch, at least one commit past base, the verify
  commands, an empty task list (`tasks: []`) and the `--report` path as `report_path`; `pr` is
  `optional` until spec 009.
- **FR-004**: `order dispatch` MUST be the only command that dispatches, and the core's dispatch
  MUST remain fused with the approval (constitution II). Because orders are placed from the home
  repository (D24), not this one, the `ask` rule matching `sf order dispatch` MUST live in Claude
  Code's user-scope settings, which apply in every repository: `runner setup` MUST add it there
  (and print that it changed that file), and MUST refuse with `PROMPT_RULE_CONFLICT`, exit 2,
  changing nothing, if that file already holds an `allow` rule matching the command. Before
  recording `operator_prompt`, `order dispatch` MUST check that the user-scope settings hold the
  `ask` rule, and that neither the user-scope settings nor the current repository's project or local
  settings hold an `allow` rule that matches the command or a wrapper or interpreter able to run it
  (for example `uv run`, `env`, `bash`); otherwise it MUST refuse with `PROMPT_RULE_MISSING`, exit 2,
  recording nothing. The same conflict rule applies to `runner setup`'s `PROMPT_RULE_CONFLICT`. The
  user home these files are found under MUST come from the operating system's account record, not
  from `HOME`. A contract test MUST assert that no settings file shipped in the
  repository, written by `runner setup`, or written by the factory for a runner contains an `allow`
  rule matching the command. Every dispatch MUST follow a
  prompt Angel answered, and the recorded approval source MUST say which: `operator_prompt` when the
  process environment carries Claude Code's session marker and none of the factory's runner
  markers; otherwise `operator_terminal`, only after the command, attached to an interactive
  terminal, asked Angel to type the order id and he typed it exactly. Without an interactive
  terminal, or on a mismatch, it MUST refuse with `PROMPT_REQUIRED`, exit status 2, recording
  nothing. Before prompting or consuming the approval it MUST also check the configured runner home exactly
  as a launch would (FR-008, FR-010) and refuse with `RUNNER_HOME_UNSET` or `RUNNER_HOME_UNSAFE`,
  exit 2, with no status change; it MUST also make one real call to Claude under the runner home
  and refuse with `RUNNER_AUTH_MISSING` (not signed in) or `RUNNER_PROBE_FAILED` (no answer for
  another reason, such as no network), exit 2, approval not consumed; the launch-time check stays as
  the backstop. It MUST refuse with
  `RUNNER_CONTEXT`, recording nothing, when a runner marker is present: the marker variable every
  factory launch sets, a `HOME` other than the account's own home, or an ancestor process working
  inside the factory's runner directory. `operator_signal`
  is no longer recorded by any shipped path.
- **FR-005**: `order status` MUST, in one call: settle a `launching` order (resolve), observe a
  `running` one, verify one whose run has finished, tear down one that is `delivered`, `partial`,
  `failed` or `cancelled` and not yet released, and print the resulting status. On a `draft` or
  `sealed` order, or one already released, it MUST call no runner. A teardown refusal MUST be
  printed as its refusal code alongside the status, with exit status 2.
- **FR-005a**: `order teardown <id>` MUST run the core's teardown (with transcript capture) and
  print the order id and status, or the refusal code; it exists to retry a refused teardown.
- **FR-005b**: `order cancel <id>` MUST cancel a `sealed` or `running` order through the core
  (which stops and tears down a running session, saving transcripts first) and print the order id
  and `cancelled`; any other status, `launching` included, is refused with `INVALID_TRANSITION`,
  exit status 2, as the lifecycle table has no cancel edge from it.
- **FR-005c**: `order list` MUST print one line per order (id, repository, status, last event time),
  newest first, optionally filtered by `--repo` and `--status`; an empty result prints nothing and
  exits 0.
- **FR-006**: Every command MUST print only fixed fields built from ids and structured data (order
  id, status, event type and time, request hash, check counts by outcome, refusal code), never
  runner, transcript or command output (constitution V). With `--json` the same fields MUST be
  printed as one JSON object.
- **FR-007**: Exit status MUST be 0 on success, 2 on a refusal (with the refusal code printed), 64
  on a usage error and 1 on any other failure, with no traceback or exception text printed.
```

#### why
Spec 006's verifier checks a predicate's `tasks` list and `report_path` on every order and marks either one invalid_predicate when absent, so every order placed through `sf order new` could end `partial` at best, never `delivered` (Codex P1 on PR 53). Angel chose "Add a --report option to order new" on 2026-12-21.

### A-002 · revision · FR-003
date: 2026-12-22
issue: T168 first paid run
impact: Blast radius — FR-003 (revision)
  shipped (19) — already merged, cannot be regenerated:
    T035     PR 3             tasks.md:85
    T036     PR 3             tasks.md:86
    T107     PR 5             tasks.md:224
    T108     PR 5             tasks.md:225
    T205     PR 5             tasks.md:226
    T206     PR 5             tasks.md:227
    T207     PR 5             tasks.md:228
    T109     PR 5             tasks.md:229
    T110     PR 5             tasks.md:230
    T111     PR 5             tasks.md:231
    T112     PR 5             tasks.md:232
    T113     PR 5             tasks.md:233
    T114     PR 5             tasks.md:234
    T193     PR 5             tasks.md:237
    T194     PR 5             tasks.md:238
    T195     PR 5             tasks.md:239
    T213     PR 6             tasks.md:323
    T214     PR 6             tasks.md:324
    T215     PR 6             tasks.md:325
  not started (2) — safe to regenerate:
    T216     PR 6             tasks.md:326
    T217     PR 6             tasks.md:327
  tests asserting the superseded behavior — rewrite, retire, or confirm still valid:
    tests/unit/test_config.py::test_load_missing_file_and_keys
    tests/unit/test_cli_parse.py::test_order_new_creates_draft
    tests/unit/test_cli_parse.py::test_repeated_verify_keeps_every_command
    tests/unit/test_cli_parse.py::test_empty_verify_value_is_refused_missing_field
    tests/unit/test_cli_parse.py::test_order_new_brief_source_runner_and_time_limit
    tests/unit/test_cli_parse.py::test_order_new_source_refusals
    tests/unit/test_cli_parse.py::test_order_new_field_refusals
    tests/unit/test_seal.py::test_seal_fills_the_predicate_branch
    tests/unit/test_cli_parse.py::test_order_new_contract_pins
    tests/unit/test_cli_parse.py::test_order_new_stores_the_given_report_path
    tests/unit/test_cli_parse.py::test_whitespace_report_is_refused_missing_field
  a test that still passes here is the dangerous case, not one that fails

#### was
```markdown
- **FR-003**: `order new` MUST take: `--intent "<text>"` (required); exactly one brief source,
  `--brief "<text>"` or `--from <path>`; `--runner <id>` (default `claude@local`); `--model <name>`
  (default from the factory configuration; none configured and no flag → `MISSING_FIELD` naming
  `model`); one or more `--verify "<command>"` (required, D23); `--report <path>` (required, the
  repository-relative path of the report file the run must leave on its branch); and
  optionally `--time-limit <seconds>` (default and maximum as in spec 001). The repository is the
  current working tree's root and `base_sha` its HEAD commit at creation. `--from` MUST read a
  regular file inside that working tree and freeze its content into the brief at creation, so the
  sealed hash covers the exact text. Refusals, each creating nothing: a URL →
  `UNSUPPORTED_SOURCE`; a path outside the repository or a symlink → `INVALID_SOURCE`; a missing
  file → `SOURCE_NOT_FOUND`; more than 256 KiB → `SOURCE_TOO_LARGE`; empty brief →
  `MISSING_FIELD` naming `brief`; no intent → `MISSING_FIELD` naming `intent`; no verify command →
  `MISSING_FIELD` naming `verify`; no or empty report path → `MISSING_FIELD` naming `report`; not
  a git repository or no commits → `INVALID_FIELD` naming
  `repo`. A working tree with uncommitted changes is not refused, but `order new` MUST print the
  fixed field `uncommitted_changes: true`, because the run's checkout starts at `base_sha` and will
  not see them. The deliverable predicate is the branch, at least one commit past base, the verify
  commands, an empty task list (`tasks: []`) and the `--report` path as `report_path`; `pr` is
  `optional` until spec 009.
- **FR-004**: `order dispatch` MUST be the only command that dispatches, and the core's dispatch
  MUST remain fused with the approval (constitution II). Because orders are placed from the home
  repository (D24), not this one, the `ask` rule matching `sf order dispatch` MUST live in Claude
  Code's user-scope settings, which apply in every repository: `runner setup` MUST add it there
  (and print that it changed that file), and MUST refuse with `PROMPT_RULE_CONFLICT`, exit 2,
  changing nothing, if that file already holds an `allow` rule matching the command. Before
  recording `operator_prompt`, `order dispatch` MUST check that the user-scope settings hold the
  `ask` rule, and that neither the user-scope settings nor the current repository's project or local
  settings hold an `allow` rule that matches the command or a wrapper or interpreter able to run it
  (for example `uv run`, `env`, `bash`); otherwise it MUST refuse with `PROMPT_RULE_MISSING`, exit 2,
  recording nothing. The same conflict rule applies to `runner setup`'s `PROMPT_RULE_CONFLICT`. The
  user home these files are found under MUST come from the operating system's account record, not
  from `HOME`. A contract test MUST assert that no settings file shipped in the
  repository, written by `runner setup`, or written by the factory for a runner contains an `allow`
  rule matching the command. Every dispatch MUST follow a
  prompt Angel answered, and the recorded approval source MUST say which: `operator_prompt` when the
  process environment carries Claude Code's session marker and none of the factory's runner
  markers; otherwise `operator_terminal`, only after the command, attached to an interactive
  terminal, asked Angel to type the order id and he typed it exactly. Without an interactive
  terminal, or on a mismatch, it MUST refuse with `PROMPT_REQUIRED`, exit status 2, recording
  nothing. Before prompting or consuming the approval it MUST also check the configured runner home exactly
  as a launch would (FR-008, FR-010) and refuse with `RUNNER_HOME_UNSET` or `RUNNER_HOME_UNSAFE`,
  exit 2, with no status change; it MUST also make one real call to Claude under the runner home
  and refuse with `RUNNER_AUTH_MISSING` (not signed in) or `RUNNER_PROBE_FAILED` (no answer for
  another reason, such as no network), exit 2, approval not consumed; the launch-time check stays as
  the backstop. It MUST refuse with
  `RUNNER_CONTEXT`, recording nothing, when a runner marker is present: the marker variable every
  factory launch sets, a `HOME` other than the account's own home, or an ancestor process working
  inside the factory's runner directory. `operator_signal`
  is no longer recorded by any shipped path.
- **FR-005**: `order status` MUST, in one call: settle a `launching` order (resolve), observe a
  `running` one, verify one whose run has finished, tear down one that is `delivered`, `partial`,
  `failed` or `cancelled` and not yet released, and print the resulting status. On a `draft` or
  `sealed` order, or one already released, it MUST call no runner. A teardown refusal MUST be
  printed as its refusal code alongside the status, with exit status 2.
- **FR-005a**: `order teardown <id>` MUST run the core's teardown (with transcript capture) and
  print the order id and status, or the refusal code; it exists to retry a refused teardown.
- **FR-005b**: `order cancel <id>` MUST cancel a `sealed` or `running` order through the core
  (which stops and tears down a running session, saving transcripts first) and print the order id
  and `cancelled`; any other status, `launching` included, is refused with `INVALID_TRANSITION`,
  exit status 2, as the lifecycle table has no cancel edge from it.
- **FR-005c**: `order list` MUST print one line per order (id, repository, status, last event time),
  newest first, optionally filtered by `--repo` and `--status`; an empty result prints nothing and
  exits 0.
- **FR-006**: Every command MUST print only fixed fields built from ids and structured data (order
  id, status, event type and time, request hash, check counts by outcome, refusal code), never
  runner, transcript or command output (constitution V). With `--json` the same fields MUST be
  printed as one JSON object.
- **FR-007**: Exit status MUST be 0 on success, 2 on a refusal (with the refusal code printed), 64
  on a usage error and 1 on any other failure, with no traceback or exception text printed.
```

#### now
```markdown
- **FR-003**: `order new` MUST take: `--intent "<text>"` (required); exactly one brief source,
  `--brief "<text>"` or `--from <path>`; `--runner <id>` (default `claude@local`); `--model <name>`
  (default from the factory configuration; none configured and no flag → `MISSING_FIELD` naming
  `model`); one or more `--verify "<command>"` (required, D23); `--report <path>` (required, the
  repository-relative path of the report file the run must leave on its branch); and
  optionally `--time-limit <seconds>` (default and maximum as in spec 001). The repository is the
  current working tree's root and `base_sha` its HEAD commit at creation. `--from` MUST read a
  regular file inside that working tree and freeze its content into the brief at creation, so the
  sealed hash covers the exact text. Refusals, each creating nothing: a URL →
  `UNSUPPORTED_SOURCE`; a path outside the repository or a symlink → `INVALID_SOURCE`; a missing
  file → `SOURCE_NOT_FOUND`; more than 256 KiB → `SOURCE_TOO_LARGE`; empty brief →
  `MISSING_FIELD` naming `brief`; no intent → `MISSING_FIELD` naming `intent`; no verify command →
  `MISSING_FIELD` naming `verify`; no or empty report path → `MISSING_FIELD` naming `report`; not
  a git repository or no commits → `INVALID_FIELD` naming
  `repo`. A working tree with uncommitted changes is not refused, but `order new` MUST print the
  fixed field `uncommitted_changes: true`, because the run's checkout starts at `base_sha` and will
  not see them. The deliverable predicate is the branch, at least one commit past base, the verify
  commands, an empty task list (`tasks: []`) and the `--report` path as `report_path`; `pr` is
  `optional` until spec 009. The launch description MUST carry the `claude@local` launch arguments
  (spec 004 data model `args`): the brief, the repository root and `base_sha` as stored at creation,
  permission mode `acceptEdits`, and the branch `factory/<order id>`, filled at seal.
- **FR-004**: `order dispatch` MUST be the only command that dispatches, and the core's dispatch
  MUST remain fused with the approval (constitution II). Because orders are placed from the home
  repository (D24), not this one, the `ask` rule matching `sf order dispatch` MUST live in Claude
  Code's user-scope settings, which apply in every repository: `runner setup` MUST add it there
  (and print that it changed that file), and MUST refuse with `PROMPT_RULE_CONFLICT`, exit 2,
  changing nothing, if that file already holds an `allow` rule matching the command. Before
  recording `operator_prompt`, `order dispatch` MUST check that the user-scope settings hold the
  `ask` rule, and that neither the user-scope settings nor the current repository's project or local
  settings hold an `allow` rule that matches the command or a wrapper or interpreter able to run it
  (for example `uv run`, `env`, `bash`); otherwise it MUST refuse with `PROMPT_RULE_MISSING`, exit 2,
  recording nothing. The same conflict rule applies to `runner setup`'s `PROMPT_RULE_CONFLICT`. The
  user home these files are found under MUST come from the operating system's account record, not
  from `HOME`. A contract test MUST assert that no settings file shipped in the
  repository, written by `runner setup`, or written by the factory for a runner contains an `allow`
  rule matching the command. Every dispatch MUST follow a
  prompt Angel answered, and the recorded approval source MUST say which: `operator_prompt` when the
  process environment carries Claude Code's session marker and none of the factory's runner
  markers; otherwise `operator_terminal`, only after the command, attached to an interactive
  terminal, asked Angel to type the order id and he typed it exactly. Without an interactive
  terminal, or on a mismatch, it MUST refuse with `PROMPT_REQUIRED`, exit status 2, recording
  nothing. Before prompting or consuming the approval it MUST also check the configured runner home exactly
  as a launch would (FR-008, FR-010) and refuse with `RUNNER_HOME_UNSET` or `RUNNER_HOME_UNSAFE`,
  exit 2, with no status change; it MUST also make one real call to Claude under the runner home
  and refuse with `RUNNER_AUTH_MISSING` (not signed in) or `RUNNER_PROBE_FAILED` (no answer for
  another reason, such as no network), exit 2, approval not consumed; the launch-time check stays as
  the backstop. It MUST refuse with
  `RUNNER_CONTEXT`, recording nothing, when a runner marker is present: the marker variable every
  factory launch sets, a `HOME` other than the account's own home, or an ancestor process working
  inside the factory's runner directory. `operator_signal`
  is no longer recorded by any shipped path.
- **FR-005**: `order status` MUST, in one call: settle a `launching` order (resolve), observe a
  `running` one, verify one whose run has finished, tear down one that is `delivered`, `partial`,
  `failed` or `cancelled` and not yet released, and print the resulting status. On a `draft` or
  `sealed` order, or one already released, it MUST call no runner. A teardown refusal MUST be
  printed as its refusal code alongside the status, with exit status 2.
- **FR-005a**: `order teardown <id>` MUST run the core's teardown (with transcript capture) and
  print the order id and status, or the refusal code; it exists to retry a refused teardown.
- **FR-005b**: `order cancel <id>` MUST cancel a `sealed` or `running` order through the core
  (which stops and tears down a running session, saving transcripts first) and print the order id
  and `cancelled`; any other status, `launching` included, is refused with `INVALID_TRANSITION`,
  exit status 2, as the lifecycle table has no cancel edge from it.
- **FR-005c**: `order list` MUST print one line per order (id, repository, status, last event time),
  newest first, optionally filtered by `--repo` and `--status`; an empty result prints nothing and
  exits 0.
- **FR-006**: Every command MUST print only fixed fields built from ids and structured data (order
  id, status, event type and time, request hash, check counts by outcome, refusal code), never
  runner, transcript or command output (constitution V). With `--json` the same fields MUST be
  printed as one JSON object.
- **FR-007**: Exit status MUST be 0 on success, 2 on a refusal (with the refusal code printed), 64
  on a usage error and 1 on any other failure, with no traceback or exception text printed.
```

#### why
Angel's first paid acceptance run (2026-12-22) failed at launch with LAUNCH_NOT_FOUND: the claude@local runner refuses a launch description without its args mapping, which sf order new never wrote, and the fake runner the CLI tests use does not check it.

### A-003 · revision · **Decision**: `runner setup` merges
date: 2026-12-22
issue: T168 first paid run

#### was
```markdown
- **Decision**: `runner setup` merges `{"permissions": {"ask": ["Bash(sf order dispatch:*)"]}}` into the
  user-scope `settings.json` (created if absent; read-modify-write keeping every other key; written to a
  temp file and renamed, with the file's mode kept). A symlinked settings file is refused with
  the code `USER_SETTINGS_LINKED`, never replaced; the file is re-read just
  before the rename and the write is abandoned (`USER_SETTINGS_CHANGED`) if Claude Code changed it.
- **Which files are read**: user scope, plus the current repository's `.claude/settings.json` and
  `.claude/settings.local.json` (where a "don't ask again" answer is written). The user home is taken from
  the password database (`pwd.getpwuid(os.getuid()).pw_dir`), never from `HOME`, so a session that points
  `HOME` elsewhere cannot substitute a settings file, and the data directory is found the same way.
- **What counts as a conflict** (refused `PROMPT_RULE_CONFLICT` at setup, `PROMPT_RULE_MISSING` at
  dispatch): any `allow` entry matching the dispatch command (`Bash`, `Bash(*)`, `Bash(sf:*)`,
  `Bash(sf order:*)`, the exact rule) **or** any wrapper or interpreter allow rule that could run it
  without a prompt: `Bash(uv:*)`, `Bash(uv run:*)`, `Bash(uvx:*)`, `Bash(env:*)`, `Bash(bash:*)`,
  `Bash(sh:*)`, `Bash(zsh:*)`, `Bash(python:*)`, `Bash(python3:*)`, `Bash(xargs:*)`, `Bash(exec:*)`,
  `Bash(nohup:*)`, `Bash(timeout:*)`, `Bash(command:*)`. The list is a constant with a test per entry.
- **Residuals** (named in the plan's deviation row): managed (enterprise) settings are not read; how
  Claude Code matches compound commands (`cd x && sf order dispatch`) against an `ask` rule is
  `[unverified]` and the acceptance run records one attempt.
- **Evidence**: Claude Code permission documentation (checked 2026-12-15): an explicit `ask` rule prompts
  in every mode; `dontAsk` and headless runs deny it.
- **Alternatives rejected**: project-scope rule only (does not apply in the home repo, D24); a
  `PreToolUse` hook (a script the agent could be steered to edit).
```

#### now
```markdown
- **Decision**: `runner setup` merges `{"permissions": {"ask": ["Bash(sf order dispatch:*)"]}}` into the
  user-scope `settings.json` (created if absent; read-modify-write keeping every other key; written to a
  temp file and renamed, with the file's mode kept). A symlinked settings file whose target already holds
  the rule is left as it is (nothing to write); one that would need the rule written through the link
  is refused with the code `USER_SETTINGS_LINKED`, never replaced; the file is re-read just
  before the rename and the write is abandoned (`USER_SETTINGS_CHANGED`) if Claude Code changed it.
- **Which files are read**: user scope, plus the current repository's `.claude/settings.json` and
  `.claude/settings.local.json` (where a "don't ask again" answer is written). The user home is taken from
  the password database (`pwd.getpwuid(os.getuid()).pw_dir`), never from `HOME`, so a session that points
  `HOME` elsewhere cannot substitute a settings file, and the data directory is found the same way.
- **What counts as a conflict** (refused `PROMPT_RULE_CONFLICT` at setup, `PROMPT_RULE_MISSING` at
  dispatch): any `allow` entry matching the dispatch command (`Bash`, `Bash(*)`, `Bash(sf:*)`,
  `Bash(sf order:*)`, the exact rule) **or** any wrapper or interpreter allow rule that could run it
  without a prompt: `Bash(uv:*)`, `Bash(uv run:*)`, `Bash(uvx:*)`, `Bash(env:*)`, `Bash(bash:*)`,
  `Bash(sh:*)`, `Bash(zsh:*)`, `Bash(python:*)`, `Bash(python3:*)`, `Bash(xargs:*)`, `Bash(exec:*)`,
  `Bash(nohup:*)`, `Bash(timeout:*)`, `Bash(command:*)`. The list is a constant with a test per entry.
- **Residuals** (named in the plan's deviation row): managed (enterprise) settings are not read; how
  Claude Code matches compound commands (`cd x && sf order dispatch`) against an `ask` rule is
  `[unverified]` and the acceptance run records one attempt.
- **Evidence**: Claude Code permission documentation (checked 2026-12-15): an explicit `ask` rule prompts
  in every mode; `dontAsk` and headless runs deny it.
- **Alternatives rejected**: project-scope rule only (does not apply in the home repo, D24); a
  `PreToolUse` hook (a script the agent could be steered to edit).
```

#### why
Angel's first paid acceptance setup (2026-12-22) was refused USER_SETTINGS_LINKED on a stow-managed ~/.claude/settings.json link that already held the ask rule, so any operator who manages dotfiles with symlinks could never finish setup.

### A-004 · revision · is a symlink or changed by Claude Code during setup
date: 2026-12-22
issue: T168 first paid run

#### was
```markdown
| `~/.claude/settings.json` is a symlink or changed by Claude Code during setup | refused with fixed codes, never replaced |
```

#### now
```markdown
| `~/.claude/settings.json` is a symlink or changed by Claude Code during setup | a link whose target already holds the rule is left as it is; otherwise refused with fixed codes, never replaced |
```

#### why
Angel's first paid acceptance setup (2026-12-22) was refused USER_SETTINGS_LINKED on a stow-managed ~/.claude/settings.json link that already held the ask rule, so any operator who manages dotfiles with symlinks could never finish setup.

### A-005 · revision · FR-003
date: 2026-12-22
impact: tests/integration/test_cli_launch_args.py rewritten for dontAsk; test_cli_journey.py::test_status_prints_what_the_run_is_doing and test_status_prints_no_run_once_the_order_ended added; the other FR-003 to FR-007 tests still valid.

#### was
```markdown
- **FR-003**: `order new` MUST take: `--intent "<text>"` (required); exactly one brief source,
  `--brief "<text>"` or `--from <path>`; `--runner <id>` (default `claude@local`); `--model <name>`
  (default from the factory configuration; none configured and no flag → `MISSING_FIELD` naming
  `model`); one or more `--verify "<command>"` (required, D23); `--report <path>` (required, the
  repository-relative path of the report file the run must leave on its branch); and
  optionally `--time-limit <seconds>` (default and maximum as in spec 001). The repository is the
  current working tree's root and `base_sha` its HEAD commit at creation. `--from` MUST read a
  regular file inside that working tree and freeze its content into the brief at creation, so the
  sealed hash covers the exact text. Refusals, each creating nothing: a URL →
  `UNSUPPORTED_SOURCE`; a path outside the repository or a symlink → `INVALID_SOURCE`; a missing
  file → `SOURCE_NOT_FOUND`; more than 256 KiB → `SOURCE_TOO_LARGE`; empty brief →
  `MISSING_FIELD` naming `brief`; no intent → `MISSING_FIELD` naming `intent`; no verify command →
  `MISSING_FIELD` naming `verify`; no or empty report path → `MISSING_FIELD` naming `report`; not
  a git repository or no commits → `INVALID_FIELD` naming
  `repo`. A working tree with uncommitted changes is not refused, but `order new` MUST print the
  fixed field `uncommitted_changes: true`, because the run's checkout starts at `base_sha` and will
  not see them. The deliverable predicate is the branch, at least one commit past base, the verify
  commands, an empty task list (`tasks: []`) and the `--report` path as `report_path`; `pr` is
  `optional` until spec 009. The launch description MUST carry the `claude@local` launch arguments
  (spec 004 data model `args`): the brief, the repository root and `base_sha` as stored at creation,
  permission mode `acceptEdits`, and the branch `factory/<order id>`, filled at seal.
- **FR-004**: `order dispatch` MUST be the only command that dispatches, and the core's dispatch
  MUST remain fused with the approval (constitution II). Because orders are placed from the home
  repository (D24), not this one, the `ask` rule matching `sf order dispatch` MUST live in Claude
  Code's user-scope settings, which apply in every repository: `runner setup` MUST add it there
  (and print that it changed that file), and MUST refuse with `PROMPT_RULE_CONFLICT`, exit 2,
  changing nothing, if that file already holds an `allow` rule matching the command. Before
  recording `operator_prompt`, `order dispatch` MUST check that the user-scope settings hold the
  `ask` rule, and that neither the user-scope settings nor the current repository's project or local
  settings hold an `allow` rule that matches the command or a wrapper or interpreter able to run it
  (for example `uv run`, `env`, `bash`); otherwise it MUST refuse with `PROMPT_RULE_MISSING`, exit 2,
  recording nothing. The same conflict rule applies to `runner setup`'s `PROMPT_RULE_CONFLICT`. The
  user home these files are found under MUST come from the operating system's account record, not
  from `HOME`. A contract test MUST assert that no settings file shipped in the
  repository, written by `runner setup`, or written by the factory for a runner contains an `allow`
  rule matching the command. Every dispatch MUST follow a
  prompt Angel answered, and the recorded approval source MUST say which: `operator_prompt` when the
  process environment carries Claude Code's session marker and none of the factory's runner
  markers; otherwise `operator_terminal`, only after the command, attached to an interactive
  terminal, asked Angel to type the order id and he typed it exactly. Without an interactive
  terminal, or on a mismatch, it MUST refuse with `PROMPT_REQUIRED`, exit status 2, recording
  nothing. Before prompting or consuming the approval it MUST also check the configured runner home exactly
  as a launch would (FR-008, FR-010) and refuse with `RUNNER_HOME_UNSET` or `RUNNER_HOME_UNSAFE`,
  exit 2, with no status change; it MUST also make one real call to Claude under the runner home
  and refuse with `RUNNER_AUTH_MISSING` (not signed in) or `RUNNER_PROBE_FAILED` (no answer for
  another reason, such as no network), exit 2, approval not consumed; the launch-time check stays as
  the backstop. It MUST refuse with
  `RUNNER_CONTEXT`, recording nothing, when a runner marker is present: the marker variable every
  factory launch sets, a `HOME` other than the account's own home, or an ancestor process working
  inside the factory's runner directory. `operator_signal`
  is no longer recorded by any shipped path.
- **FR-005**: `order status` MUST, in one call: settle a `launching` order (resolve), observe a
  `running` one, verify one whose run has finished, tear down one that is `delivered`, `partial`,
  `failed` or `cancelled` and not yet released, and print the resulting status. On a `draft` or
  `sealed` order, or one already released, it MUST call no runner. A teardown refusal MUST be
  printed as its refusal code alongside the status, with exit status 2.
- **FR-005a**: `order teardown <id>` MUST run the core's teardown (with transcript capture) and
  print the order id and status, or the refusal code; it exists to retry a refused teardown.
- **FR-005b**: `order cancel <id>` MUST cancel a `sealed` or `running` order through the core
  (which stops and tears down a running session, saving transcripts first) and print the order id
  and `cancelled`; any other status, `launching` included, is refused with `INVALID_TRANSITION`,
  exit status 2, as the lifecycle table has no cancel edge from it.
- **FR-005c**: `order list` MUST print one line per order (id, repository, status, last event time),
  newest first, optionally filtered by `--repo` and `--status`; an empty result prints nothing and
  exits 0.
- **FR-006**: Every command MUST print only fixed fields built from ids and structured data (order
  id, status, event type and time, request hash, check counts by outcome, refusal code), never
  runner, transcript or command output (constitution V). With `--json` the same fields MUST be
  printed as one JSON object.
- **FR-007**: Exit status MUST be 0 on success, 2 on a refusal (with the refusal code printed), 64
  on a usage error and 1 on any other failure, with no traceback or exception text printed.
```

#### now
```markdown
- **FR-003**: `order new` MUST take: `--intent "<text>"` (required); exactly one brief source,
  `--brief "<text>"` or `--from <path>`; `--runner <id>` (default `claude@local`); `--model <name>`
  (default from the factory configuration; none configured and no flag → `MISSING_FIELD` naming
  `model`); one or more `--verify "<command>"` (required, D23); `--report <path>` (required, the
  repository-relative path of the report file the run must leave on its branch); and
  optionally `--time-limit <seconds>` (default and maximum as in spec 001). The repository is the
  current working tree's root and `base_sha` its HEAD commit at creation. `--from` MUST read a
  regular file inside that working tree and freeze its content into the brief at creation, so the
  sealed hash covers the exact text. Refusals, each creating nothing: a URL →
  `UNSUPPORTED_SOURCE`; a path outside the repository or a symlink → `INVALID_SOURCE`; a missing
  file → `SOURCE_NOT_FOUND`; more than 256 KiB → `SOURCE_TOO_LARGE`; empty brief →
  `MISSING_FIELD` naming `brief`; no intent → `MISSING_FIELD` naming `intent`; no verify command →
  `MISSING_FIELD` naming `verify`; no or empty report path → `MISSING_FIELD` naming `report`; not
  a git repository or no commits → `INVALID_FIELD` naming
  `repo`. A working tree with uncommitted changes is not refused, but `order new` MUST print the
  fixed field `uncommitted_changes: true`, because the run's checkout starts at `base_sha` and will
  not see them. The deliverable predicate is the branch, at least one commit past base, the verify
  commands, an empty task list (`tasks: []`) and the `--report` path as `report_path`; `pr` is
  `optional` until spec 009. The launch description MUST carry the `claude@local` launch arguments
  (spec 004 data model `args`): the brief, the repository root and `base_sha` as stored at creation,
  permission mode `dontAsk`, and the branch `factory/<order id>`, filled at seal.
- **FR-004**: `order dispatch` MUST be the only command that dispatches, and the core's dispatch
  MUST remain fused with the approval (constitution II). Because orders are placed from the home
  repository (D24), not this one, the `ask` rule matching `sf order dispatch` MUST live in Claude
  Code's user-scope settings, which apply in every repository: `runner setup` MUST add it there
  (and print that it changed that file), and MUST refuse with `PROMPT_RULE_CONFLICT`, exit 2,
  changing nothing, if that file already holds an `allow` rule matching the command. Before
  recording `operator_prompt`, `order dispatch` MUST check that the user-scope settings hold the
  `ask` rule, and that neither the user-scope settings nor the current repository's project or local
  settings hold an `allow` rule that matches the command or a wrapper or interpreter able to run it
  (for example `uv run`, `env`, `bash`); otherwise it MUST refuse with `PROMPT_RULE_MISSING`, exit 2,
  recording nothing. The same conflict rule applies to `runner setup`'s `PROMPT_RULE_CONFLICT`. The
  user home these files are found under MUST come from the operating system's account record, not
  from `HOME`. A contract test MUST assert that no settings file shipped in the
  repository, written by `runner setup`, or written by the factory for a runner contains an `allow`
  rule matching the command. Every dispatch MUST follow a
  prompt Angel answered, and the recorded approval source MUST say which: `operator_prompt` when the
  process environment carries Claude Code's session marker and none of the factory's runner
  markers; otherwise `operator_terminal`, only after the command, attached to an interactive
  terminal, asked Angel to type the order id and he typed it exactly. Without an interactive
  terminal, or on a mismatch, it MUST refuse with `PROMPT_REQUIRED`, exit status 2, recording
  nothing. Before prompting or consuming the approval it MUST also check the configured runner home exactly
  as a launch would (FR-008, FR-010) and refuse with `RUNNER_HOME_UNSET` or `RUNNER_HOME_UNSAFE`,
  exit 2, with no status change; it MUST also make one real call to Claude under the runner home
  and refuse with `RUNNER_AUTH_MISSING` (not signed in) or `RUNNER_PROBE_FAILED` (no answer for
  another reason, such as no network), exit 2, approval not consumed; the launch-time check stays as
  the backstop. It MUST refuse with
  `RUNNER_CONTEXT`, recording nothing, when a runner marker is present: the marker variable every
  factory launch sets, a `HOME` other than the account's own home, or an ancestor process working
  inside the factory's runner directory. `operator_signal`
  is no longer recorded by any shipped path.
- **FR-005**: `order status` MUST, in one call: settle a `launching` order (resolve), observe a
  `running` one and, while it stays `running`, print as `run` what the run was seen doing (`running`,
  `waiting`, `finished`, `unknown` or `unreadable`), verify one whose run has finished, tear down one that is `delivered`, `partial`,
  `failed` or `cancelled` and not yet released, and print the resulting status. On a `draft` or
  `sealed` order, or one already released, it MUST call no runner. A teardown refusal MUST be
  printed as its refusal code alongside the status, with exit status 2.
- **FR-005a**: `order teardown <id>` MUST run the core's teardown (with transcript capture) and
  print the order id and status, or the refusal code; it exists to retry a refused teardown.
- **FR-005b**: `order cancel <id>` MUST cancel a `sealed` or `running` order through the core
  (which stops and tears down a running session, saving transcripts first) and print the order id
  and `cancelled`; any other status, `launching` included, is refused with `INVALID_TRANSITION`,
  exit status 2, as the lifecycle table has no cancel edge from it.
- **FR-005c**: `order list` MUST print one line per order (id, repository, status, last event time),
  newest first, optionally filtered by `--repo` and `--status`; an empty result prints nothing and
  exits 0.
- **FR-006**: Every command MUST print only fixed fields built from ids and structured data (order
  id, status, event type and time, request hash, check counts by outcome, refusal code), never
  runner, transcript or command output (constitution V). With `--json` the same fields MUST be
  printed as one JSON object.
- **FR-007**: Exit status MUST be 0 on success, 2 on a refusal (with the refusal code printed), 64
  on a usage error and 1 on any other failure, with no traceback or exception text printed.
```

#### why
The first real order stopped seven seconds in at a permission prompt that no one could see, and `order status` showed only `running`; with `acceptEdits` it would have held until the six-hour limit. D20 had already chosen `dontAsk` plus an allowlist, which A-002 missed.

### A-006 · revision · FR-011
date: 2026-12-22
impact: tests/integration/test_claude_local_launch.py::test_launch_env_marker_and_settings_file rewritten; an order launched before this change and collected after it reports its settings as changed.

#### was
```markdown
- **FR-011**: Each launch MUST pass a settings file the factory writes into the order's own
  directory (outside the worktree). It MUST deny every `sf` command and `git push`, and its
  content MUST be a fixed factory constant. Every launch MUST also set the factory's runner marker
  variable in the session environment. At collect, the runner MUST report in its outputs whether the
  file is still present with exactly the constant's SHA-256; a missing file counts as changed.
- **FR-012**: Verification MUST record a `settings` check for every order launched under this
  feature: `pass` when the settings file is unchanged, `fail` with reason `SETTINGS_CHANGED`
  otherwise. A `fail` makes the order `partial`, as for any other failing check (006). This feature
  owns the `settings` check kind; spec 008 references it and does not define it again.
```

#### now
```markdown
- **FR-011**: Each launch MUST pass a settings file the factory writes into the order's own
  directory (outside the worktree). It MUST allow file edits only inside the
  checkout, deny every `sf` command, `git push` and the tools with which a session starts itself again
  later (`CronCreate`, `Monitor`, `ScheduleWakeup`), and its
  content MUST be a fixed factory constant. Every launch MUST also set the factory's runner marker
  variable in the session environment. At collect, the runner MUST report in its outputs whether the
  file is still present with exactly the constant's SHA-256; a missing file counts as changed.
- **FR-012**: Verification MUST record a `settings` check for every order launched under this
  feature: `pass` when the settings file is unchanged, `fail` with reason `SETTINGS_CHANGED`
  otherwise. A `fail` makes the order `partial`, as for any other failing check (006). This feature
  owns the `settings` check kind; spec 008 references it and does not define it again.
```

#### why
Under `dontAsk` a file edit is refused unless a rule allows it, and a run is now read as finished once its session goes quiet, which a session able to wake itself would break.

