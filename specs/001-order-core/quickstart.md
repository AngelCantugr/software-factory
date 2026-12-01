# Quickstart: validating the order core

Runs the feature's checks end to end with the test runner. No entry point exists, so everything
goes through `pytest`.

## Prerequisites

- Python 3.12 or newer and `uv`.
- From the repository root: `uv sync` (installs `pytest` only).

## Run

```bash
uv run pytest -q     # or: task test
```

Expected: all tests pass, none skipped (constitution VII).

## Scenarios the suite proves

| Scenario | Spec | Where |
|---|---|---|
| Allowed and disallowed transitions; no event on refusal | FR-011, US4 AC4 | `tests/unit/test_lifecycle_transitions.py` |
| Lifecycle table equals its documentation | SC-006 | `tests/contract/test_lifecycle_doc.py` |
| Entry-point detector catches each bad tree; repo has none | FR-018 | `tests/unit/test_entry_points.py`, `tests/contract/test_no_entry_points.py` |
| Store safety: traversal id, symlinks, permissions, torn line, reconcile | FR-012, FR-014 | `tests/unit/test_store.py`, `tests/integration/test_store_atomicity.py` |
| Canonical hash; changing any one sealed field changes it | FR-003, SC-003 | `tests/unit/test_hashing.py` |
| Seal checks in order; crash between request and order files | FR-002, FR-004 | `tests/unit/test_seal.py` |
| Secret patterns caught and not caught, with path naming | FR-016 | `tests/unit/test_secret_scan.py` |
| Tampering with the stored model refuses dispatch | US1 AC6 | `tests/integration/test_tamper.py` |
| Dispatch refusal order, each approval-signal variant, model actor audited | FR-005, FR-019, FR-020 | `tests/unit/test_dispatch_checks.py` |
| One launch per order under 100 concurrent dispatches; launch log joined to `dispatched` events by hash | SC-001, SC-002 | `tests/integration/test_dispatch_concurrency.py` |
| Resolve found, not found, inconclusive; marker blocks resolve; in-process launch error then resolve reaches `running`/`failed`; late handle | FR-010, US3 | `tests/integration/test_resolve.py` |
| Crash at each dispatch step recovers without relaunch; recovered `dispatched` event passes the SC-002 join | FR-021, SC-005 | `tests/integration/test_crash_points.py` |
| Runner exception text never stored or returned | FR-015 | `tests/integration/test_runner_text.py` |
| Only dispatch accepts an approval | FR-009 | `tests/contract/test_approval_surface.py` |
| Order book listing, filters, cancel, every refusal leaves state unchanged | FR-013, FR-017, SC-004 | `tests/unit/test_order_book.py`, `tests/integration/test_refusal_sweep.py` |

## Manual check

After the suite passes, open a temporary store from a test and read `order.json`, `request.json`
and `events.jsonl` for one dispatched order. The approval source reads `operator_signal`, the
`dispatched` event carries the request hash, event versions rise by one, and no runner text
appears anywhere.
