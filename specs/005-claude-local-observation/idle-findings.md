# Findings: a finished session that still reads `working`

Checked 2026-12-22 with Claude Code 2.1.354 on two real orders and on the real CLI talking to a scripted
local model server (no paid calls). Adds to `s7-findings.md`.

## What happened

| Order | Listed | Cause |
|---|---|---|
| `ord_a39c94fc5175a83e` | `blocked` / `waiting` / `permission prompt` | `acceptEdits` asked before a compound `Bash` command; nobody could see the prompt |
| `ord_7e61773a7f5746e5` | `working` / `idle` for 38 minutes | the turn had ended (`end_turn`) after 41 s; the label never moved |

## Why the label sticks

After each turn the CLI makes a separate, tool-less model call that reads the last message and answers with
one of `done`, `working`, `blocked` or `failed`. The label is that model's opinion, not a fact about the
process.

| Reply to that call | Listed afterwards |
|---|---|
| valid JSON, `done` | `done` / `idle` |
| not valid JSON, twice | `working` / `idle`, unchanged for as long as it was watched |

The second row reproduces the state of `ord_7e61773a7f5746e5`. Which reply that order's call really got is
`[unverified]`: the CLI does not keep it. The call's instructions also say a closing question is `blocked`.

## The rule built on it

A session labelled `working` or `blocked` is finished when no turn is running (`status` is `idle`, or the
process has ended and neither `pid` nor `status` is listed) and neither its transcript nor any subagent
transcript has changed for 300 s. The wait covers a subagent that is still thinking; `CronCreate`, `Monitor`
and `ScheduleWakeup` are denied, so a session cannot start itself again later. "Finished" claims only that
the run ended: verification decides what it produced.

## Permission modes (same CLI, same server)

Settings file `<order dir>/settings.json` with `"allow": ["Edit(/work/**)"]`:

| Call | `dontAsk` with the rule | `acceptEdits` |
|---|---|---|
| write in the checkout, dotfiles and new folders included | runs (without the rule: refused) | runs |
| write beside or above the checkout, or to the checkout's `.claude/` | refused | not checked in `--bg` |
| read-only `Bash` (`grep`, `head`, `;` between them) | runs | not checked in `--bg` |
| any other `Bash` (`python3 -c ...`) | refused | `--bg` waits (`s7-findings.md` Q7) |

A refusal is returned to the model at once and the session goes on.
