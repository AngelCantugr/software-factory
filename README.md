<p align="center">
  <img src="docs/assets/logo-dark.svg" alt="software-factory logo: an inner loop and an outer loop crossing at a value diamond" width="320">
</p>

# software-factory

A personal software factory. You place an **order** (intent plus brief) from Claude Code, the
factory freezes it, you approve exactly that frozen order, an interchangeable **runner** does the
work, and the factory itself decides whether the result counts as done.

> **Status: early.** The order core, SQLite store, `claude@local` runner, verification and the `sf`
> CLI are built (specs 001 to 008), and verification commands are now confined (the first part of
> spec 009; PR delivery is not built yet). The gateway (MCP over HTTP) is not built yet. See
> [Roadmap](#roadmap).

## The four ideas

| Idea | One line |
|---|---|
| **Sealed order** | Anything that can change what runs is frozen and covered by a request hash. |
| **Prompted dispatch** | Only a human answer to a prompt for that exact order starts a run, once. |
| **Core decides done** | A runner's exit only means "finished". The core checks the sealed deliverable predicate. |
| **Ports and adapters** | The core never branches on runner kind. Every outside system sits behind a port. |

The factory never merges PRs. Scope is one person on one machine.

## What exists today

- **Order core** (`src/software_factory/core.py`): create, seal, dispatch, observe, cancel,
  verify, tear down. Lifecycle rules live in one table, documented in
  [docs/lifecycle.md](docs/lifecycle.md).
- **SQLite store** (WAL, `synchronous=FULL`) as the system of record for orders and events.
- **`claude@local` runner**: launches the Claude CLI on the host, with observation and cancel.
- **Verification**: a local-git verifier runs the sealed checks and commits the verdict. On macOS,
  each `--verify` command runs [confined](#what-verification-commands-can-use).
- **`sf` CLI** (`src/software_factory/cli.py`): places, seals, dispatches, and tracks orders from
  the terminal. See [Using the sf CLI](#using-the-sf-cli).

Planned: gateway (MCP over HTTP), more check kinds, PR delivery, memory recall, sandbox
and cloud runners. The full picture is in [docs/architecture.md](docs/architecture.md).

## Getting started

Requires Python 3.12+ and [uv](https://docs.astral.sh/uv/). There are no runtime dependencies.

```bash
uv sync                 # install the dev group (pytest)
uv run pytest -q        # run the suite (any skipped test fails the CI run)
```

[Task](https://taskfile.dev) wraps the common commands (`task --list` shows all of them):

| Command | What it does |
|---|---|
| `task test` | Run the test suite; any skipped test fails the run. |
| `task acceptance:claude-local` | Opt-in, **paid** run of the runner against the real Claude CLI (`SF_ACCEPTANCE=1`). |
| `task acceptance:claude-local-observe` | Opt-in, paid run of observe, cancel and the time limit. |
| `task quickstart:check` | Walk the 004 quickstart checks. |
| `task speckit:install` | Install or upgrade `specify-cli` (spec-kit). |

CI runs `uv run pytest -q` on a self-hosted runner for every PR and push to `main`.

## Using the sf CLI

`sf` is the repository's only console script. Install it once from this checkout, so that it works in
every repository you place orders for:

```bash
uv tool install --editable .
```

It needs macOS to run `--verify` commands, and `git` 2.45.0 or later on your `PATH` (see
[git version](#git-version)). Run `sf` outside Claude Code's command sandbox: a sandbox cannot be
started inside another, so `sf order status` then reports `verification=confinement_unavailable
next=run_sf_outside_sandbox` and the order stays unjudged. Its data lives in `$SF_HOME` (an absolute path), or `~/.software-factory`
when that is unset.

Every command prints `key=value` lines. Add `--json` for one JSON object with the same keys.
Exit status: `0` success, `2` refused (the refusal code is printed), `64` usage error, `1` anything else.

Run `order new` from inside the repository the order will change. The order freezes that
repository's current HEAD as its base commit.

```bash
# 0. One time: prepare the runner home and check that the Claude CLI is signed in.
sf runner setup --model claude-sonnet-5-6

# 1. Place an order. --brief (or --from <file in the repo>), --verify (repeatable) and --report are required.
#    The session sees only the brief, so the brief must ask for the --report file. sf checks that the
#    file is there; it does not write it.
sf order new --intent "Add a health check endpoint" \
  --brief "Add GET /health that returns 200 with a JSON body. Also create docs/health-report.md saying what you changed. Do not commit." \
  --verify "uv run pytest -q" --report docs/health-report.md \
  --model claude-sonnet-5-6
# order_id=ord_... status=draft base_sha=... uncommitted_changes=false

# 2. Seal it. The order is frozen and its request hash is recorded.
sf order seal ord_...
# order_id=ord_... status=sealed request_hash=...

# 3. Dispatch. You approve exactly this sealed order: in a terminal by typing its id, in Claude Code
#    by answering the permission prompt.
sf order dispatch ord_...

# 4. Check progress. Each status call advances the order. Once a run finishes, the
#    status call verifies it and tears its session down. While the order is running, `run=` says
#    what the session is doing; `run=waiting` means it is stuck at a prompt.
sf order status ord_...
```

The session is given no shell tool, so it cannot run any command: put tests in `--verify`, and the
factory commits what the session leaves. It may edit files only in its own checkout, and it is denied
reads of the [credential locations](#what-verification-commands-can-use), the data directory, the
runner home and the artefact directory. The data directory holds the checkout, so it is denied around
the way to it: in each folder on that way, a neighbour whose name starts with the same character as
the next folder on the way (or with a character other than a lower-case letter, a digit, `.`, `_` or
`-`) is not denied; other orders' directories are denied. These are Claude CLI permission rules, not an
OS sandbox, and they have **not yet been proven against a live session** (the paid canary run in
[the 009 quickstart](specs/009-pr-delivery/quickstart.md) is still owed). The result is on the branch
`factory/<order id>`; merging it is up to you.

The factory's commit of what the session leaves ignores your global and system git settings. A file
that only your global excludes file ignores (`.DS_Store`, editor files) can now enter that commit.
The repository's own `.gitignore` and `.git/info/exclude` still apply.

### What verification commands can use

Each `--verify` command runs under `sandbox-exec`, in a new checkout that holds what the verified
commit reaches and nothing else (no stash, no untracked or ignored files, no installed
dependencies). Its whole environment is `PATH` (your absolute entries), `USER`, `HOME` and `TMPDIR`.

It **cannot** use:

- **Your home directory.** `HOME` is a new, empty directory: no caches, no tool or git settings.
  No file under your real home can be read unless it is in `toolchain_dirs`. A command can still
  read file metadata (names, sizes, dates) of paths you know, and list the folders above its
  checkout. Checkouts are under `/tmp`, so it sees the names of other files in `/tmp`.
- **Credentials.** No other environment variable is passed. The Keychain service and your SSH agent
  are out of reach, and these stay unreadable whatever `toolchain_dirs` says: `~/.ssh`, `~/.aws`,
  `~/.azure`, `~/.config/gcloud`, `~/.config/gh`, `~/.config/git/credentials`, `~/.git-credentials`,
  `~/.netrc`, `~/.kube`, `~/.docker/config.json`, `~/.npmrc`, `~/.pypirc`, `~/.claude`,
  `~/.claude.json`, the keychains and the local user database. `sf`'s data directory, runner home and
  artefact directory are unreadable too, except the empty marker file that each run puts under
  `verify/` in the data directory.
- **This machine over the network.** Connections to loopback or to the machine's own addresses are
  refused, as are other programs' Unix sockets (the system's name resolver excepted). The profile
  allows no listening on a TCP port either, so expect a test that starts a local server to fail.

It **can** still connect out to other hosts over IPv4, the internet and your local network included
(IPv6 is refused, because it could be used to reach this machine), so it can
download dependencies, and it can also send what it can read. It reads `/usr`, `/bin`, `/sbin`,
`/System`, `/Library`, `/opt/homebrew` (not `/opt/homebrew/var`), `/private/etc`, `/private/var/db`
and `/private/var/select`, and writes only in its checkout, `HOME` and `TMPDIR`. Processes it leaves
behind are killed; if one survives, `sf order status` reports `verification=processes_left
next=retry`.

A program installed under your home (by `uv`, `pyenv`, `nvm` and the like) is found on `PATH` but
cannot be read until you list its directory in `toolchain_dirs`, in `config.json` in the data
directory:

```json
{ "toolchain_dirs": ["/Users/you/.local/bin", "/Users/you/.local/share/uv"] }
```

The paths above are an example; use the ones on your machine, and for a linked program also the
directory the link leads to. Entries are absolute (`~` is not expanded). An entry that is your home
directory, or that holds or lies in a credential location or one of `sf`'s directories, is refused
with `INVALID_FIELD` when the order is sealed and again before its commands run. The list is frozen
into the sealed order, so a later edit does not change that order. `order new` and `order seal` print
it (`toolchain_dirs=none` when empty).

Whether this repository's own `uv run pytest -q`, or HTTPS clients that rely on macOS system trust
services, work inside the confinement has not been checked. Try your commands on an order before you
rely on them.

### Repositories with git filters

A repository that uses a git filter, git-lfs and git-crypt included, is refused by `order new` and
`order seal` with `GIT_FILTER_UNSUPPORTED`. That means either its own git settings (local, worktree
and the files they include) define a `filter.<name>.clean`, `smudge` or `process`, or a
`.gitattributes` in the base commit sets `filter=`. A filter in your global settings alone does not
count. If the run's checkout has a filter defined by the time its work is collected, the factory does
not commit it.

### git version

In a partial clone, git can run a program named by the remote's settings to fetch a missing object.
The factory sets `GIT_NO_LAZY_FETCH=1` to stop that, but **only for the verifier's git and the commit
of what the session leaves**. Dispatch (`git worktree add` and the runner's other git calls) is not
covered. git 2.45.0 added the variable to its main line, and the 2.43.4 and 2.44.1 security releases
also honour it; 2.44.0 does not. Older maintenance releases have not been checked. `sf` does not
check the version, and a git without the variable ignores it silently.

### What an order may not change: `scope`

Verification compares the tree at the order's base commit with the tree at the head of its branch.
The order ends `partial` when that difference does either of these:

- **Changes a protected path** (`protected_path_changed`), matched ignoring case:
  - anything named `.claude`, `.githooks`, `.husky` or `.circleci`, and anything under one;
  - anything under `.github/workflows/`, and `.github` or `.github/workflows` itself turned into a
    link or file;
  - `.gitlab-ci.yml`, `.pre-commit-config.yaml` and `lefthook.yml` at the repository root (also
    `lefthook.yaml`, `.lefthook.yml`, `.lefthook.yaml`);
  - test and task runner config by file name, at any depth: `conftest.py`, `pytest.ini`, `tox.ini`,
    `noxfile.py`, `Makefile`, `justfile`, `Taskfile.yml`, `jest.config.*`, `vite.config.*` and the
    like (the closed list is in [spec 008](specs/008-scope-check/spec.md), FR-004);
  - a path that a `--verify` command names as an argument and that exists at the base commit.
    Dependency manifests such as `pyproject.toml` and `package.json` are not protected.
  - an added or changed path that, or whose directory, differs from another one in the branch only
    in letter case or Unicode form, since a case-insensitive checkout keeps one of the two.
- **Removes a test file** (`test_removed`): deletes, renames, moves or replaces with a non-file a
  file that is under a `test`, `tests` or `__tests__` directory or has a test name such as
  `test_*.py` or `*.spec.ts` (FR-006). Adding or editing a test is fine.

When an order is meant to do one of these, allow it at placement with `--allow-path`, once per entry:

```bash
sf order new ... --allow-path .github/workflows/ --allow-path tests/test_old.py
# ... allow_paths=.github/workflows/ tests/test_old.py
```

An entry is an exact repository-relative path, or a directory ending in `/` that covers everything
under it. There are no other wildcards, and case matters. Pass the raw name; `sf` prints it escaped
(a space shows as `\x20`). `order new` and `order seal` both print the list (`[]` when empty). It is
what switches the check off, so read it before you approve the dispatch.

`sf order status` shows up to 10 offending paths (`scope_fail_1=test_removed tests/test_a.py`) and
`scope_more=+N more` for the rest. A sealed order's list cannot be changed and a verification is not
run again: **to fix a scope failure, place the order again with the path allowed.** The check looks
at paths and file types only, so it does not notice a test that was emptied or skipped.

`scope` does not protect:

- a file reached through a symlink that was already at the base commit, a directory argument such as
  `tests/`, or a path inside a quoted script such as `bash -c "..."`;
- against a session that rewrites git's internal object files in the source repository: git does not
  re-hash the trees it reads, so the difference can come out empty. The session now has no shell and
  may edit only its checkout (permission rules not yet proven against a live session), but closing
  this for certain needs an OS sandbox around the session
  (issue 72).

Other commands:

| Command | What it does |
|---|---|
| `sf order list [--repo R] [--status S]` | One line per order, newest activity first. |
| `sf order cancel ID` | Cancel an order and tear down its run. Uncommitted work is discarded. |
| `sf order teardown ID` | Retry teardown after a failure. |
| `sf report week` | The weekly report across orders. |

## Repository layout

| Path | What is there |
|---|---|
| `src/software_factory/` | The core, store, lifecycle, verification, the `sf` CLI (`cli.py`), and the `runners/` and `verifiers/` adapters |
| `tests/` | `unit`, `contract`, `integration` and `journeys` tests, plus fakes |
| `acceptance/`, `scripts/` | Opt-in paid acceptance tests against real tools, and helper scripts |
| `specs/` | One directory per feature (spec, plan, tasks), `001-order-core` to `009-pr-delivery` |
| `docs/` | [Architecture](docs/architecture.md), [lifecycle](docs/lifecycle.md), and [explorations](docs/explorations/README.md) |
| `.specify/` | Spec-kit config and the [constitution](.specify/memory/constitution.md) |

## How work gets done here

Features follow spec-driven development: constitution, specify, plan, tasks, implement, converge.
PRs are stacked with `gh stack` and each PR section in `tasks.md` is independently mergeable. The
rules for coding agents, including the stack and worktree layout, are in [AGENTS.md](AGENTS.md).

## Roadmap

Accepted 2026-12-15 after a council review:

1. **007** `sf` CLI, runner hardening (stripped runner HOME), transcript capture before release. *Built and merged.*
2. **008** `scope` check kind. *Built and merged.*
3. **009** PR delivery through a GitHost port. *Confined verification built; delivery not yet.*
4. **010** Advisory Stop hook.

Later ideas (fix budget, reviewer, sandbox runner, standing orders) get a spec only once their
report-metric trigger fires.

## Further reading

- [Architecture](docs/architecture.md): layers, flows, data, trust boundaries.
- [Initial exploration](docs/explorations/2026-12-01-initial-exploration/README.md): decisions and open questions.
- [Constitution](.specify/memory/constitution.md): the principles the design is held to.
