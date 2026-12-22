# Contract: transcript capture (spec FR-013 to FR-016)

A **required** `Runner` method (R7):

```text
save_transcripts(order_id, handle, launch_description) -> Saved

Saved(files: tuple[SavedFile, ...], problems: tuple[Problem, ...])     # frozen dataclasses
SavedFile(rel_path, sha256, bytes)    # rel_path relative to <artefact root>/<order id>/
Problem = "TRANSCRIPT_UNSAFE" | "TRANSCRIPT_ABSENT"                    # fixed codes, no paths
```

The fake runner implements it with scripted results and call counts; a runner with no transcripts returns
`Saved((), ("TRANSCRIPT_ABSENT",))`. The core validates `Saved` as untrusted, as it does `Poll`:
`rel_path` matches `transcripts/[A-Za-z0-9._/-]{1,188}` (200 bytes at most, the store bound) with no `..`, `sha256` is 64 lowercase hex,
`bytes` a non-negative int, problems from the closed set. An invalid `Saved` is treated as a capture
failure.

## Adapter rules (`claude_local`)

The adapter is constructed with the artefact root. It lists the session's transcript files under the
runner home's project directory (R6) with `lstat`; copies each regular file with `O_NOFOLLOW` to a temp
name, hashing while copying; fsyncs file and directory; links it into place without replacing. An
existing target with the same hash is kept; a different hash, a symlink or another file type is a
`TRANSCRIPT_UNSAFE` problem (one per path, sorted). No file at all is one `TRANSCRIPT_ABSENT`. Any I/O
failure raises a bare `RunnerError`.

## Core rules (`RunControl._stop_and_release`, every teardown path)

Order, for teardown, auto-teardown from `observe_order` and `cancel_order`:

1. `cancel` (if stopping) → request-hash check → `save_transcripts` → one store write → `release`.
2. `RunnerError` or invalid `Saved` → no `release`; record `teardown_incomplete` with reason
   `TRANSCRIPT_NOT_SAVED` once per (type, reason), so an earlier `TEARDOWN_INCOMPLETE` does not hide it
   (`_commit_teardown` today dedupes by type only; PR 4 changes it and a test pins it) (as 005 records its teardown failures, so `observe_order`, which drops the
   returned code, still leaves a trace); `teardown_order` returns the refusal; a retry repeats from 1
   because `_owes_teardown` checks only for `released`.
3. The store write is one new store operation, `commit_artefacts(order_id, files, problems, version)`
   (added to SEAM in PR 4): artefact rows with `ON CONFLICT DO NOTHING`, a `transcript_saved` event per
   new row and a `usage_missing` event per problem not already recorded for (order, reason, index).
4. An order already `released` returns early as today.

A RED test pins the call order `cancel, save_transcripts, release` on the fake runner for each of the
three paths, and a canary test writes a marker string into a transcript and asserts it appears in no
command output, event, result or exception (FR-016).
