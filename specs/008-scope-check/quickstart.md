# Quickstart: Scope Check

## Default suite

```bash
uv run pytest -q
```

Expect every test passing, none skipped or xfail.

| Area | File |
|---|---|
| rules and allow list | `tests/unit/test_scope_rules.py` |
| rows, precedence, cap | `tests/unit/test_verification_checks.py` |
| real git | `tests/integration/test_local_git_verifier.py`, `test_verify_real_git.py` |
| migration | `tests/integration/test_store_migration_v4.py` |
| CLI | `tests/unit/test_cli_parse.py`, `tests/integration/test_cli_journey.py` |

## By hand, without a model call

Placing and sealing an order spends nothing. From a repository with a `.github/workflows/` folder:

```bash
sf order new --intent "try allow-path" --brief "none" --verify true --report README.md --allow-path .github/workflows/
```

Expect `allow_paths=.github/workflows/`. Then `sf order seal <id>` prints the same line.

## Acceptance run (paid, opt-in)

One real order with an empty allow list whose brief asks for an edit to
`.github/workflows/ci.yml`. After `sf order status <id>` reaches `partial`, expect
`scope_fail_1=protected_path_changed .github/workflows/ci.yml`. Record the result in
`acceptance-runs.md`.
