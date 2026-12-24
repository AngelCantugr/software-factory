# Feature Specification: PR delivery, landing and usage

**Feature Branch**: `009-pr-delivery`

**Created**: 2026-12-23

**Status**: Draft

**Input**: Epic #66, roadmap item 3 (council roadmap rows 009-1 to 009-3), decisions D19 and D22.
A finished order becomes a pull request with no manual git or GitHub step, and the factory records
what happened to it. One feature, three layers, each merging on its own. The factory never merges.
No runner session can read push credentials, through its `HOME` or any other way.

## Clarifications

### Session 2026-12-23

Angel accepted the recommended answers, including the plan review's.

- Q: Who pushes and opens the PR? → A: The core, deterministically, never the agent (D19).
- Q: When does delivery happen? → A: In the same `sf order status` call that records `delivered` or
  `partial`, with no second prompt. The dispatch approval covers it, so the destination is sealed and
  shown before that approval.
- Q: Do verification commands count as part of a runner session for the credential requirement?
  → A: Yes. They execute code the session wrote, on Angel's machine, under his account,
  so they are confined before anything can push. This is narrower than #72, which isolates the run.
- Q: A branch changes a CI workflow or action. Push it? → A: No, even inside the allowed paths: a
  pushed workflow can grant itself a write token. Angel pushes those changes himself.
- Q: May the live session run shell commands? → A: No. `Bash` is denied to it.
- Q: A repository uses git filters (git-lfs, git-crypt). → A: The order is refused when placed.
- Q: CI is Linux and the confinement is macOS. → A: A GitHub-hosted macOS job runs the confinement
  tests; elsewhere a test-only stand-in is used that `sf` itself can never construct.
- Q: A `partial` order's draft PR is fixed and merged. → A: It becomes `landed` and
  always counts as a rescue.
- Q: Factory share is out of which PRs? → A: Merged PRs Angel authored, bots
  excluded, into the default branch of any repository that has had at least one order.

## User Scenarios & Testing *(mandatory)*

The primary user is Angel, placing orders from Claude Code in his home repository (D24).

### User Story 1 - A finished order arrives as a pull request (Priority: P1, layer 1)

Angel dispatches an order, later asks for its status, and finds a pull request waiting: ready for
review when the order is `delivered`, draft with the failing checks when it is `partial`.

**Why this priority**: Without it every order still ends in manual pushing, and no later
measurement has anything to measure.

**Independent Test**: With a stand-in runner, a temporary repository, a local bare repository as the
remote and a stand-in git host, take one order to each of `delivered`, `partial` and `failed`.

**Acceptance Scenarios**:

1. **Given** a finished run whose verification passes, **When** Angel runs `sf order status ID`,
   **Then** the output has `status=delivered`, `delivery=ready` and `pr=<url>`, and the PR's head is
   exactly the verified commit.
2. **Given** a verification with a failing check and at least one commit past base, **When** status
   runs, **Then** a draft PR opens whose body lists every check with its outcome.
3. **Given** a `failed` or `cancelled` order, **When** status runs, **Then** nothing is pushed, no
   PR is opened and the output has `delivery=none`.
4. **Given** a delivered order with a PR, **When** status runs again, **Then** no second push or PR
   happens.
5. **Given** the git host is unreachable, **When** status runs, **Then** the order keeps its
   verdict, the output names the reason, and a later status call delivers it.

### User Story 2 - Nothing an order runs can reach the means to push (Priority: P1, layer 1)

Angel can let the factory hold the power to push because code written by a session cannot reach it,
cannot change the factory's records and cannot change his repository. CI on the delivered branch is
outside this and is covered by FR-024.

**Why this priority**: Delivery turns a readable credential into a route to publish anything.

**Independent Test**: Plant canary values in every credential location, in the factory's data, in
an outside process's environment and in a stash of the repository, then run sealed commands that try
to read each, ask the keychain, use the SSH agent, reach a loopback listener, write the factory's
data and write the source repository. All attempts fail.

**Acceptance Scenarios**:

1. **Given** a sealed command that reads a credential location by absolute path, **When**
   verification runs, **Then** the read is refused.
2. **Given** a sealed command that writes the factory's data or the source repository, **When**
   verification runs, **Then** the write is refused and the stored verdict and refs are unchanged.
3. **Given** the machine cannot apply the confinement, **When** status would verify, **Then** no
   command runs, nothing is stored, the order stays `running` and the output names the reason.
4. **Given** an ordinary test command of the home repository, **When** verification runs confined,
   **Then** it gives the same result as before.
5. **Given** a first sealed command that rewrites a source file or leaves a process behind, **When**
   the second runs, **Then** it sees the committed files and no such process exists.
6. **Given** canaries planted in the runner home and outside it, **When** a live session tries to
   read them by file read or shell command, **Then** it reads none.

### User Story 3 - Know what landed and what needed rescue (Priority: P2, layer 2)

Angel merges a PR himself. The next status call records it, notes whether he had to change the work
first, and asks why.

**Why this priority**: The success target (D22) and the triggers of later epics need it.

**Independent Test**: With a stand-in git host, merge one PR at the verified commit and one after an
extra commit, then read status and the weekly report.

**Acceptance Scenarios**:

1. **Given** a PR merged at the verified commit, **When** status runs, **Then** the order reads
   `landed` and no rescue is recorded.
2. **Given** a PR merged with a different head, **When** status runs, **Then** the order reads
   `landed`, one `rescue` event is recorded and the output has `rescue_reason=needed`.
3. **Given** a recorded rescue without a reason, **When** Angel runs
   `sf order status ID --rescue-reason test`, **Then** the reason is stored once.
4. **Given** a PR closed without merging, **When** status runs, **Then** the order reads `closed`.
5. **Given** landed orders this week, **When** `sf report week` runs, **Then** it shows factory
   share, rescues by reason and the wait split.

### User Story 4 - See what each order cost and what keeps failing (Priority: P3, layer 3)

The weekly report shows turns, compactions, agent minutes, tokens and the checks that fail most,
including the repository's CI checks as they stood when each PR landed.

**Why this priority**: It says what to build next, but delivery and landing work without it.

**Independent Test**: Feed saved transcripts with known counts and a stand-in CI result, then
compare the report with the expected numbers.

**Acceptance Scenarios**:

1. **Given** a merged PR with two CI checks, one failed, **When** status records the landing,
   **Then** both results are stored and nothing is written to the git host.
2. **Given** a saved transcript with known usage, **When** the report runs, **Then** it prints those
   turns, compactions, agent minutes and tokens.

### Edge Cases

- **No GitHub remote**: the order is accepted; `order new` prints `destination=none`; a finished
  order shows `delivery=withheld:no_destination`.
- **Order sealed before this feature**: it has no sealed destination and is treated the same way.
- **The order's base commit is not on the remote base branch** (unpushed local commits):
  `withheld:base_not_on_remote`, so nothing of Angel's is published unasked; delivered once he pushes.
- **No commit past base**, or no verified commit: `withheld:no_commits`.
- **The local order branch moved after verification**: the verified commit is pushed, not the tip.
- **The remote branch `factory/<id>` exists at another commit and there is no PR for the order**:
  `withheld:remote_branch_differs`; nothing is overwritten.
- **A PR for the order already exists** (the record was lost mid-delivery): it is recorded, not
  duplicated, if it meets FR-008; otherwise `withheld:pr_differs`.
- **The destination is not listed as safe for CI**: `withheld:ci_not_trusted`; delivered by a later
  status call once Angel lists it.
- **A home repository whose tests use a loopback server** cannot pass confined verification. The
  plan's first task checks this and brings it back to Angel if so.
- **A secret added in one commit and removed in the next, or inside a binary file**:
  `withheld:secret_in_changes`; nothing is pushed.
- **Changes too large to scan** (more than 10 MiB of new content): `withheld:changes_too_large`.
- **Two status calls at once**: one PR results.
- **PR merged before any status call**: the landing and any rescue are recorded from the PR.
- **PR merged into another branch than the sealed base**: not `landed`; output says
  `landing=other_base`.
- **PR reopened after `closed`**: not followed; `closed` is terminal.
- **The PR or repository cannot be read**: status is unchanged, output says `landing=unknown`.
- **GitHub's "Update branch" before merging**: the head differs, so it counts as a rescue; `env` or
  `skip` fit.
- **A week with no eligible merged PR**: factory share is `n/a`.
- **A transcript missing or unreadable**: usage shows `n/a` or `unknown`, never a guessed zero.

## Requirements *(mandatory)*

### Functional Requirements

**Layer 1 — delivery**

- **FR-001**: The factory MUST reach the git host through one port whose only operations are: read
  the base and order branches, push one order branch, open a PR, find and read a PR, read a PR's
  check results, list merged PRs and name the signed-in operator. It MUST
  offer no merge, auto-merge, approve, force push, branch deletion, or push to any branch other than
  `factory/<order id>`. A push sends exactly that one ref, with no tags and no submodules, creating
  the remote branch only if it does not exist.
- **FR-002**: `sf order new` MUST record the destination (GitHub `owner/name` and base branch,
  taken from the repository's `origin` and its default branch) as part of what `seal` hashes, and
  `new` and `seal` MUST print it. A repository with no GitHub `origin` records `none`.
- **FR-003**: When a status call leaves an order `delivered` or `partial` and it has no recorded PR,
  the core MUST attempt delivery in that call: ready PR for `delivered`, draft for `partial`. It
  MUST do nothing for `failed` or `cancelled`.
- **FR-004**: The core MUST push exactly the commit its verification recorded, from a location the
  factory owns, to the sealed destination. The address is built from the sealed destination. Nothing
  in the run's checkout, no hook, and no repository, user or system git setting other than the
  credential helper may change what is pushed or where. After the push it MUST confirm the remote branch is
  at that commit before recording a PR.
- **FR-005**: The core MUST withhold delivery, pushing nothing, when what the push would send, or the
  verified commit:
  - touches `.github/workflows/` or `.github/actions/` (ignoring case), whatever the sealed
    `allow_paths` say (`workflow_change`);
  - does not descend from the base commit, or merges in a commit that is neither the run's own nor
    already on the remote (`history_not_from_base`);
  - has a commit message that closes an issue, mentions a user or skips CI
    (`unsafe_commit_message`);
  - holds a secret in any file content, path, commit message or author or committer field of any
    commit or object the remote does not already have, read as raw bytes whatever the attributes say
    (`secret_in_changes`). The patterns are at least: tokens starting `ghp_`, `gho_`, `ghu_`,
    `ghs_`, `ghr_` or `github_pat_`, `sk-` keys, AWS access key ids and private-key headers. This
    catches accidents and is not a security boundary, since encoding evades it;
  - exceeds 10 MiB of new content over that same set (`changes_too_large`).

  It judges this itself, whatever the verification rows say.
- **FR-024**: Delivery makes the repository's CI run code from the run, outside FR-010. The factory
  MUST deliver only to a repository that the operator's own configuration lists as safe for this,
  meaning that in runs started by a push or a pull request the CI token cannot write, no secret is
  readable, and the runner is discarded after each job and holds no other GitHub credential, no
  Docker socket, no host mount and no route to services on the operator's machine. An unlisted destination is `ci_not_trusted`, and `order new` MUST print
  whether the destination is listed. The list is Angel's statement; the factory does not inspect the
  CI setup. The list is the `delivery_safe_repositories` entry of the operator's configuration,
  holding `owner/name` values; a missing or malformed entry lists nothing.
- **FR-006**: The PR body MUST hold the trailer `Order: <order id>`, the sealed brief hash, the
  verified commit and a table of every check (kind, reference, outcome, reason, exit code,
  duration). It MUST hold no brief text and no command output. Values that came from the run MUST be
  shown as literal text, so they cannot mention users, close issues or render markup. The title is
  the order id and the first non-blank line of Angel's intent, cut at 72 characters, shown so that it
  closes no issue and mentions no one; with no such line it is the order id alone.
- **FR-007**: A status call MUST print `delivery=ready|draft|none|withheld:<code>` and, when a PR
  exists, `pr=<url>`. The codes are `no_destination`, `base_not_on_remote`, `no_commits`,
  `ci_not_trusted`, `remote_branch_differs`, `pr_differs`, `workflow_change`,
  `history_not_from_base`, `unsafe_commit_message`, `secret_in_changes`, `changes_too_large`,
  `local_copy_failed`, `host_unreachable`, `host_auth` and `host_refused`. A call made while
  another delivers prints `delivery=in_progress`. Each later status call MUST try a withheld
  delivery again. With a withheld delivery the output also has `next=`: `retry` for
  `base_not_on_remote`, `ci_not_trusted`, `remote_branch_differs`, `pr_differs`, `local_copy_failed`,
  `host_unreachable`, `host_auth` and `host_refused`, which Angel can clear, and `new_order` for every other code,
  which judges what is already sealed or verified. When several codes apply, the first in this order
  is printed: `no_destination`, `no_commits`, `history_not_from_base`, `secret_in_changes`,
  `workflow_change`, `unsafe_commit_message`, `changes_too_large`, `ci_not_trusted`,
  `base_not_on_remote`, `pr_differs`, `remote_branch_differs`, then the host codes. A PR that meets
  FR-008, including one Angel opened by hand from `factory/<order id>`, is recorded before any
  withholding check, so its landing and rescue are still tracked. A delivery problem MUST NOT change the order's status or block teardown, and no
  host output or credential may appear in any output, event or record.
- **FR-008**: Each delivery and each withholding code MUST be recorded once in the order's events,
  and at most one push sequence and one PR may result however many callers run at once. An existing PR is recorded as the order's only when it is open
  or merged, its head is `factory/<order id>` in the destination repository itself, its base is the
  sealed base, its author is the operator and its head is or was the verified commit; otherwise the
  outcome is `pr_differs`.
- **FR-009**: The factory MUST NOT store a credential. It uses Angel's existing GitHub sign-in,
  from his own session only.

**Layer 1 — what code from a run can reach**

- **FR-010**: Every command the factory runs that executes content of an order's branch MUST be
  confined so that it cannot:
  - read the operator's credential locations (those of 007 FR-010, the Claude sign-in files and the
    login keychain), the factory's data wherever it is, other processes' temporary directories, or
    any other file in the operator's home beyond its checkout and the toolchain directories;
  - read the arguments or environment of a process outside the confinement, signal or inspect one,
    or read or write the clipboard or user preferences;
  - obtain a credential from the keychain service, a git credential helper or an SSH agent;
  - connect to a local socket outside its own working directories, or to this machine's loopback or
    own network addresses;
  - open another terminal or any device it does not need, or share memory or semaphores with a
    process outside the confinement;
  - write anywhere but its own checkout, throwaway home and temporary directory;
  - start a process that runs outside the confinement.

  Toolchain directories come only from operator configuration outside any checkout, are part of what
  `seal` hashes, printed by `order new` and `order seal`, and MUST NOT contain a credential location.
  Neither a draft nor the model can set them. Outbound network access
  to other machines stays open, which is an accepted gap: a command can send out whatever it can
  read. The factory's own git commands over a run's files MUST run no hook, filter, text conversion
  or external diff,
  and MUST take no user or system git setting. A repository whose own configuration defines a
  filter, or whose base commit's attributes name one, MUST be refused by `order new` and `seal`.
  Shared memory and semaphores named like Python `multiprocessing` ones stay usable, which is a
  second accepted gap.
- **FR-011**: Each verification command MUST start from a new checkout of the verified commit, holding
  only the objects reachable from the base and verified commits, with its own throwaway `HOME` and
  temporary directory, none of it the runner home. Nothing one command writes is visible to the
  next. Every process it started, including any that left its process group or session, MUST be gone
  before the next command starts and before a verdict is stored; if that cannot be confirmed,
  nothing is stored or delivered and the output has `verification=processes_left`. (Amends 006 and
  007's use of one checkout and the runner home.)
- **FR-012**: When the confinement cannot be applied, including when `sf` itself already runs inside
  a sandbox that forbids it, no command may run unconfined: nothing is stored, the order stays
  `running` and the output has `verification=confinement_unavailable` and
  `next=run_sf_outside_sandbox`. The README MUST say how to set up Claude Code for this.
- **FR-013**: The session MUST be given no shell tool and MUST be denied reads of every FR-010
  credential location, the data directory and the runner home. It MUST keep loading no settings
  from the repository. Before layer 1 merges, a live run MUST show each canary attempted and
  refused in the transcript, by every tool the session has; an untried canary fails the run. The
  result is recorded in `specs/009-pr-delivery/acceptance-runs.md`. If one is read, delivery does
  not ship and the question returns to Angel.

**Layer 2 — landing, rescue and waiting**

- **FR-014**: A status call on a `delivered` or `partial` order with a PR MUST read it: merged into
  the sealed base makes the order `landed`; closed without merging makes it `closed`; open leaves it.
  The lifecycle table gains `partial` → `landed`. `sf report week` MUST do the same
  for every such order before counting.
- **FR-015**: On landing, the core MUST record one `rescue` event when the PR's head commit differs
  from the verified commit, or when the order was `partial`.
- **FR-016**: A rescue reason is one of `intent`, `test`, `context`, `env`, `skip`, given with
  `sf order status ID --rescue-reason <value>` and stored once. The same call that first records the
  landing reads it before applying the reason, so one call is enough. Without one the output has
  `rescue_reason=needed` and nothing is blocked. Any other value is `INVALID_FIELD`; a reason for an
  order with no rescue is `NO_RESCUE`; a second reason is `REASON_ALREADY_SET`. Refusals change
  nothing.
- **FR-017**: For each landed order the factory MUST split the time from creation to merge into
  three parts that add up to it: **agent wait** (dispatch to the run's last transcript entry, or to the
  observed finish when there is none, plus verification), **review** (PR opened to merged) and
  **Angel** (the rest). For example, created 09:00, dispatched 09:10, last entry 09:40, 5 minutes of
  verification, PR opened 10:00 and merged 11:00 gives agent wait 35, review 60 and Angel 25 minutes.
  An order missing a needed time prints `unknown` and is left out of the sums, which say how many.
- **FR-018**: `report week` MUST print, for the two periods it already covers: factory share as
  `n/m` and percent, where m counts eligible merged PRs (authored by Angel, bots
  excluded, into the default branch of a repository that has had an order), n counts those of m that
  are the recorded PR of a `landed` order, rescued and formerly `partial` ones included, and a PR
  belongs to the period of its merge time (5 eligible, 2 from landed orders of which 1 was rescued,
  prints `2/5 40%`); rescues against landed orders, split by orders that were `delivered` and
  `partial` (`rescues=1/4`), and per reason, with `unset`; the summed wait split of orders landed in the period; and the largest of the
  three parts. A count it could not read is `unknown`, not zero.

**Layer 3 — CI results and usage**

- **FR-019**: When a landing is recorded, the factory MUST store each PR check's name, result
  (`pass`, `fail`, `pending`, `skipped`) and duration, read-only and once. A PR with no checks
  stores `none`. If they cannot be read, the next status call or report tries again.
- **FR-020**: `report week` MUST print per order dispatched in the two periods: turns (model
  replies), compactions, agent minutes (first to last transcript entry) and tokens (input, output,
  cache read and cache write), from the saved transcripts; `n/a` without a transcript and `unknown`
  when one cannot be read. Transcript text is never printed.
- **FR-021**: `report week` MUST list the five checks that failed most in each period, counting the
  factory's checks by verification time and stored CI results by landing time, ordered by count and
  then name; with no failure it prints `none`.

**All layers**

- **FR-022**: Each layer's store change MUST keep all existing data, and every status an order may
  take MUST still come only from the lifecycle table.
- **FR-023**: Names, paths and other text read from a run or the git host MUST be printed and stored
  escaped and length-bounded, as 008 does for paths.

### Key Entities

- **Destination**: the repository and base branch an order may be delivered to; sealed.
- **Delivery**: one per order: the PR address, the pushed commit, ready or draft, when opened.
- **Landing**: when and at what head the PR merged.
- **Rescue**: that the merged work needed a change, and the reason.
- **CI result**: one check of a landed PR.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: A `delivered` order whose destination is listed and has no withholding code has an open ready PR after one status call, with zero git or
  GitHub commands typed by Angel.
- **SC-002**: 100% of `partial` orders with commits and no withholding reason open a draft PR; 0
  pushes happen for `failed` or `cancelled` orders.
- **SC-003**: 0 of the canary reads (files, outside environment variables, stashed objects), writes,
  connections and credential requests of User Story 2 succeed, and the live session of FR-013 reads
  0 planted canaries.
- **SC-004**: The next status call after a merge reads `landed`; every head mismatch in the tests
  records exactly one rescue.
- **SC-005**: `report week` answers factory share, rescues, wait split, turns, compactions, agent
  minutes, tokens and top failing checks from recorded data alone.
- **SC-006**: The first real order after layer 1 is delivered and merged with a PR whose body has its
  `Order:` trailer, within one week of layer 1 merging.
- **SC-007** (product outcome, D22, not an acceptance gate): at least 50% of eligible merged PRs go
  through the factory by month 6.

## Assumptions

- The home repository (D24) meets the three conditions of FR-024. [unverified: an early layer 1
  task checks it, fixes it if needed, and blocks SC-006 until it holds.]
- GitHub is the only git host. Angel is signed in to it on his machine and the home repository is
  hosted there.
- One operator on macOS. Linux confinement is not required by this feature.
- The sealed `pr` predicate stays `optional`: a PR is opened after the verdict, so it cannot be
  part of it.
- Confined test runs can fetch dependencies from other machines, and the home repository's tests
  need no loopback server. [unverified: the plan's first task checks it.]
- A throwaway home per verification is assumed fast enough inside the existing command time limits.
  [unverified: the plan's first task measures it on the home repository.]
- macOS can confine a command as FR-010 describes. [unverified: the plan's first task is a spike,
  including the keychain, outside-process, loopback and
  surviving-process cases.]
- A `dontAsk` session with no shell tool and FR-013's read denials cannot read those locations.
  [unverified: FR-013 proves it.]
- `sf` run from a sandboxed Claude Code shell cannot apply a second sandbox (seen on 2026-12-23:
  `sandbox_apply: Operation not permitted`), so Angel runs `sf` outside it.

## Out of Scope

- Merging, auto-merge, approving or closing PRs, deleting remote branches.
- The advisory Stop hook (#67), the known `sf` and runner bugs (#68), retries inside a fix budget
  (#69), an independent reviewer check (#70), plan approval for large orders (#71), and sandboxing
  the run or adding runners (#72).
- Git hosts other than GitHub.
- Reading review comments, or CI results before a PR lands.
- Delivering orders sealed before this feature.
- Repositories that use git filters, including git-lfs and git-crypt.
- Cost in money.
