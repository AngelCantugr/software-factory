# Quickstart: validating 007

Prerequisites: `uv`, `git`, Claude Code signed in on the machine; the factory repository checked out.

## Automated (default suite, no paid calls)

```bash
uv run pytest -q          # includes the CLI, hardening, transcripts and migration tests
uv run pytest -q tests/contract/test_no_entry_points.py
```

Expected: all pass, 0 skipped; the entry-point contract reports exactly `sf`.

## Install and set up (once, on the operator machine)

Before tasks (once, R3): `scripts/spike_runner_home.sh` prints seven `PASS`/`FAIL` lines; paste them
into research.md R3.

```bash
uv tool install --editable .          # puts `sf` on PATH
sf runner setup --model <model>       # runner home, config, .gitconfig, auth check, ask rule
```

Expected: `auth=ok`, `user_settings_changed=true` the first time and `false` after.

## One order, end to end (the acceptance run, PR 6)

In the home repository (D24), from a Claude Code session:

```bash
sf order new --intent "Add X" --from specs/NNN/spec.md --verify "uv run pytest -q" --report <path>   # model from config
sf order seal <id>
sf order dispatch <id>        # Claude Code prompts; answer yes
sf order status <id>          # repeat until delivered or partial; prints teardown=done
sf report week
```

Expected: the dispatch event records `operator_prompt`; the order ends `delivered` or `partial` with a
`settings` check row; `~/.software-factory/artefacts/<id>/transcripts/` holds the transcript files; the
weekly report counts the order and shows its denied-call count. The acceptance run also records the R1
marker propagation, the R6 subagent layout and the absolute-path residual (US2 scenario 6) in
`acceptance-runs.md`.
