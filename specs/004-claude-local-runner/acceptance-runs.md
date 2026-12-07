# claude@local acceptance runs

One line per run of `SF_ACCEPTANCE=1 task acceptance:claude-local`, appended by
`scripts/acceptance_claude_local.py`. Token usage is read from the session transcript; nothing here
is a spend limit.

| date (UTC) | CLI version | tokens | seconds | result |
| --- | --- | --- | --- | --- |
| 2026-12-06 | unreadable | unreadable | unreadable | fail |
| 2026-12-06 | 2.1.337 (Claude Code) | 170484 | 13.9 | pass |
| 2026-12-07 | 2.1.337 (Claude Code) | 167348 | 8.4 | pass |
