# sf order CLI acceptance runs

One line per run of `SF_ACCEPTANCE=1 SF_ACCEPTANCE_TARGET=sf uv run python scripts/acceptance_claude_local.py`,
appended by `scripts/acceptance_claude_local.py`. Token usage is read from the order's saved transcripts
plus the headless compound-command session; nothing here is a spend limit.

| date (UTC) | CLI version | tokens | seconds | result |
| --- | --- | --- | --- | --- |
