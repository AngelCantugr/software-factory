# Contract: verification and port changes

## `Verifier.changes(repo, base, head) -> list[Change]`

The net tree difference (research R1), one entry per path that differs, no rename pairing. Raises on
any git failure; the caller records `check_error`. It runs no checkout and no command.

`tests/fakes/verifier.py` answers `[]` unless a test scripts it, so tests of other checks do not
change their setup.

## `software_factory/scope.py` (pure, no I/O)

The one home of the rules. Used by `verification_checks.py` (verdicts), `core.py` (seal) and `cli.py`
(refusal and printing).

| Function | Gives |
|---|---|
| `allow_paths_problem(value)` | whether FR-009 refuses the value |
| `offences(changes, verify_commands, allow_paths)` | `(path, reason)` pairs, byte-sorted (FR-003 to FR-008) |
| `escape(text)` | the printable form (research R7), uncut |

## Core reads

`get_allow_paths(actor, order_id) -> list[str]`: the sealed list of one order (`[]` when the field is
absent), for every actor that may call `get_order`. It returns escaped strings, so no raw path
reaches actor `model`.

## Seal

`seal_order` refuses an invalid `allow_paths` as `INVALID_FIELD`, `field=allow_paths`, in the
existing `INVALID_FIELD` position of the check order (before `UNKNOWN_RUNNER`).
