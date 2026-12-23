# Implementation Plan: PR delivery, landing and usage

**Branch**: `009-pr-delivery` | **Date**: 2026-12-23 | **Spec**: [spec.md](spec.md)

## Summary

`sf order status` confines verification, then has the core push the verified commit from a
factory-owned bare repository and open the PR through one new port, `GitHostPort`. Later status
calls and `report week` read that PR to record landing, rescue and CI results. Usage comes from the
transcripts 007 already saves. Spikes behind these choices are in [research.md](research.md).

## Technical Context

**Language/Version**: Python (the repository's `pyproject.toml`)

**Primary Dependencies**: standard library; `git`; `gh`; macOS `sandbox-exec` and `libsandbox`
(through `ctypes`). No new Python package.

**Storage**: the existing SQLite order store, schema v4 to v5, v6, v7 (one per layer)
([data-model.md](data-model.md))

**Testing**: pytest; fake git host and fake runner; local bare repositories as remotes. CI's Linux
job injects a test-only passthrough confinement that `cli._core` cannot construct; a new
GitHub-hosted `macos-latest` job runs the canary tests against the real `sandbox-exec`

**Target Platform**: macOS, one operator

**Project Type**: CLI

**Constraints**: the factory never merges; `sf` must run outside any other sandbox; per-command
verify limit 600 s and total 3600 s are unchanged

**Scale/Scope**: a few orders a day, one repository most of the time

## Constitution Check

| Principle | How this plan meets it |
|---|---|
| I sealed order | Destination and toolchain directories enter the sealed request and its hash |
| II approval, never merges | No new dispatch path; the port has no merge, approve, force or delete |
| III core decides done | Delivery runs after the verdict and cannot change it |
| IV ports | One new port at one external boundary. Confinement is inside the verifier adapter, not a port |
| V untrusted output | Run text is literal and bounded in PR bodies, store and output; secrets are scanned before push |
| VI order id | Branch, PR body trailer, events and rows carry it |
| VII test-first | Every behaviour below is a RED test first; fakes count pushes and PRs |
| VIII prove first, stay small | Spikes done except the leftover kill, proven first in 1a; usage is computed at report time, not stored |

No violations. Re-checked after design: unchanged.

## Design

### Confined verification (layer 1a)

- First task: name the home repository (D24) and run its tests under the profile (loopback, `ps`,
  run time, empty caches). Results go to research.md and gate the 1a merge.
- New `confinement.py`: builds the profile and argv, self-tests, and sweeps leftover processes.
  Rules: [contracts/confinement.md](contracts/confinement.md). The marker is stored with the
  verification claim before the command starts, so a takeover sweeps a crashed run's processes. The
  sweep runs in `finally`, treats a vanished pid as inconclusive and needs two clean scans. The kill
  is proven by a test before anything builds on it.
- `verifiers/local_git.py`, `verifier.py`, `verification_checks.py`, `tests/fakes/verifier.py`:
  for each command a new repository (base and verified objects only), `HOME` and `TMPDIR` in a short
  private directory outside the data directory; `run_commands` receives the sealed
  `toolchain_dirs` and an injected confinement.
- `verification.py`: `confinement_unavailable` and `processes_left` pass through the broad `except`,
  store nothing and leave the order `running`.
- `runners/claude_local_control.py`: the leftover commit runs with global and system git config off.
- `runners/claude_local_args.py`: deny `Bash` and add the credential read denials (FR-013).
- New filter check at `order new` and `seal` (FR-010).
- `config.py` (parses lists), `core.py`: `toolchain_dirs` from operator configuration only, never a
  draft field; compared as real paths ignoring case; refused if it overlaps a credential location or
  the data directory, or is the home directory; re-checked at run time. Credential denials follow
  the toolchain allowances in the profile.
- Existing tests rewritten, keeping their `SC_COVERAGE_008` names: `test_local_git_verifier.py`,
  `test_verify_real_git.py`, `test_errors.py`.
- `.github/workflows/ci.yml`: the macOS job. This change is Angel's to push once delivery exists.
- README: running `sf` outside Claude Code's sandbox, and what sealed commands cannot use.
- Gate before merge: Angel runs the live FR-013 canary run.

**Cutover**: before merging 1a, finish or re-order open orders (the session settings change, so
in-flight ones end `partial`) and set `toolchain_dirs`.

### Delivery (layer 1b)

- New `githost.py` (port) and `githosts/github.py` (adapter):
  [contracts/githost-port.md](contracts/githost-port.md).
- New `delivery.py`, mixed into `OrderCore` like `Verification`: claim the delivery, copy the objects
  into `<data dir>/delivery/<order id>.git`, record an existing qualifying PR, else evaluate every
  withholding code and report the first by FR-007's order, else push, confirm, open, record.
- New `delivery_checks.py` (pure): history, secrets, workflow paths, commit messages, size.
  `secrets_scan.py` gains the `gho_`, `ghu_`, `ghs_` and `ghr_` prefixes.
- New `pr_body.py` (pure): trailer, hash, commit, check table, neutralised title.
- `cli.py`, `config.py`: `order new` records the destination from `origin` and
  `refs/remotes/origin/HEAD` (unset gives `destination=none` and names
  `git remote set-head origin -a`), and prints it with whether it is in
  `delivery_safe_repositories`; `order status` prints `delivery=`, `pr=`, `next=`.
- Dispatch records the ref and reflog tips (R9) through a new verifier-port read; if it fails,
  dispatch refuses before the approval is consumed.
- `append_event` stores `extra`. `githosts/__init__.py`; the adapter takes an injectable remote base
  URL and `gh` executable, and a contract test with recording stand-ins allowlists every command.
- A delivery claim is replaced only when its holder is dead; every `git` and `gh` call has a timeout.
- First task: check FR-024's conditions on the home repository.

### Landing and rescue (layer 2)

- `lifecycle.py`: add `partial` → `landed`; the core is the actor for `landed` and `closed`.
- `run_control.py`, `cli.py`, `cli_report.py`: `landed` and `closed` orders can still be torn down
  and still count in `not_torn_down`.
- `usage.py` starts here with the transcript timestamp reader that the wait split needs.
- `list_merged_prs` sets an explicit limit and reports `unknown` when it is reached.
- New `landing.py`: read the PR, record landing, closure and rescue; `--rescue-reason`.
- New `report_delivery.py`, called by `cli_report.week()`: factory share, rescues, wait split.

### CI results and usage (layer 3)

- At landing, read checks once and store them; retry on the next status or report.
- `usage.py`: add counts and tokens from saved transcripts (R8), reusing the report's bounded file reader.
- `report week`: per-order usage and top five failing checks.

### In every layer

- Schema bumps update `_MIGRATIONS`, the fresh-create list and the version tests.
- Lifecycle and event changes update `docs/lifecycle.md`, `docs/architecture.md`,
  `test_lifecycle_transitions.py`, `tests/support/audit.py` and `ALLOWED_ACTORS`.
- `SC_COVERAGE_009` and its contract test; live results go to `acceptance-runs.md`.

CLI fields: [contracts/cli-output.md](contracts/cli-output.md). Trying it: [quickstart.md](quickstart.md).

## Project Structure

```text
specs/009-pr-delivery/
├── spec.md  plan.md  research.md  data-model.md  quickstart.md
└── contracts/  confinement.md  githost-port.md  cli-output.md

src/software_factory/
├── confinement.py      # 1a new
├── githost.py          # 1b new
├── githosts/github.py  # 1b new
├── delivery.py         # 1b new
├── delivery_checks.py  # 1b new
├── pr_body.py          # 1b new
├── landing.py          # 2 new
├── report_delivery.py  # 2 new, extended in 3
├── usage.py            # 2 new, extended in 3
└── cli.py core.py config.py lifecycle.py sqlite_store.py verification.py
    verifiers/local_git.py verifier.py verification_checks.py secrets_scan.py cli_report.py
    cli_codes.py errors.py run_control.py runners/claude_local_{args,control}.py   # changed

tests/{unit,integration,journeys,contract}/  tests/fakes/githost.py
```

**Structure Decision**: the existing single package; new behaviour in new small modules beside the
ones it extends.

## PR Stack (gh stack, bottom to top)

The three layers of the spec, with layer 1 split so confinement can be reviewed on its own.

| PR | Delivers | Safe to merge alone because |
|---|---|---|
| 1a confinement | FR-010 to FR-013 | Only hardens today's verification; no push exists yet |
| 1b delivery | FR-001 to FR-009, FR-024 | Delivers only to repositories Angel lists; the list starts empty |
| 2 landing | FR-014 to FR-018 | Adds reads and records; delivery behaves the same |
| 3 CI and usage | FR-019 to FR-021 | Report and storage only |

FR-022 and FR-023 apply to every PR. 1a changes what sealed commands may do, so its merge is where a
repository whose tests need loopback or `ps` starts to come out `partial`.

## Risks

| Risk | Handling |
|---|---|
| `sandbox-exec` deprecated, `sandbox_check` undocumented | Fail closed: nothing runs or is delivered |
| Confined commands still see names and sizes of files anywhere (metadata reads are allowed) and can list the folders above their checkout | Contents are refused; stated in the README |
| The home repository's tests need something the profile refuses | First 1a task, brought back to Angel before 1a merges |
| Slow tests: each command starts with an empty cache | Measured by the same task |
| FR-024 does not hold for the home repository | Delivery waits; SC-006 is not met until Angel fixes it |

## Complexity Tracking

No constitution violation to justify.
