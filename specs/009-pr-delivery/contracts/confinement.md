# Contract: confined command execution (FR-010 to FR-012)

One `sandbox-exec` profile per verification command. Parameters: `WORK` (the command's checkout),
`VHOME`, `VTMP`, `MARKER`. Paths are passed as `-D` parameters, never spliced into the profile text.

## Rules

```scheme
(version 1)
(deny default)
(deny sysctl*)
(deny process-info*)
(allow process-exec process-fork)
(allow signal (target same-sandbox))
(allow process-info* (target self))
(allow process-info* (target same-sandbox))
(allow sysctl-read
  (sysctl-name-prefix "hw.") (sysctl-name-prefix "machdep.") (sysctl-name-prefix "vm.")
  (sysctl-name "kern.ostype" "kern.osrelease" "kern.osversion" "kern.version" "kern.hostname"
    "kern.argmax" "kern.ngroups" "kern.osproductversion" "kern.boottime" "kern.maxfilesperproc"
    "kern.usrstack64" "kern.osvariant_status" "kern.secure_kernel"))
(allow file-read-metadata)
(allow file-read* (literal "/") (subpath "/usr") (subpath "/bin") (subpath "/sbin")
  (subpath "/System") (subpath "/Library") (subpath "/opt/homebrew") (subpath "/private/etc")
  (subpath "/private/var/db") (subpath "/private/var/select")
  (literal "/dev/null") (literal "/dev/zero") (literal "/dev/random") (literal "/dev/urandom")
  (subpath "/dev/fd") (literal "/dev/tty") (literal "/dev/ptmx")
  (subpath (param "WORK")) (subpath (param "VHOME")) (subpath (param "VTMP"))
  (literal (param "MARKER")))
(deny file-read* (subpath "/Library/Keychains") (subpath "/private/var/db/dslocal")
  (subpath "/opt/homebrew/var"))
(allow file-write* (subpath (param "WORK")) (subpath (param "VHOME")) (subpath (param "VTMP"))
  (literal "/dev/null") (literal "/dev/tty") (literal "/dev/ptmx"))
(allow file-ioctl (literal "/dev/null") (literal "/dev/tty") (literal "/dev/ptmx"))
(allow file-read* file-write* file-ioctl
  (require-all (regex #"^/dev/ttys[0-9]+") (extension "com.apple.sandbox.pty")))
(allow pseudo-tty)
(allow ipc-posix-sem (ipc-posix-name-regex #"^/mp-"))
(allow ipc-posix-shm (ipc-posix-name-regex #"^/psm_"))
(allow mach-lookup (global-name "com.apple.system.opendirectoryd.libinfo"))
(allow system-socket)
(allow network-bind (subpath (param "WORK")) (subpath (param "VTMP")))
(allow network-outbound (remote tcp4 "*:*") (remote udp4 "*:*"))
(deny network-outbound (remote tcp4 "localhost:*") (remote udp4 "localhost:*"))
(allow network-outbound (literal "/private/var/run/mDNSResponder"))
(allow network-outbound (subpath (param "WORK")) (subpath (param "VTMP")))
```

Added per run: a `file-read*` subpath for each sealed toolchain directory, and `file-read-data`
literals for the parent folders of `WORK`.

Outbound is IPv4 only. With `remote tcp` and `remote udp`, which cover IPv6 too, an IPv4-mapped
spelling (`::ffff:a.b.c.d`) reached this machine: loopback on macOS 26, its own network addresses on
26 and 27. No rule that kept IPv6 open refused both. The denial written with `remote ip` did not
block under `deny default`. The credential denials follow the toolchain allowances. The three `deny file-read*` lines were not part of the spike and need
their own canary tests.

## Leftover processes (research R3)

- Before a command starts, `MARKER` and `MARKER.not` both exist as regular files in one directory
  outside the writable directories. The caller of `build_argv` creates both. The profile allows
  reading only `MARKER`.
- A process is marked only when `sandbox_check` says it may read `MARKER` (`True`) and may not read
  `MARKER.not` (`False`). An inconclusive answer (`None`) is never a match.
- A process that has gone is ignored. A live process with an inconclusive answer is not signalled,
  and that scan is not clean.
- The sweep takes its candidates only from `marked_processes`, rechecks each start time, and
  signals one pid at a time with `os.kill`.

## Factory git over a source repository

- The verifier's own git, which runs unconfined, never lazy-fetches (`GIT_NO_LAZY_FETCH=1`): a
  promisor remote in the source's config would otherwise run a program.
- It copies no symlinked file from the source into a command's checkout.

## Environment

`PATH`, `USER`, `HOME=VHOME`, `TMPDIR=VTMP`. Nothing else is inherited.

## Outcomes

| Condition | Result | Stored |
|---|---|---|
| `sandbox-exec` cannot apply, or the `sandbox_check` self-test fails | `verification=confinement_unavailable`, `next=run_sf_outside_sandbox` | nothing |
| A marked process survives the sweep | `verification=processes_left`, `next=retry` | nothing |
| Otherwise | the command's own result, as today | as today |

## Canary tests (each must be refused)

Also refused: the SSH agent socket, a git credential helper, user preferences (read and write),
`launchctl submit` and `bootstrap`, `osascript`, `crontab`, `at`, another terminal's tty (read,
write, ioctl), loopback spelled `0.0.0.0`, `::`, `::ffff:127.0.0.1` and `fe80::1%lo0`, and VPN or
Docker bridge addresses.

Read: every FR-010 location, the data directory, another temp directory, a stash object, an outside
process's environment, the keychain service. Write: data directory, source repository. Connect:
loopback TCP and UDP (IPv4, IPv6), own LAN address, outside unix socket. Also: signal an outside
process, pasteboard, `open`, and a `setsid` daemon that must not outlive its command.
