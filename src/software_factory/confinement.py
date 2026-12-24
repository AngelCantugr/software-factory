"""Confined verification commands on macOS (009 FR-010 to FR-012).

One ``sandbox-exec`` profile per command, and a sweep for the processes a command leaves behind.
The rules are those of ``specs/009-pr-delivery/contracts/confinement.md``.
"""

import ctypes
import functools
import os
import pwd
import signal
import struct
import subprocess
import tempfile
import time
import unicodedata
from contextlib import suppress
from pathlib import Path

from software_factory.config import pw_home
from software_factory.errors import FactoryError, ReasonCode

SANDBOX_EXEC = "/usr/bin/sandbox-exec"

# 007 FR-010's list, the Claude sign-in files and the login keychain, relative to the operator's home.
_CREDENTIALS_IN_HOME = (
    ".ssh",
    ".config/gh",
    ".config/git/credentials",
    ".git-credentials",
    ".netrc",
    ".aws",
    ".config/gcloud",
    ".azure",
    ".kube",
    ".docker/config.json",
    ".npmrc",
    ".pypirc",
    ".claude",
    ".claude.json",
    "Library/Keychains",
)
_SYSTEM_CREDENTIALS = ("/Library/Keychains", "/private/var/db/dslocal")

# Paths reach the profile only as -D parameters, so no path can add a rule of its own.
_PROFILE_RULES = """\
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
"""

# Must follow every allowance, the per-run toolchain ones included: the last matching rule wins.
_PROFILE_DENIALS_AND_REST = """\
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
"""

# <sandbox.h>: match the operation against a path, and do not log the refusals the check provokes.
_FILTER_PATH = 1
_CHECK_NO_REPORT = 0x40000000

# <sys/proc_info.h>: struct proc_bsdinfo, which ends with the start time in seconds and microseconds.
_PROC_PIDTBSDINFO = 3
_BSDINFO_SIZE = 136
_BSDINFO_START_OFFSET = 120

_CLEAN_SCANS = 2
_MAX_SCANS = 20
_SCAN_INTERVAL_SECONDS = 0.1


def credential_locations(home) -> list[str]:
    """The places a confined command or a session must never read, for the operator's ``home``."""
    return [*(os.path.join(home, name) for name in _CREDENTIALS_IN_HOME), *_SYSTEM_CREDENTIALS]


def _spelled_alike(path: str) -> str:
    """One spelling for names that a case-insensitive disk holds to be the same."""
    return unicodedata.normalize("NFD", path).casefold()


def _identity(path) -> tuple[int, int] | None:
    try:
        found = os.stat(path)
    except OSError:
        return None
    return found.st_dev, found.st_ino


def _is_within(inner, outer) -> bool:
    """Whether ``inner`` is ``outer`` or lies under it, by real path or by the files themselves."""
    real_inner, real_outer = os.path.realpath(inner), os.path.realpath(outer)
    folded_inner, folded_outer = _spelled_alike(real_inner), _spelled_alike(real_outer)
    if folded_inner == folded_outer or folded_inner.startswith(folded_outer.rstrip("/") + "/"):
        return True
    # A macOS firmlink gives one directory two real paths, which only the file numbers tell.
    wanted = _identity(real_outer)
    return wanted is not None and any(
        _identity(path) == wanted for path in (real_inner, *Path(real_inner).parents)
    )


def is_unsafe_toolchain_dir(entry: str, *, home, factory_dirs) -> bool:
    """Whether ``entry`` must not be readable as a toolchain directory (009 FR-010).

    It is unsafe when it is relative, is the home directory, or holds or lies in a credential
    location or one of the factory's own directories.
    """
    if not os.path.isabs(entry):
        return True
    if _is_within(entry, home) and _is_within(home, entry):
        return True
    return any(
        _is_within(entry, location) or _is_within(location, entry)
        for location in (*credential_locations(home), *factory_dirs)
    )


def build_argv(
    argv, *, work, vhome, vtmp, marker, toolchain_dirs=(), denied=()
) -> list[str]:
    """``argv`` wrapped so that it runs confined to ``work``, ``vhome`` and ``vtmp``.

    The caller creates ``marker`` and ``marker.not`` first; the sweep finds the command's processes
    by which of the two they may read. No toolchain allowance opens a credential location or a
    ``denied`` path.
    """
    # The kernel matches rules against real paths, so a symlinked spelling would match nothing.
    work = os.path.realpath(work)
    parameters = {
        "WORK": work,
        "VHOME": os.path.realpath(vhome),
        "VTMP": os.path.realpath(vtmp),
        "MARKER": os.path.realpath(marker),
    }
    allowances = []
    for index, directory in enumerate(toolchain_dirs):
        name = f"TOOLCHAIN_{index}"
        parameters[name] = os.path.realpath(directory)
        allowances.append(f'(allow file-read* (subpath (param "{name}")))\n')
    for index, parent in enumerate(Path(work).parents):
        name = f"PARENT_{index}"
        parameters[name] = str(parent)
        allowances.append(f'(allow file-read-data (literal (param "{name}")))\n')

    denials = []
    for index, path in enumerate((*credential_locations(pw_home()), *denied)):
        name = f"DENIED_{index}"
        parameters[name] = os.path.realpath(path)
        denials.append(f'(deny file-read* (subpath (param "{name}")))\n')
    # The marker may lie in a denied directory, and the sweep needs it to stay readable.
    denials.append('(allow file-read* (literal (param "MARKER")))\n')

    profile = _PROFILE_RULES + "".join(allowances + denials) + _PROFILE_DENIALS_AND_REST
    definitions = [part for name, value in parameters.items() for part in ("-D", f"{name}={value}")]
    return [SANDBOX_EXEC, *definitions, "-p", profile, "--", *argv]


def environment(*, vhome, vtmp) -> dict[str, str]:
    """The whole environment of a confined command: nothing else is inherited."""
    return {
        "PATH": os.environ.get("PATH", os.defpath),
        "USER": pwd.getpwuid(os.getuid()).pw_name,
        "HOME": str(vhome),
        "TMPDIR": str(vtmp),
    }


@functools.cache
def _libsystem():
    library = ctypes.CDLL("/usr/lib/libSystem.B.dylib", use_errno=True)
    # Only the fixed parameters: sandbox_check is variadic, and ctypes passes what follows
    # these as variadic arguments, which Apple silicon puts somewhere else.
    library.sandbox_check.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int]
    library.proc_listallpids.argtypes = [ctypes.c_void_p, ctypes.c_int]
    library.proc_pidinfo.argtypes = [
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_uint64,
        ctypes.c_void_p,
        ctypes.c_int,
    ]
    return library


def may_read(pid: int, path) -> bool | None:
    """Whether the sandbox of ``pid`` lets it read ``path``; ``None`` when there is no answer."""
    answer = _libsystem().sandbox_check(
        pid,
        b"file-read-data",
        _FILTER_PATH | _CHECK_NO_REPORT,
        ctypes.c_char_p(os.fsencode(path)),
    )
    return {0: True, 1: False}.get(answer)


def _all_pids() -> list[int]:
    library = _libsystem()
    expected = library.proc_listallpids(None, 0)
    buffer = (ctypes.c_int * (max(expected, 0) * 2 + 64))()
    count = library.proc_listallpids(buffer, ctypes.sizeof(buffer))
    if count <= 0:  # an empty listing must never pass for "nothing left"
        raise OSError(ctypes.get_errno(), "the processes cannot be listed")
    return list(buffer[:count])


def _start_time(pid: int) -> tuple[int, int] | None:
    """What tells a process from a later one reusing its pid; ``None`` once it has gone."""
    buffer = ctypes.create_string_buffer(_BSDINFO_SIZE)
    size = _libsystem().proc_pidinfo(pid, _PROC_PIDTBSDINFO, 0, buffer, _BSDINFO_SIZE)
    if size != _BSDINFO_SIZE:
        return None
    return struct.unpack_from("=QQ", buffer, _BSDINFO_START_OFFSET)


def _is_marked(pid: int, marker: str) -> bool | None:
    """Whether ``pid`` runs under the profile of ``marker``; ``None`` when there is no telling."""
    # Both answers must be definite: an unconfined process may read the twin too, and no answer
    # about the twin would otherwise match it.
    # The twin goes first: entering a sandbox is one-way, so a process that does so between the
    # two questions can be refused the marker afterwards, but never gain it after losing the twin.
    reads_twin = may_read(pid, f"{marker}.not")
    reads_marker = may_read(pid, marker)
    if reads_marker is None or reads_twin is None:
        return None
    return reads_marker and not reads_twin


def _other_pids() -> list[int]:
    own = os.getpid()
    return [pid for pid in _all_pids() if pid > 1 and pid != own]


def marked_processes(marker) -> list[int]:
    """The processes running under the profile that was built with ``marker``."""
    marker = os.path.realpath(marker)
    return [pid for pid in _other_pids() if _is_marked(pid, marker) is True]


def _is_unanswered(pid: int, marker: str) -> bool:
    """Whether ``pid`` is a live process that may or may not be one of the command's."""
    started = _start_time(pid)
    # A process that went, or gave up its pid, while being asked has nothing left to tell.
    return started is not None and _is_marked(pid, marker) is None and _start_time(pid) == started


def _kill_if_still_marked(pid: int, marker: str) -> None:
    started = _start_time(pid)
    # Asked again between two readings of the start time, so that the answer and the signal
    # are about one process even if the pid was reused since the scan.
    if started is None or _is_marked(pid, marker) is not True or _start_time(pid) != started:
        return
    with suppress(ProcessLookupError, PermissionError):  # still there at the next scan if it matters
        os.kill(pid, signal.SIGKILL)


def sweep(marker) -> None:
    """Kill what a confined command left behind, until two scans in a row are clean.

    A scan is clean when it finds nothing marked and every live process gave a definite answer.

    Raises ``PROCESSES_LEFT`` when something is still there after a bounded number of scans.
    """
    marker = os.path.realpath(marker)
    clean = 0
    for _ in range(_MAX_SCANS):
        found = marked_processes(marker)
        unclean = found or any(_is_unanswered(pid, marker) for pid in _other_pids())
        clean = 0 if unclean else clean + 1
        if clean == _CLEAN_SCANS:
            return
        for pid in found:
            _kill_if_still_marked(pid, marker)
        time.sleep(_SCAN_INTERVAL_SECONDS)
    raise FactoryError(ReasonCode.PROCESSES_LEFT)


def _probe_tells_marker_from_twin(root: Path) -> bool:
    """Start a confined process and ask ``sandbox_check`` about it, as the sweep will."""
    work, vhome, vtmp = root / "work", root / "home", root / "tmp"
    for directory in (work, vhome, vtmp):
        directory.mkdir()
    marker = root / "marker"
    twin = Path(f"{marker}.not")
    marker.touch()
    twin.touch()
    argv = build_argv(["/bin/cat"], work=work, vhome=vhome, vtmp=vtmp, marker=marker)
    with subprocess.Popen(
        argv,
        cwd=work,
        env=environment(vhome=vhome, vtmp=vtmp),
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        bufsize=0,
    ) as probe:
        try:
            # The echo proves the profile is applied before anything is asked about the process.
            probe.stdin.write(b"ready\n")
            if probe.stdout.readline() != b"ready\n":
                return False
            return may_read(probe.pid, str(marker)) is True and may_read(probe.pid, str(twin)) is False
        finally:
            probe.kill()


def self_test() -> None:
    """Raise ``CONFINEMENT_UNAVAILABLE`` unless a command can be confined and then found."""
    try:
        with tempfile.TemporaryDirectory(prefix="sf-selftest-") as directory:
            available = _probe_tells_marker_from_twin(Path(directory).resolve())
    except (OSError, AttributeError):  # no sandbox-exec, or no sandbox_check to call
        available = False
    if not available:
        raise FactoryError(ReasonCode.CONFINEMENT_UNAVAILABLE)
