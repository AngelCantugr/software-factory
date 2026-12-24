# Research: PR delivery, landing and usage

Spikes ran on 2026-12-23 on macOS 27.2.1, git 2.98.0, gh 2.108.0, with throwaway files, throwaway
repositories and canary values only. No real credential, remote or paid run was touched.

## R1. Confinement mechanism

**Decision**: `/usr/bin/sandbox-exec` with a `deny default` seatbelt profile
([contracts/confinement.md](contracts/confinement.md)), one profile per verification command.

**Rationale**: observed under the spike profile:

| Attempt | Result |
|---|---|
| Read or write a file outside the allowed directories | refused |
| Signal a process outside; connect to an outside unix socket | refused |
| Look up the keychain, pasteboard, preferences, Launch Services and Apple Events services | refused |
| TCP or UDP to `127.0.0.1`, `::1` or the machine's own LAN address | refused |
| DNS and TLS to another machine | works |
| Read another process's environment (`KERN_PROCARGS2`) | refused, see R2 |
| `git init/commit`, `uv --version`, `multiprocessing`, `openpty`, `/dev/null` | works |

**Alternatives**: a second macOS user or a VM (stronger, needs administrator setup; that is #72);
running unconfined with a clean environment (fails FR-010).

**Risk**: Apple marks `sandbox-exec` deprecated. It still ships and Claude Code's own sandbox uses it.
If it stops applying, FR-012 makes the factory run nothing.

Added after the plan review: listing only the needed devices and allowing ttys only for ptys the
sandbox opened refused reading and writing another terminal's tty, while `openpty`, `pty.fork`,
`git init` and commit, and `/dev/urandom` still worked. Shared memory and semaphores limited to the
`/psm_` and `/mp-` prefixes kept Python's `multiprocessing` working and refused other names.

## R2. Other processes' environments

**Decision**: the profile denies every `sysctl`, then allows a named read list, and denies
`process-info*` outside its own sandbox.

**Rationale**: with `(allow sysctl-read)`, or any rule naming `kern.procargs2`, another same-user
process's environment was readable. It was hidden only with `(deny sysctl*)` or
`(deny process-info-pidinfo)` in force. The allow list in the contract keeps Python, uv and git
working.

**Alternatives**: scrubbing the operator's environment (cannot cover other terminals).

## R3. Leftover processes

**Decision**: each command's profile allows reading one unique marker file outside its writable
directories. After the command the factory lists all processes, asks `libsandbox`'s `sandbox_check`
which of them may read that marker but not its `.not` twin, kills those (checking start time first)
and repeats until none is found, else `processes_left`.

**Rationale**: a double-forked, `setsid`, environment-cleared, fd-closed daemon was found (exactly
one match); a process under another profile was not matched; nothing matched after it exited.

**Not spiked**: the kill itself (auto mode refused a script that killed scanned processes). It is
ordinary `os.kill`, built test-first.

**Alternatives**: process group (misses `setsid`); environment tag (the child can clear it); parent
chain (reparented to launchd).

**Risk**: `sandbox_check` is an undocumented interface. If it cannot be called or self-test fails,
the result is `confinement_unavailable`, never "no survivors".

## R4. Running real tests confined

This repository's suite, copied into the spike directory and run confined: 2209 passed, 81 failed
with an earlier profile. 67 of the 81 were `getpwuid` lookups, which the
`com.apple.system.opendirectoryd.libinfo` allowance addresses (rerun result: see below). The rest
involve `ps`, which is setuid and cannot run inside the sandbox.

- Sealed commands cannot use `ps` or any other setuid program, or a loopback server.
- The home repository of D24 is not this one and is not yet named, so FR-024 and the loopback and
  speed assumptions are still unverified. They are the first layer 1b task.

Rerun with the lookup allowed: 2255 passed, 35 failed, 1 skipped (502 s). The failures shown are
`ps` refusals and runner cancel and transcript tests that appear to depend on `ps` or `lsof` (not
checked one by one).

## R5. A checkout holding only base and verified objects

**Decision**: `git pack-objects --revs --stdout` in the source, piped to `git index-pack --strict
--stdin` in a fresh repository, then a detached checkout. Factory git runs with global and system
configuration off.

**Rationale**: a stash object was absent from the copy. With a corrupted source object,
`index-pack` without `--strict` exited 0; with `--strict` it failed. Global configuration must be off
because a run's `.gitattributes` can otherwise select an operator filter (git-lfs, for one) that
then runs unconfined.

**Alternatives**: `clone --shared` (today; every source object is reachable); `clone --no-local`
(copies all branches).

## R6. Create-only push

**Decision**: push from a factory-owned bare repository with `--no-follow-tags
--no-recurse-submodules --no-verify --porcelain --force-with-lease=refs/heads/factory/<id>:`,
global and system git configuration off, and `credential.helper` reset then set to
`!gh auth git-credential`.

**Rationale** (local bare remote): first push creates the branch; the same commit again reports
`up to date`; a branch at another commit is `rejected (stale info)` and unchanged.

**Alternatives**: GitHub's create-ref API (needs the objects pushed first anyway).

## R7. Git host access

**Decision**: the GitHub adapter shells out to `gh` with `-R owner/name` and `--json`. No token is
read or stored.

**Verified from `gh` 2.108.0 help**: `pr create --draft --head --base --body-file`,
`pr view|list --json` (state, headRefOid, baseRefName, isCrossRepository, author, createdAt,
mergedAt, commits), `pr checks --json name,bucket,startedAt,completedAt`.

Draft PRs are available on every repository, private Free included, since
[2025-05-01](https://github.blog/changelog/2025-05-01-draft-pull-requests-are-now-available-in-all-repositories).

## R8. Usage from saved transcripts

**Decision**: turns = distinct assistant `message.id`; tokens = the `usage` of each distinct message
summed; compactions = `system` lines with `subtype: compact_boundary`; agent minutes = first to last
timestamp; over the main and subagent files.

**Rationale**: in local transcripts one reply spans several lines (174 lines for 65 replies in one
file) and the repeated `usage` values were identical across 1787 multi-line replies, so summing
lines would overcount.

## R9. "The run's own" commits (FR-005)

**Decision**: at dispatch, record the repository's ref and reflog tips. At delivery, no commit of
`base..verified` that the remote lacks may be reachable from a recorded tip.

**Rationale**: commit dates and authors are forgeable; reachability before the run is not.

**Alternatives**: require linear history (stricter than the spec); compare with current refs
(withholds once Angel branches from the order branch).
