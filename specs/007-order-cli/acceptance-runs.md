# sf order CLI acceptance runs

One line per run of `SF_ACCEPTANCE=1 SF_ACCEPTANCE_TARGET=sf uv run python scripts/acceptance_claude_local.py`,
appended by `scripts/acceptance_claude_local.py`. Token usage is read from the order's saved transcripts
plus the headless compound-command session; nothing here is a spend limit.

| date (UTC) | CLI version | tokens | seconds | result |
| --- | --- | --- | --- | --- |
| 2026-12-22 | unreadable | unreadable | unreadable | fail |
| 2026-12-22 | unreadable | unreadable | unreadable | fail |
| 2026-12-22 | 2.1.354 (Claude Code) | 174213 | 19.8 | pass |

## T168 attest: run 3, 2026-12-22 (UTC), pass

- **Order**: `ord_58fb1679a65a9974`, in the home repository, model `claude-haiku-5-5`, CLI 2.1.354.
- **Dispatch event `approval_source`**: `operator_prompt`.
- **Final status**: `delivered`, `checks_pass=6`, `checks_skipped=1` (the optional `pr` check), `teardown=done`. Its `settings` check row (check 7) is `pass`.
- **Saved transcripts** under `artefacts/ord_58fb1679a65a9974/transcripts/`: 1 file.
- **Probe**: 0 of the FR-010 locations found through `HOME` (the verify probe passed with `HOME` set to the runner home).
- **Absolute-path residual** (US2 scenario 6): the operator home was readable by absolute path from the runner home. Recorded as the expected residual, not blocked.
- **R1 marker propagation**: not observed in this run. The run recorded that `operator_prompt` was accepted with `CLAUDECODE=1` and no `SF_RUNNER_CONTEXT`, but it did not observe the marker inside the runner session.
- **R6 subagent layout**: not observed in this run. The saved set was one main transcript file (`<session id>.jsonl`), with no subdirectory and no subagent files, so no subagent layout was seen.
- **Compound command** (R5): refused, the second order stayed `sealed`. The headless session's `permission_denials` held one denied `Bash` call, `cd . && sf order dispatch <compound order id>`.
- **Weekly report**: `report week` counted this order's dispatch (`this_week_dispatched=3`), and its `denied_calls` entry for this order is `0`.
- **Earlier runs**: run 1 failed because `order new` stored no launch arguments (fixed in T216/T217). Run 2 failed because the operator's own `claude` login had expired (precheck added in T224).
