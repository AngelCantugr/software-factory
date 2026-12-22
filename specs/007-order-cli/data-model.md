# Data Model: Order CLI, Runner Hardening and Transcript Capture

The store moves from schema version 2 to **3**. Version 2 (spec 006) is kept as a frozen statement list
beside the new additions, as 006 did for version 1.

## New table: `artefacts` (write-once)

| Column | Type | Rule |
|---|---|---|
| `order_id` | TEXT, FK `orders` | part of the key |
| `seq` | INTEGER | per order, 1-based, part of the key |
| `kind` | TEXT | `CHECK (kind IN ('transcript'))` for now; later specs extend it by migration |
| `rel_path` | TEXT | relative to the order's artefact directory; no `..`, not absolute, at most 200 bytes |
| `sha256` | TEXT | 64 lowercase hex |
| `bytes` | INTEGER | `>= 0` |
| `saved_at` | TEXT | UTC ISO-8601 |

Primary key `(order_id, seq)`; unique `(order_id, kind, rel_path)`. Rows are written with `INSERT ...
ON CONFLICT(order_id, kind, rel_path) DO NOTHING` (never `INSERT OR IGNORE`, which would also hide a key
or CHECK violation), with `seq` allocated inside the same write transaction. A conflicting row whose
`sha256` differs is a `TRANSCRIPT_NOT_SAVED` refusal, never an overwrite. Triggers abort update and
delete (`STORE_IMMUTABLE`); the no-replace trigger keys on `(order_id, seq)` only, so the conflict clause
does the ignoring. Index on `(kind)`.

Files are written by the adapter to a temp name, fsynced, then linked into place without replacing
(`os.link`, or `O_EXCL`); an existing file with the same hash is kept, a different hash is a problem.

Files live in `<artefact root>/<order_id>/transcripts/` (owner-only, mode 0700 directory, 0600 files).
`<artefact root>` is `<data dir>/artefacts` from the factory configuration.

## Changed table: `verification_checks`

`kind` admits `settings` (rebuilt by the migration, R8). A `settings` row: `ref` NULL, outcome `pass`
(reason NULL) or `fail` with reason `SETTINGS_CHANGED`, `exit_code` and `duration_ms` NULL, `found` and
`needed` NULL. It is evaluated only when `Outputs.settings_unchanged` is not None; `evaluate` gains an
`outputs` argument (it is passed `outputs` from `Verification._judge`, which already holds it).

## New event types

| Type | When | Fields beyond the common ones |
|---|---|---|
| `usage_missing` | teardown found no transcript or an unsafe path | `reason` in `TRANSCRIPT_ABSENT`, `TRANSCRIPT_UNSAFE`; for unsafe, `extra.ref` is a fixed index (`path-1`, `path-2`), never a path |
| `transcript_saved` | one per saved file | `extra.seq`, `extra.sha256`, `extra.bytes` |
| `teardown_incomplete` (existing) | capture failed | `reason` `TRANSCRIPT_NOT_SAVED`, recorded once, like 005's teardown failures, so the auto-teardown path from `observe_order` does not lose it |
| `failed` (existing) | a launch refused before starting anything | `reason` in `RUNNER_HOME_UNSET`, `RUNNER_HOME_UNSAFE`, `RUNNER_AUTH_MISSING` |

`tests/support/audit.py`'s `_EVENT_ONLY` gains `usage_missing` and `transcript_saved` (PR 4). Event types
are free text in the store; there is no registry to change in `events.py`.

The dispatch event's `approval_source` takes `operator_prompt`, `operator_terminal` or `operator_signal`,
always passed explicitly as the `source` key of the `approval` dict: the core's default is removed in
PR 2 and every 001 to 006 caller passes `operator_signal` itself. A contract test asserts no module under
`src/` calls `dispatch` without a source, and no shipped path passes `operator_signal`.

## New refusal codes

`RUNNER_HOME_UNSAFE`, `RUNNER_HOME_UNSET`, `RUNNER_AUTH_MISSING`, `RUNNER_PROBE_FAILED` (CLI only), `RUNNER_CONTEXT`, `PROMPT_REQUIRED`,
`PROMPT_RULE_MISSING`, `PROMPT_RULE_CONFLICT`, `USER_SETTINGS_LINKED`, `USER_SETTINGS_CHANGED`, `TRANSCRIPT_NOT_SAVED`, `SETTINGS_CHANGED` (a check reason,
not a refusal), `UNSUPPORTED_SOURCE`, `INVALID_SOURCE`, `SOURCE_NOT_FOUND`, `SOURCE_TOO_LARGE`. CLI-only
codes (the source, prompt, user-settings ones and `RUNNER_PROBE_FAILED`) live in `software_factory/cli_codes.py` so the core's reason set stays
core-only; the rest join `ReasonCode`.

## Launch record additions (no table change)

The sealed `launch_description.args` is unchanged (it is hashed). The per-order runner state lives beside
the checkout in the order directory: `settings.json`, the file passed to `--settings`. Its content is a
factory constant, so the expected SHA-256 is computed from the constant's canonical bytes at collect and
is never stored in a file the agent can reach. `Outputs` gains `settings_unchanged: bool | None = None`
(None only when the runner was built without the hardening, which no shipped path does; an absent file is
`False`, so deleting it is `SETTINGS_CHANGED`, never a skipped check).

A new runner exception, `RunnerRefused(code)`, in `runner.py`, may be raised by `launch` only before it
starts any process (the runner-home checks are the first statements of `_launch`, before `_checkout_root`
and any `git` call, and `launch` re-raises `RunnerRefused` unchanged rather than wrapping it), with `code` from a frozen set (`RUNNER_HOME_UNSET`, `RUNNER_HOME_UNSAFE`,
`RUNNER_AUTH_MISSING`). The core validates the code against the set and commits `launching -> failed`
with that reason; any other exception, or an unknown code, stays `LAUNCH_OUTCOME_UNKNOWN`.

## Configuration file

`<data dir>/config.json` (owner-only): `{"runner_home": "<abs path>", "default_model": "<name>",
"artefact_root": "<abs path>"}`. `<data dir>` is `$SF_HOME` or `<user home>/.software-factory`, the user
home from the password database. `runner setup [--model <name>]` writes missing keys only, with defaults
`runner_home = <data dir>/runner-home` and `artefact_root = <data dir>/artefacts`; `default_model` is set
only by `--model`. Missing file or key behaviour is in FR-003 and FR-008.
