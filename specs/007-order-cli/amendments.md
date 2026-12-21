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

