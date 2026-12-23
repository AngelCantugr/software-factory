# Contract: the `sf` command

One console script. Data directory: `$SF_HOME` or `<user home>/.software-factory`, the user home read
from the password database, never `HOME` (holds the store, `config.json`, artefacts). Every command prints fixed fields, `--json` prints one JSON object with the same keys
(FR-006). Exit status: 0 success, 2 refusal (code printed), 64 usage, 1 other (FR-007).

| Command | Calls (core) | Prints (fixed fields) | Refusals |
|---|---|---|---|
| `sf order new --intent T (--brief T \| --from P) [--runner R] [--model M] --verify C... --report P [--time-limit S] [--allow-path P]...` | `create_order` (predicate: `branch`, `min_commits_past_base: 1`, `verify`, `tasks: []`, `report_path` from `--report`, `pr: optional`, `allow_paths` from `--allow-path` in the given order) | `order_id`, `status=draft`, `base_sha`, `uncommitted_changes`, `allow_paths` (each entry escaped as 008 FR-012 sets out, uncut, separated by one space, `[]` when empty; an array with `--json`) | `MISSING_FIELD(intent\|brief\|verify\|report\|model)`, `UNSUPPORTED_SOURCE`, `INVALID_SOURCE`, `SOURCE_NOT_FOUND`, `SOURCE_TOO_LARGE`, `INVALID_FIELD(repo\|allow_paths)` | (amended: A-001, A-004)
| `sf order seal ID` | `seal_order` | `order_id`, `status=sealed`, `request_hash`, `allow_paths` (read back from the sealed request, printed as for `order new`) | the core's seal refusals | (amended: A-005)
| `sf order dispatch ID` | `sealed_hash`, then `dispatch` (after the checks below) | `order_id`, `status`, `approval_source` | `RUNNER_CONTEXT`, `PROMPT_REQUIRED`, `PROMPT_RULE_MISSING`, `RUNNER_HOME_UNSET`, `RUNNER_HOME_UNSAFE`, `RUNNER_AUTH_MISSING`, `RUNNER_PROBE_FAILED`, `ORDER_NOT_FOUND`, the core's dispatch refusals |
| `sf order status ID` | `resolve` or `observe_order` (actor `core`, the only actor they accept), `verify_order`, `teardown_order` as the status calls for | `order_id`, `status`, `last_event`, `last_event_at`, `run` while the order stays `running` (`running`, `waiting`, `finished`, `unknown`, `unreadable`), check counts by outcome once verified, then for failing `scope` rows `scope_fail_1` to `scope_fail_10` (in row order: the reason and the escaped path, or the reason alone for a row without a path) and `scope_more` (`+N more`, N being `found` minus the lines shown, only when above 0), `teardown` (`done`, `refused:<code>`, `n/a`) | `ORDER_NOT_FOUND` | (amended: A-003, A-007)
| `sf order teardown ID` | `teardown_order` | `order_id`, `status` | `TRANSCRIPT_NOT_SAVED`, `TEARDOWN_INCOMPLETE`, `STOP_UNCONFIRMED`, `HASH_MISMATCH`, `INVALID_TRANSITION`, `ORDER_NOT_FOUND` |
| `sf order cancel ID` | `cancel_order` | `order_id`, `status=cancelled` | `INVALID_TRANSITION`; after the cancel commits, a teardown failure (`TRANSCRIPT_NOT_SAVED`, `STOP_UNCONFIRMED`, `TEARDOWN_INCOMPLETE`) prints that code with `status=cancelled`, exit 2, and `sf order teardown` retries |
| `sf order list [--repo R] [--status S]` | `list_orders` | one line per order: `order_id`, `repo`, `status`, `last_event_at` (from the order's last event via `get_events`; `updated_at` misses event-only appends) | none |
| `sf report week` | `list_orders`, `get_events` per order, `list_artefacts` per order (all core reads) | see FR-017, FR-018 | none |
| `sf runner setup [--model M]` | `runner_home.setup` and `user_settings` | `runner_home`, `default_model`, `user_settings_changed`, `auth` | `RUNNER_AUTH_MISSING` (prints the sign-in step from contracts/runner-hardening.md "Setup", verbatim, pinned by a test), `RUNNER_PROBE_FAILED`, `RUNNER_HOME_UNSAFE`, `PROMPT_RULE_CONFLICT`, `USER_SETTINGS_LINKED`, `USER_SETTINGS_CHANGED` |

`order status` on a `failed` order whose reason is `RUNNER_HOME_UNSET`, `RUNNER_HOME_UNSAFE` or
`RUNNER_AUTH_MISSING` also prints the fixed field `next=sf runner setup`. `order status` on a `failed`
order that never got a handle prints `teardown=n/a` (it calls no teardown,
which would refuse `INVALID_TRANSITION`). New core reads, both PR 2, both actor `operator` only:
`sealed_hash(actor, order_id)` returns the sealed request hash of a `sealed` order and `None` for any
other status, with no refusal of its own, so `dispatch` keeps its own refusals and audit event
(`ALREADY_DISPATCHED`, `NOT_SEALED`, `ORDER_CANCELLED`, `dispatch_refused`) and `list_artefacts(actor,
order_id)` returns `(seq, kind, sha256, bytes, saved_at)` rows, never a path.

The denied-call parser reads at most 64 MiB per file and 1 MiB per line; a longer line is skipped and the
order's count becomes `unknown`.

## `order dispatch` checks, in this order (all before the core is called, none consumes the approval)

0. `h = sealed_hash("operator", order_id)` (`ORDER_NOT_FOUND` if none). If `h` is `None`, skip steps 2 to
   4 and call `dispatch` with `approval={"request_hash": None, "source": <the source step 3 or 4 would
   pick>}` only to get the core's status refusal and its audit event; it can never launch, because the
   core refuses a non-`sealed` order before it reads the approval. Step 1 still runs first.
1. Runner marker present → `RUNNER_CONTEXT`: `SF_RUNNER_CONTEXT` set; or `HOME` differs from the
   password-database home (a runner's `HOME` is the runner home, and config is never looked up under
   `HOME`); or any ancestor process's working directory is under the runner root (the ancestry walk
   `claude_local_control` already has for Linux and macOS, `_parent_pid` and `_proc_directories` /
   `_lsof_directories`; an unreadable ancestry is not a marker).
2. Configured runner home present and safe (FR-008, FR-010) → else `RUNNER_HOME_UNSET` or
   `RUNNER_HOME_UNSAFE`; the real auth probe (contracts/runner-hardening.md) answers → else
   `RUNNER_AUTH_MISSING` or `RUNNER_PROBE_FAILED`.
3. `CLAUDECODE=1` in the environment: user-scope settings hold the `ask` rule, and no conflicting `allow`
   (R5: exact or wildcard matches and wrapper rules) is in user scope or the current repository's
   `.claude/settings.json` or `.claude/settings.local.json` → else `PROMPT_RULE_MISSING`; source
   `operator_prompt`.
4. No `CLAUDECODE`: stdin and stdout are terminals and the typed text equals the order id → source
   `operator_terminal`; otherwise `PROMPT_REQUIRED` and nothing recorded. The prompt shows the order id
   and the first 12 hex characters of `h`. A Claude Code Bash tool has no
   terminal, so a session that lost `CLAUDECODE` always gets `PROMPT_REQUIRED`.
5. `dispatch(actor="operator", order_id, approval={"request_hash": h, "source": source})`. The source is
   a key of the `approval` dict; the signature stays `dispatch(actor, order_id, approval)`.

The core validates `source` against `{operator_prompt, operator_terminal, operator_signal}` and refuses
anything else, or a missing source, with `APPROVAL_REQUIRED`. `operator_signal` is not reachable from `sf`.

## Contract tests this surface owns

- `tests/contract/test_status_writes.py` (PR 2): `status` is assigned only from `lifecycle.transition`
  results, by an AST scan of `src/` (FR-002).
- `tests/contract/test_no_dispatch_allow.py` (PR 5): no settings file in the repository, none written by
  `runner setup` (run against a temp home), and no per-order runner settings file has an `allow` that R5
  counts as a conflict (FR-004).
- `tests/contract/test_dispatch_source.py` (PR 2): every `dispatch(` call under `src/` passes an
  `approval` dict with an explicit `source` key, and none passes `operator_signal`.

## Entry-point contract test (FR-001)

`tests/contract/test_no_entry_points.py` asserts: `[project.scripts]` is exactly `{"sf": "software_factory.cli:main"}`;
no `gui-scripts` or `entry-points`; no `__main__.py`; no server or MCP import; `cli.py` imports only
`software_factory` modules and the standard library.
