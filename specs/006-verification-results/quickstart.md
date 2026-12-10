# Quickstart: validating Verification and Result Storage

Prerequisites: `uv`, git; for the paid step a logged-in `claude` CLI and a trusted repository (004
quickstart). Contracts: [contracts/](contracts/). Rows and reasons: [data-model.md](data-model.md).

## 1. Free: the default suite

```bash
uv run pytest -q
```

Expect 0 failed, 0 skipped. The 006 tests cover every check and reason code against the fake verifier,
real git repositories for the adapter (including the S3 replay: a failing-test-only commit is
`partial`, a failing test plus its fix is `delivered`), a hanging command stopped at an injected
limit, the claim and its takeover, crash points around the verify commit, and the version 1 to 2
migration. No real session starts.

## 2. Free: look at one verification by hand

After a test or acceptance run, with the store at `<root>/factory.db`:

```bash
sqlite3 <root>/factory.db "select order_id, outcome, head_sha from verifications;"
sqlite3 <root>/factory.db "select seq, kind, ref, outcome, reason, exit_code from verification_checks where order_id='ord_...' order by seq;"
```

## 3. Paid, once: acceptance

```bash
SF_ACCEPTANCE=1 task acceptance:verify
```

Type `yes` when asked. Expect one order verified `delivered` and one `partial`, each stored check
matching `git` on the kept checkout, no throwaway checkout left under the verification root, and one
new line in `acceptance-runs.md`.

## 4. Verify one order by hand (the operator)

After a finished run is recorded (`observe_order` returned `run: "finished"`):

```python
core.verify_order("operator", "ord_...")      # returns the stored result
core.get_verification("operator", "ord_...")  # reads it again, any time
core.teardown_order("operator", "ord_...")    # only now, to remove the kept checkout
```

A finished order cannot be torn down before it is verified; the way out of an order whose checkout is
gone is `cancel_order`.

## 5. Recovery

A `partial` order is final in this iteration: deliver by hand from `factory/<order-id>` or place a new
order. A checkout removed by hand leaves the order `running`; `cancel_order` ends it.
