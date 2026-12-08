# Quickstart: validating Claude Local Observation

Prerequisites: `uv`, git, and for the paid steps a logged-in `claude` CLI and a repository it already
trusts (004 quickstart). Contracts: [contracts/](contracts/). Events: [data-model.md](data-model.md).

## 1. Free: the default suite

```bash
uv run pytest -q
```

Expect 0 failed, 0 skipped. The 005 tests drive the stand-in CLI through finished, failed, blocked,
stopped, unknown and unreadable listings, the time limit with an injected clock, cancel, teardown and
the canary sweep. No real session starts.

## 2. Paid, once, before any adapter code: the S7 spike

Follow the S7 task in `tasks.md` and write `s7-findings.md`. Then check each "S7 rules" paragraph in
[research.md](research.md) against it.

## 3. Paid: acceptance

```bash
SF_ACCEPTANCE=1 task acceptance:claude-local-observe
```

Type `yes` when asked. Expect: one order polled to `finished` with at least one commit on
`factory/<order-id>` that survives teardown, one cancelled, one `failed` with `RUN_TIMED_OUT`; no
session and no checkout left; one new line in `acceptance-runs.md`.

## Cleaning up by hand after `stop_unconfirmed` or `teardown_incomplete`

```bash
claude agents --json --all
```

Stop and remove the order's session by its short id (`claude stop <id>`, `claude rm <id>`), then
kill anything still working in the order's checkout (`lsof -a -d cwd -F pn` lists each process with
its directory), then retry the teardown, with the store root and order id filled in:

```bash
uv run python -c "import sys; from software_factory.core import OrderCore; from software_factory.runners.claude_local import RUNNER_ID, ClaudeLocalRunner as R; print(OrderCore(sys.argv[1], {RUNNER_ID: R()}).teardown_order('operator', sys.argv[2]))" STORE_ROOT ORDER_ID
```

Causes to check for `teardown_incomplete`: the source repository moved (restore its path); a symlink in
the order's directory; the checkout's `.git` file was rewritten (remove the checkout by hand); the
sealed request no longer matches its hash.

## Before first observing orders that predate this feature

The first observation times out an old `running` order past 21600 s and tears down an old `cancelled`
one, deleting its checkout. Look in the runner root first and copy anything you want to keep.
