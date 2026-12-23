# Commands

- `uv sync`
- `task test` (= `uv run pytest -q`)
- `uv tool install --editable .` installs `sf`
- `task runner:time`, `task observation:time`: timing gates, run the suite repeatedly and write `specs/*/timings.md`
- `task acceptance:claude-local*`, `SF_ACCEPTANCE=1`: PAID real-CLI runs, Angel's only; agents never run them
