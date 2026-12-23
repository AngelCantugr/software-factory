# Contract: verification and port changes

## `Verifier.changes(repo, base, head) -> list[Change]`

The net tree difference (research R1), one entry per path that differs, no rename pairing. Raises on
any git failure; the caller records `check_error`. It runs no checkout and no command.

`tests/fakes/verifier.py` answers `[]` unless a test scripts it, so tests of other checks do not
change their setup.

## `Verifier.tree_paths(repo, rev) -> list[str]`

Every path in the tree of `rev`, as git stores it, for FR-019. Raises on any git failure; the
caller records `check_error`. `tests/fakes/verifier.py` answers `[]` unless a test scripts it.

## `software_factory/scope.py` (pure, no I/O)

The one home of the rules. Used by `verification_checks.py` (verdicts), `core.py` (seal) and `cli.py`
(refusal and printing).

| Function | Gives |
|---|---|
| `allow_paths_problem(value)` | whether FR-009 refuses the value |
| `offences(changes, argvs, existing, allow_paths, colliding=())` | `(path, reason)` pairs, byte-sorted (FR-003 to FR-008). `argvs` are the verify commands already split by the caller; `existing` holds the arguments found at base. The caller removes a leading `./` from both. An argument also counts as existing when a changed path equal to it ignoring case and Unicode form existed at base. `colliding` is what `colliding_paths` found |
| `colliding_paths(changes, head_paths)` | the changed paths a checkout of head would merge with another spelling (FR-019) |
| `checkout_name(path)` | `path` folded for case and Unicode form, as arguments and changed paths are compared |
| `escape(text)` | the printable form (research R7), uncut |

## Core reads

`get_allow_paths(actor, order_id) -> list[str] | None`: the sealed list of one order (`[]` when the field is
absent), for every actor that may call `get_order`. It returns escaped strings, so no raw path
reaches actor `model`. It returns `None` for a draft (as `sealed_hash` does) and for a sealed value
FR-009 refuses.

## Seal

`seal_order` refuses an invalid `allow_paths` as `INVALID_FIELD`, `field=allow_paths`, in the
existing `INVALID_FIELD` position of the check order (before `UNKNOWN_RUNNER`).

## Order of reads in `evaluate`

`scope` is judged before any verify command runs, because those commands execute session-written code
with access to the source repository's objects. Its rows are still appended last. It calls
`is_ancestor` itself (the `commits` row may stop before asking); a raise there is `check_error`.
