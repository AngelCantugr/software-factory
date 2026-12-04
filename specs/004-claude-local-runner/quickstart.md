# Quickstart: validating `claude@local`

1. Spike (T001, on your machine; spends under a few cents): run the commands listed in `s4-findings.md`
   and fill its `[unverified]` rows. Expect: every row `[verified: run]` or a recorded negative.
2. Default suite (no real CLI, no spend): `uv run pytest -q`. Expect: passes, 0 skipped, the new
   `tests/unit/test_claude_local_*`, `tests/integration/test_claude_local_*` included.
3. Acceptance (real CLI, paid, uses a small model and a tiny brief): `SF_ACCEPTANCE=1 task acceptance:claude-local`, answer
   `yes` at the prompt that names the model. Expect: exit 0, one new line in `acceptance-runs.md`,
   `claude agents --json --all` shows 0 sessions named `factory/ord_*` afterwards (teardown runs `claude stop` then `claude rm`).
4. Cleanup check (after a failed order remove leftovers by hand: `git -C <repo> worktree remove <root>/<id>/work`, `git -C <repo> branch -D factory/<id>`, `rm -r <root>/<id>`): `git -C <repo> branch --list 'factory/*'` is empty and `<root>` holds no `ord_*`.
