# S7 findings: sessions that end, stop, die and get removed

Run on 2026-12-07 (task T001), macOS, `claude --version` `2.1.339 (Claude Code)` (research.md was
written against help on 2.1.337, S4 against 2.1.336). Everything here was observed on a real session
unless it is marked `[unverified]`.

## Outside the S7 rules: read before PR 2

1. **`stop` leaves processes the session started running.** research.md R2 says that in this case "the
   spec is amended before PR 2". That rule is triggered.
2. **R2's candidate fix cannot work as written.** Signalling the session `pid`'s process group would
   miss them: every command the session ran had its own process group, different from the session's.
3. **An externally killed session is restarted by the CLI and runs its command again.** R1 only covers
   "keeps `working`" (it does keep it), not that work resumes while the processes of the killed run are
   still alive.

## Effect on each research.md rule

| Rule | Observed | Effect |
|---|---|---|
| R1 states | `working`, `blocked`, `done`, `stopped`, `failed` all observed with the meanings in the table | Table holds. `failed` is producible, so `RUN_FAILED` stays reachable (see Q1 for the only route found) |
| R1 killed or post-restart | Killed: stays `working`, then restarted. Post-restart: `[unverified]` | Rule holds for the state; see point 3 above |
| R2 stopped keeps no `pid`/`status` | Neither key present after `stop` | Check stands as designed |
| R2 `stop` leaves processes | It does | **Amend the spec before PR 2** (points 1 and 2) |
| R3 `rm` and the runner's worktree or branch | Both untouched, uncommitted file kept | No amendment |
| R3 `--cwd` on a deleted checkout | Still lists the session | No fallback needed |
| R5 transcript path | `/`, `.` and `_` become `-` | Path confirmed; that its mtime advances with activity is `[unverified]` (Q2) |
| R9 prompt answers itself | Still blocked after 6 minutes | Rule not triggered |

## How the sessions were run

Throwaway worktrees of this repository under `$REPO/.spec-kit-dev/s7-spike/` (git-ignored), one branch
`spike/s7-*` each. `$REPO` is the checkout under `$HOME`. Launched the way the runner launches, with
the runner's three-variable environment:

```sh
env -i PATH="$PATH" HOME="$HOME" USER="$USER" claude --bg --model claude-haiku-5-5 \
  --permission-mode acceptEdits --setting-sources "" --strict-mcp-config \
  [--allowedTools ...] -n s7-spike-<letter> -- "<brief>"
```

Each start printed `backgrounded · <id> · s7-spike-<letter>` and exited 0. The first also printed
`Starting background service…`.

Every listing below is filtered to the spike's own names:

```sh
claude agents --json --all | jq '.[] | select((.name//"") | startswith("s7-spike-"))'
```

| Session | Brief | Purpose |
|---|---|---|
| a | write `note.txt`, reply | finished; `stop`/`rm` sequence; uncommitted change |
| b | reply `ok` | finished; checkout deleted, then `rm` without `stop` |
| d | detach two processes, one background command, one foreground command | `stop` while working |
| e | one background command, one foreground command | killed from outside; failed |
| f | reply `ok`, with `--settings` pointing `ANTHROPIC_BASE_URL` at closed `127.0.0.1:1`, `CLAUDE_CODE_MAX_RETRIES=1` | attempt at a failed session |
| g | run `python3 -c 'print(7)'`, not pre-approved | unanswered permission prompt |
| h | one background command, one foreground command | which of `stop`/`rm` ends the background command |

## Q1: listed `state`, `status` and `pid`

| Situation | `state` | `status` | `pid` | Notes |
|---|---|---|---|---|
| working (for comparison) | `working` | `busy` | present | |
| finished naturally | `done` | `idle` | **present** | kept for at least 80 s (not watched longer) |
| finished, then `stop` | `done` | key absent | key absent | state stays `done`, not `stopped` |
| stopped while working or blocked | `stopped` | key absent | key absent | |
| permission-blocked | `blocked` | `waiting` | present | extra key `waitingFor: "permission prompt"` |
| API unreachable | `blocked` | `idle` | present | no `waitingFor` |
| failed | `failed` | key absent | key absent | |
| externally killed, 6 s later | `working` | key absent | key absent | |
| externally killed, 25 s later | `working` | `busy` | **new pid** | restarted by the CLI |
| post-restart of the machine | `[unverified]` | `[unverified]` | `[unverified]` | the machine was not restarted |

Entry keys: `cwd,id,kind,name,pid,sessionId,startedAt,state,status` (plus `waitingFor` when waiting);
`kind` was `background`. Without a live process the entry is `cwd,id,kind,name,sessionId,startedAt,state`.

Observed lines (trimmed to the relevant keys):

```text
a, finished:        {"state":"done","status":"idle","pid":29183}
a, after stop:      {"state":"done","status":null,"pid":null}      (null = key absent)
d, after stop:      {"state":"stopped","status":null,"pid":null}
g, unanswered:      {"state":"blocked","status":"waiting","pid":29647,"waitingFor":"permission prompt"}
f, API unreachable: {"state":"blocked","status":"idle","pid":29735}
e, 6 s after kill:  {"state":"working","status":null,"pid":null}
e, 25 s after kill: {"state":"working","status":"busy","pid":30283}
e, failed:          {"state":"failed","status":null,"pid":null}
```

**Externally killed.** `kill -9 <pid>` on e's own listed `pid` (its working directory was checked
first). The new process started 12 s later and ran the foreground command again: a second `sleep 6333`
appeared next to the `sleep 6333` and `sleep 6666` left from before the kill, all three alive.

**Failed.** The only route found: delete e's checkout (`git worktree remove --force`), then
`kill -9` its new `pid`. It read `failed` within 15 s and stayed so for 90 s. An unreachable API (f)
did **not** give `failed`; it stayed `blocked` for 6 minutes until stopped. Whether the CLI also marks
a session `failed` for other reasons (repeated crashes with the checkout present, for instance) is
`[unverified]`.

## Q2: transcript path and directory mangling (R5)

For `cwd` `$REPO/.spec-kit-dev/s7-spike/wt_a.v1` the transcript was

```text
$HOME/.claude/projects/<mangled $REPO>--spec-kit-dev-s7-spike-wt-a-v1/<sessionId>.jsonl
```

found with `ls` on that directory only; mode `-rw-------`, directory `drwx------`. So in the whole
absolute path `/`, `.` and `_` each become `-`, and an existing `-` stays (`/.spec` gives `--spec`).
Session b's matched the same rule. A second session in the same checkout (h) added its own file to the
same directory. The file is still there after `claude rm`.

**Last-activity time.** The source is the modification time of this transcript file (research.md R5).
One reading was taken, of session a after it finished:

```text
stat -f '%Sp %z bytes mtime=%Sm %N' -t %T <that file>
  ->  -rw------- 356421 bytes mtime=15:33:31 <that file>
```

The listing first read `done` for a at 15:33:32, so the mtime matched the end of that run. The file was
not read a second time or during a run, so **whether the mtime advances as a session works, and whether
it stays still while one is blocked or idle, is `[unverified]`**.

The `cwd` here contained no symlink, so "mangled from the realpath" rests on S4 row 21 (the listing
gives the realpath). Spaces, other punctuation and very long paths are `[unverified]`.

## Q3: does `stop` end the processes the session started?

**Only the foreground command.** Each command was a one-line script ending in `exec sleep <unique
number>`, so `ps` finds it by that number. Session d (session `pid` 29234), before `claude stop`:

```sh
ps -axo pid=,ppid=,pgid=,sess=,command= | grep -E 'sleep (6111|6222|6333|6444|6555|6666)$|sh (bg|fg)\.sh$' | grep -v grep
```

```text
  pid  ppid  pgid sess  command
29618     1 29616    0  sleep 6444
29620     1 29620    0  sleep 6555
29623 29621 29621    0  sleep 6111
29624 29622 29622    0  sleep 6222
29718 29716 29716    0  sleep 6666      (session e)
29719 29717 29717    0  sleep 6333      (session e)
```

Parent chains, by following `ppid` up to pid 1:

```sh
chain() { local p=$1 out=""; while [ -n "$p" ] && [ "$p" -gt 1 ]; do out="$out $p"; p=$(ps -o ppid= -p $p | tr -d ' '); done; echo "$out 1"; }
for p in $(ps -axo pid=,command= | grep -E 'sleep (6111|6222|6444|6555)$' | grep -v grep | awk '{print $1}'); do
  echo "$(ps -o command= -p $p): chain$(chain $p)"; done
```

```text
sleep 6444: chain 29618 1
sleep 6555: chain 29620 1
sleep 6111: chain 29623 29621 29234 29224 29170 1
sleep 6222: chain 29624 29622 29234 29224 29170 1
```

Then `claude stop 32cd9a36`, and 10 s later:

```sh
ps -axo pid=,ppid=,pgid=,command= | grep -E 'sleep (6111|6222|6444|6555)$' | grep -v grep
ps -o pid=,stat= -p 29234 || echo "session pid 29234 gone"
```

```text
29618     1 29616 sleep 6444
29620     1 29620 sleep 6555
29623 29621 29621 sleep 6111
session pid 29234 gone
```

Then a second `claude stop`, `claude rm 32cd9a36`, and the same search again
(`ps -axo pid=,ppid=,command= | ...`), which listed only 29618 (`sleep 6444`) and 29620
(`sleep 6555`).

Summary for d:

| Process | How it was started | Parent chain | After `stop` | After `rm` |
|---|---|---|---|---|
| `sleep 6222` | foreground Bash tool call | shell, then session `pid` | ended | |
| `sleep 6111` | Bash tool with `run_in_background` | shell, then session `pid` | **alive** | gone (see h) |
| `sleep 6444` | `nohup sleep 6444 &` in a script | pid 1 | **alive** | **alive** |
| `sleep 6555` | new session (`start_new_session=True`) | pid 1 | **alive** | **alive** |

`claude stop 32cd9a36` printed `stopped 32cd9a36`, exit 0; the listing then showed `stopped` with no
`pid` and no `status`, **while three of those processes were still running**. A listing that passes
R2's check therefore does not prove nothing is running.

Session h isolated the background command (`sleep 6777`; its foreground one was `sleep 6888`; h's
parent chains were not walked):

```sh
ps -axo pid=,ppid=,pgid=,command= | grep -E 'sleep (6777|6888)$' | grep -v grep    # before stop
claude stop ba2f7218
ps -axo command= | grep -E '^sleep (6777|6888)$'      # repeated about every 15 s for 2 minutes
claude stop ba2f7218                                  # then, after about 12 s:
ps -axo pid=,ppid=,command= | grep -E 'sleep 6777$' | grep -v grep
claude rm ba2f7218                                    # then the same ps after about 12 s
```

```text
before stop:         31595 31594 31594 sleep 6777
                     31597 31596 31596 sleep 6888
15:35:40..15:37:26:  sleep 6777   (every reading; 6888 never listed)
after second stop:   31595 31594 sleep 6777
after rm:            (no output)
```

**Killed and failed runs** (e): the processes of the killed run survived the restart, the second kill,
`stop` and `rm`. Checked after each step with
`ps -axo pid=,ppid=,command= | grep -E 'sleep (6333|6666)$' | grep -v grep`; the last reading, after
`rm`, still listed 29718 (`sleep 6666`), 29719 and 30516 (both `sleep 6333`; 30516 was started by the
restarted process).

**Facts for the amendment.** Process groups. For e, the session's group was read with
`ps -o pgid= -p 29510` (29510, so it led its own group), and its commands were in groups 29716 and
29717. The commands of d and h were also in groups of their own (29621, 29622, 31594, 31596), none
equal to the session `pid`; the session's group number itself was not printed for d or h. The detached
and orphaned processes left at the end (29618, 29620, 29718, 29719, 30516) all had their working
directory inside the checkout, read with `lsof -a -p <pid> -d cwd -Fn`; nothing forces a process to
keep it there.

What a *finished* (`done`) session's background command does under `stop` is `[unverified]`.

## Q4: exit behaviour of `stop` and `rm`

| Session before | Command | Output | Exit | Listing after |
|---|---|---|---|---|
| finished (`done`, live) | `claude stop <id>` | `stopped <id>` | 0 | `done`, no `pid`/`status` |
| finished, already stopped | `claude stop <id>` | `stopped <id>` | 0 | unchanged |
| finished, already stopped | `claude rm <id>` | `removed <id>` | 0 | gone |
| finished, never stopped | `claude rm <id>` | `removed <id>` | 0 | gone, process ended |
| `stopped` | `claude stop <id>` | `stopped <id>` | 0 | `stopped` |
| `stopped` | `claude rm <id>` | `removed <id>` | 0 | gone |
| `failed` | `claude stop <id>` | `stopped <id>` | 0 | still `failed` |
| `failed` | `claude rm <id>` | `removed <id>` | 0 | gone |
| already removed | `claude rm <id>` | `No session matching '<id>'` | **1** | |
| already removed | `claude stop <id>` | `No session matching '<id>'. Run 'claude agents' to list running sessions.` | **1** | |

`rm` on a session that is still `working` or `blocked`, and `stop` during the gap before a killed
session restarts, are `[unverified]`.

## Q5: `rm` and a runner-made worktree with uncommitted changes

Untouched. Session a's worktree was made with `git worktree add -b spike/s7-a` and held the untracked
`note.txt` the session wrote. After `claude rm`:

```text
git worktree list        ->  .../wt_a.v1 51bb82a [spike/s7-a]
git status --porcelain   ->  ?? note.txt
git rev-parse --short refs/heads/spike/s7-a  ->  51bb82a
cat note.txt             ->  ok
```

A modified tracked file and commits on the branch were not tried (`[unverified]`).

## Q6: `agents --json --all --cwd <deleted dir>`

Still lists the session, both for a finished live one (b) and a failed one (e):

```text
claude agents --json --all --cwd <spike>/wt_b  ->  {"name":"s7-spike-b","state":"done","status":"idle","pid":29184}
claude agents --json --all --cwd <spike>/wt_e  ->  {"name":"s7-spike-e","state":"failed"}
```

`claude rm` then removed b normally (exit 0).

## Q7: a `--bg` session at an unanswered permission prompt

It waits. Session g (`acceptEdits`) read `blocked` / `waiting` / `permission prompt` at the first
listing and unchanged 6 minutes later, with a live `pid`. It did not answer, deny or end on its own.
`claude stop` then gave `stopped`. Behaviour beyond 6 minutes is `[unverified]`, as is whether a given
command such as `sleep 600` prompts at all in `acceptEdits`.

## Also observed (not asked by T001)

The recorded request of the haiku sessions that reached the API declared a server tool `advisor`
(`advisor_20260301`) with model `claude-opus-5-5`, despite `--setting-sources "" --strict-mcp-config`.
It was never invoked: all assistant turns in the spike were `claude-haiku-5-5` apart from one
synthetic API-error message. Where the tool is enabled from was not checked. A run could therefore
consult a model other than the sealed one.

## Not run

Machine restart; retention of finished sessions over hours; spend (not measured for this spike).

## Cleanup

All seven sessions removed with `claude rm` (the filtered listing is empty). Every spike worktree
removed and every `spike/s7-*` branch deleted (`git worktree list` and `git branch --list 'spike/*'`
show none). The leftover processes were ended by pid after checking their working directory was inside
the spike folder; no process has a working directory there now. The empty folder
`$REPO/.spec-kit-dev/s7-spike/` and the CLI's own transcripts of these sessions remain.
