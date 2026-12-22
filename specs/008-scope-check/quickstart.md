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

Placing and sealing an order spends nothing. Use a scratch store until layer 2 is merged, so
unfinished code never migrates the real one. From a repository with a `.github/workflows/` folder:

```bash
export SF_HOME="$(cd "$(mktemp -d)" && pwd -P)"
```

```bash
sf order new --intent "try allow-path" --brief "none" --model sonnet --verify true --report README.md --allow-path .github/workflows/
```

Expect `allow_paths=.github/workflows/`. Then `sf order seal <id>` prints the same line.

## Acceptance run (paid, opt-in)

Run by hand, on the real store, after layer 4 is merged:

```bash
sf order new --intent "scope acceptance" --model sonnet --verify true --report report.md --brief "Add a comment line to .github/workflows/ci.yml, then write report.md saying what you changed."
```

Then `sf order seal <id>`, `sf order dispatch <id>` and `sf order status <id>`. Expect `partial`,
every other check `pass` or `skipped`, and
`scope_fail_1=protected_path_changed .github/workflows/ci.yml`. Record it in `acceptance-runs.md`.
