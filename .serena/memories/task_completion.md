# Done means

- `uv run pytest -q` green. Any skip fails the run, except the `/proc` test on macOS.
- Run it outside the agent command sandbox: `tests/unit/test_acceptance_wrapper.py` opens ptys and inside fails with "out of pty devices" (not a code failure).
- No lint, format or type-check step.
