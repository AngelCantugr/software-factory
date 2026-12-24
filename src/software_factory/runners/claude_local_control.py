"""Claude-local runner: operations on an already launched run (005 FR-002, FR-003).

A mixin of ``ClaudeLocalRunner``; it uses the host's attributes and listing and never imports it.
"""

import contextlib
import ctypes
import errno
import fcntl
import hashlib
import json
import os
import re
import signal
import stat
import sys
import tempfile
import time
from collections.abc import Callable, Mapping
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal, TypeGuard

from software_factory.git_hooks import disable_configured_hooks
from software_factory.runner import Outputs, Poll, Problem, Saved, SavedFile
from software_factory.runners._proc import RunnerError, run_bounded
from software_factory.runners.claude_local_args import (
    CHECKOUT_DIR,
    SESSION_ID,
    SETTINGS_FILE,
    LaunchArgs,
    is_safe_order_id,
    parse_launch_args,
)

# research.md R1 as confirmed by s7-findings.md Q1; any other listed value is "unknown".
_POLL_STATES: dict[str, Literal["running", "waiting", "finished", "failed"]] = {
    "working": "running",
    "blocked": "waiting",
    "done": "finished",
    "stopped": "finished",
    "failed": "failed",
}
_TRANSCRIPT_ID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")
# The characters the CLI turns into "-" in a project directory name (s7-findings.md Q2).
_MANGLED = re.compile(r"[/._]")
# A stop is confirmed only in these states and with no process listed (research.md R1, R2).
_STOPPED_STATES = frozenset(
    state for state, polled in _POLL_STATES.items() if polled in ("finished", "failed")
)
# The CLI labels a session with a separate model call after each turn: it stays `working` for good when
# that reply is unusable, and reads `blocked` when the last message asks something (005 idle-findings.md).
# Either way an idle or ended process that has written nothing for this long has ended its turn, and
# nobody will start another; the wait is for a subagent still at work.
_IDLE_FINISHED_SECONDS = 300
_LSOF = "/usr/sbin/lsof"
_SCAN_TIMEOUT = 30.0
_SCAN_MAX_BYTES = 1024 * 1024
# A killed process can still show in the very next scan, so allow it a moment to go.
_SCAN_TRIES = 5
_SCAN_PAUSE = 0.2
_PID = re.compile(rb"[1-9][0-9]*")
# How lsof prints a byte of a name that is not printable ASCII, and a backslash.
_LSOF_ESCAPE = re.compile(rb"\\(x[0-9a-f]{2}|[\\bfnrt])")
_LSOF_ESCAPED = {
    b"\\": b"\\",
    b"b": b"\b",
    b"f": b"\f",
    b"n": b"\n",
    b"r": b"\r",
    b"t": b"\t",
}
# <libproc.h>: struct proc_bsdshortinfo is 64 bytes and its second uint32 is the parent pid.
_PROC_PIDT_SHORTBSDINFO = 13
_SHORTBSDINFO_WORDS = 16
# <sys/syslimits.h> MAXPATHLEN, the buffer F_GETPATH fills.
_MAXPATHLEN = 1024
# What Linux appends to the /proc cwd of a directory that has been removed.
_DELETED = " (deleted)"
# Added to the host's hook and fsmonitor settings for the factory's own commit (research.md R4).
# The identity is explicit because the operator's home may hold none (research R11).
_COMMIT_CONFIG = (
    "-c",
    "commit.gpgsign=false",
    "-c",
    "diff.ignoreSubmodules=all",
    "-c",
    "user.name=Software Factory",
    "-c",
    "user.email=software-factory@localhost",
    # Unset, git would still read the files under the operator's HOME by these names.
    "-c",
    "core.excludesFile=/dev/null",
    "-c",
    "core.attributesFile=/dev/null",
)
# A configuration name that gives a filter a program; git lowercases all of it but the filter's name.
_FILTER_PROGRAM_KEY = re.compile(rb"filter\..*\.(?:clean|smudge|process)", re.DOTALL)
_CLAUDE_JSON = ".claude.json"
# Bound on git listings that must be read whole; a longer one is refused, never cut.
_GIT_LISTING_MAX_BYTES = 1024 * 1024
_AGENTS_LISTING_MAX_BYTES = 1024 * 1024
# What the core accepts as a saved path (contracts/transcripts.md); anything else is unsafe.
_SAVED_PATH = re.compile(r"transcripts/[A-Za-z0-9._/-]{1,188}")
_SAVED_PATH_MAX = 200
_COPY_CHUNK = 1024 * 1024
# Directory levels below ``<id>/`` that are entered; a deeper one is reported unsafe.
_MAX_DEPTH = 8
_UNSAFE: Problem = "TRANSCRIPT_UNSAFE"
_ABSENT: Problem = "TRANSCRIPT_ABSENT"


def _is_stopped(session: dict) -> bool:
    return (
        session.get("state") in _STOPPED_STATES
        and "pid" not in session
        and "status" not in session
    )


def _require_no_symlink(path: Path) -> None:
    """Refuse a symlink at any component of ``path``, so a planted link cannot redirect us."""
    for component in (*reversed(path.parents), path):
        try:
            mode = os.lstat(component).st_mode
        except FileNotFoundError:
            return  # nothing exists from here down
        if stat.S_ISLNK(mode):
            raise RunnerError()


def _is_real_directory(path: Path) -> bool:
    """False when ``path`` is absent or anything else, a symlink to a directory included."""
    try:
        mode = os.lstat(path).st_mode
    except FileNotFoundError:
        return False
    return stat.S_ISDIR(mode)


def _settings_unchanged(path: Path, expected: bytes) -> bool:
    """True only for a regular file (never a link) whose bytes hash to ``expected``'s (FR-011)."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as fh:
            if not stat.S_ISREG(os.fstat(fh.fileno()).st_mode):
                return False
            # One byte past the expected length is enough to tell a longer file apart.
            found = fh.read(len(expected) + 1)
    except OSError:  # missing, a link, unreadable: all changed
        return False
    return hashlib.sha256(found).digest() == hashlib.sha256(expected).digest()


def _raise(error: OSError) -> None:
    raise error


def _require_no_nested_git(checkout: Path) -> None:
    """Refuse a ``.git`` entry below the top level: git would not commit what it covers.

    ``os.walk`` does not follow symlinks, and by default would skip an unreadable directory.
    """
    for directory, subdirectories, files in os.walk(checkout, onerror=_raise):
        if directory == str(checkout):
            if ".git" in subdirectories:
                subdirectories.remove(".git")  # the checkout's own, which is never read
        # Any letter case: git finds ".GIT" too on a case-insensitive disk.
        elif any(name.casefold() == ".git" for name in (*subdirectories, *files)):
            raise RunnerError()


def _worktree_git_dir(common_dir: Path, checkout: Path) -> Path:
    """The one git directory of the sealed repository that was made for ``checkout``.

    Found from the repository's side: the session can rewrite the checkout's ``.git`` file to
    aim git at configuration of its choosing, so that file is never read.
    """
    wanted = str(checkout / ".git")
    found = []
    for entry in (Path(os.path.realpath(common_dir)) / "worktrees").iterdir():
        try:
            recorded = os.fsdecode((entry / "gitdir").read_bytes()).removesuffix("\n")
        except (FileNotFoundError, NotADirectoryError):
            continue
        # git records a path relative to the entry under worktree.useRelativePaths.
        if os.path.normpath(os.path.join(entry, recorded)) == wanted:
            found.append(entry)
    if len(found) != 1:
        raise RunnerError()
    return found[0]


def _hooks_off(config_names: bytes) -> list[str]:
    """``disable_configured_hooks``, refusing with a RunnerError what it cannot disable."""
    options = disable_configured_hooks(config_names)
    if options is None:
        raise RunnerError()
    return options


def _require_on_disk_spelling(root: Path) -> None:
    """Refuse a root that the disk spells differently (letter case, normalization, firmlink).

    A scan reports on-disk names, so such a root would match no process and look confirmed.
    """
    fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        if sys.platform == "darwin":
            reply = fcntl.fcntl(fd, fcntl.F_GETPATH, bytes(_MAXPATHLEN))
            on_disk = reply.partition(b"\0")[0]
        else:
            on_disk = os.fsencode(os.readlink(f"/proc/self/fd/{fd}"))
    finally:
        os.close(fd)
    if on_disk != os.fsencode(root):
        raise RunnerError()


def _unescape(name: bytes) -> bytes:
    def byte(match: re.Match[bytes]) -> bytes:
        code = match[1]
        decoded = (
            bytes([int(code[1:], 16)]) if code[:1] == b"x" else _LSOF_ESCAPED[code]
        )
        # Neither can be part of a name, and "/" would invent a path component.
        if decoded in (b"/", b"\0"):
            raise RunnerError()
        return decoded

    return _LSOF_ESCAPE.sub(byte, name)


def _lsof_directories(env: dict[str, str]) -> dict[int, str]:
    """Working directory of each process of the current user (macOS)."""
    out = run_bounded(
        [_LSOF, "-w", "-a", "-u", str(os.getuid()), "-d", "cwd", "-F", "pn"],
        timeout=_SCAN_TIMEOUT,
        env=env,
        cwd="/",  # lsof lists itself too, and must not appear to work in a checkout
        max_bytes=_SCAN_MAX_BYTES + 1,
    )
    if len(out) > _SCAN_MAX_BYTES:
        raise RunnerError()  # a cut listing confirms nothing
    listed: set[int] = set()
    directories: dict[int, str] = {}
    pid = None
    for line in out.split(b"\n"):
        field, value = line[:1], line[1:]
        if field == b"p" and _PID.fullmatch(value):
            pid = int(value)
            listed.add(pid)
        elif field == b"n" and pid is not None:
            directories[pid] = os.fsdecode(_unescape(value))
        elif line not in (b"fcwd", b""):
            raise RunnerError()
    if os.getpid() not in listed:
        raise RunnerError()  # a scan that misses its own caller did not work
    return directories


def _proc_directories() -> dict[int, str]:
    """Working directory of each process of the current user (Linux)."""
    directories: dict[int, str] = {}
    for name in os.listdir("/proc"):
        if not name.isdigit():
            continue
        # Gone since the listing, or a process the kernel will not let us inspect.
        with contextlib.suppress(
            FileNotFoundError, ProcessLookupError, PermissionError
        ):
            if os.stat(f"/proc/{name}").st_uid == os.getuid():
                link = f"/proc/{name}/cwd"
                directory = os.readlink(link)
                # No links left tells a removed directory from one really named that way.
                if directory.endswith(_DELETED) and os.stat(link).st_nlink == 0:
                    directory = directory.removesuffix(_DELETED)
                directories[int(name)] = directory
    return directories


def _process_exists(pid: int) -> bool:
    try:
        os.kill(pid, 0)  # signal 0 delivers nothing
    except ProcessLookupError:
        return False
    except PermissionError:
        pass
    return True


def _parent_pid(pid: int) -> int | None:
    """Parent of ``pid``, or None when it is gone; OSError when it may not be inspected."""
    if sys.platform != "darwin":
        try:
            with open(f"/proc/{pid}/stat", "rb") as handle:
                # The command name may hold spaces and ")", so split after the last ")".
                return int(handle.read().rpartition(b")")[2].split()[1])
        except (FileNotFoundError, ProcessLookupError):
            # A /proc mounted with hidepid gives the same error for a live process.
            if _process_exists(pid):
                raise
            return None
    # libproc, unlike lsof, also reports other users' processes (a terminal's root "login").
    libproc = ctypes.CDLL("/usr/lib/libproc.dylib", use_errno=True)
    info = (ctypes.c_uint32 * _SHORTBSDINFO_WORDS)()
    size = ctypes.sizeof(info)
    got = libproc.proc_pidinfo(
        pid, _PROC_PIDT_SHORTBSDINFO, ctypes.c_uint64(0), info, size
    )
    if got == size:
        return info[1]
    code = ctypes.get_errno()
    if code == errno.ESRCH:
        return None
    raise OSError(code, os.strerror(code))


def _own_lineage() -> tuple[set[int], bool]:
    """This process and its ancestors, and whether that is all of them.

    None of them may ever be signalled, so an incomplete answer forbids signalling anything.
    """
    lineage = {os.getpid(), os.getppid()}
    pid = os.getppid()
    while pid > 1:
        try:
            parent = _parent_pid(pid)
        except OSError:
            return lineage, False
        if parent is None:
            break
        if parent in lineage:
            return lineage, False  # a loop means a reused pid: the chain is not trusted
        lineage.add(parent)
        pid = parent
    return lineage, True


def _require_valid_input(order_id: object, handle: object) -> None:
    """FR-002: refuse a malformed order id or handle before any external command."""
    if not (
        is_safe_order_id(order_id)
        and isinstance(handle, str)
        and SESSION_ID.fullmatch(handle)
    ):
        raise RunnerError()


def _make_private_dir(path: Path) -> None:
    """Create ``path`` (0700) if absent; an existing entry must be a real directory."""
    with contextlib.suppress(FileExistsError):
        os.mkdir(path, 0o700)
    if not stat.S_ISDIR(os.lstat(path).st_mode):
        raise RunnerError()


def _fsync_directory(path: Path) -> None:
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _hash_regular_file(path: Path) -> str | None:
    """SHA-256 of a regular file opened without following a link; None for anything else."""
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as fh:
        if not stat.S_ISREG(os.fstat(fh.fileno()).st_mode):
            return None
        digest = hashlib.sha256()
        while chunk := fh.read(_COPY_CHUNK):
            digest.update(chunk)
    return digest.hexdigest()


def _scan_names(directory: Path) -> list[tuple[str, int]]:
    """(name, st_mode) of each entry of ``directory`` by ``lstat``, sorted by name."""
    with os.scandir(directory) as entries:
        return sorted(
            (entry.name, entry.stat(follow_symlinks=False).st_mode) for entry in entries
        )


def _lstat_mode(path: Path) -> int | None:
    try:
        return os.lstat(path).st_mode
    except FileNotFoundError:
        return None


def _valid_transcript_id(value: object) -> TypeGuard[str]:
    return isinstance(value, str) and _TRANSCRIPT_ID.fullmatch(value) is not None


def _chain_state(chain: list[Path]) -> str:
    """``absent`` / ``unsafe`` / ``ok`` for a top-down chain of directories, by ``lstat``.

    A link or any non-directory is unsafe and nothing below it is looked at.
    """
    for path in chain:
        mode = _lstat_mode(path)
        if mode is None:
            return "absent"
        if not stat.S_ISDIR(mode):
            return "unsafe"
    return "ok"


def _transcript_sources(
    project: Path, transcript_id: str
) -> tuple[list[tuple[Path, str]], int]:
    """The session's regular files as (path, relative name) and the count of unsafe entries.

    The main file and every regular file below ``<id>/`` (research.md R6); a link, FIFO or
    other type is unsafe and never opened.
    """
    sources: list[tuple[Path, str]] = []
    unsafe = 0
    main = project / f"{transcript_id}.jsonl"
    mode = _lstat_mode(main)
    if mode is not None:
        if stat.S_ISREG(mode):
            sources.append((main, f"transcripts/{transcript_id}.jsonl"))
        else:
            unsafe += 1
    session_dir = project / transcript_id
    mode = _lstat_mode(session_dir)
    if mode is None:
        return sources, unsafe
    if not stat.S_ISDIR(mode):
        return sources, unsafe + 1
    found, bad = _walk_session_dir(session_dir, f"transcripts/{transcript_id}", 1)
    return sources + found, unsafe + bad


def _walk_session_dir(
    directory: Path, rel_prefix: str, depth: int
) -> tuple[list[tuple[Path, str]], int]:
    """Every regular file below ``directory`` and the count of unsafe entries.

    Real directories are entered (never a link); a link, FIFO or other type is unsafe, as is
    an empty directory and one nested deeper than ``_MAX_DEPTH``.
    """
    sources: list[tuple[Path, str]] = []
    unsafe = 0
    entries = _scan_names(directory)
    if not entries:
        return sources, 1
    for name, mode in entries:
        rel = f"{rel_prefix}/{os.fsdecode(name)}"
        if stat.S_ISREG(mode):
            sources.append((directory / name, rel))
        elif stat.S_ISDIR(mode) and depth < _MAX_DEPTH:
            found, bad = _walk_session_dir(directory / name, rel, depth + 1)
            sources += found
            unsafe += bad
        else:
            unsafe += 1
    return sources, unsafe


def _acceptable_name(rel_path: str) -> bool:
    return (
        _SAVED_PATH.fullmatch(rel_path) is not None
        and ".." not in rel_path
        and len(rel_path) <= _SAVED_PATH_MAX
    )


class ClaudeLocalControl:
    """``poll``, ``cancel``, ``collect`` and ``release`` for a stored handle."""

    _root: Path
    _runner_home: Path
    _artefact_root: Path
    _env: dict[str, str]
    _claude_env: dict[str, str]  # the allowlisted environment with HOME=<runner home>
    _runner_home_lock: Callable[[], contextlib.AbstractContextManager[None]]
    _listed_sessions: Callable[[str, Path], list[dict]]
    _order_lock: Callable[[str], contextlib.AbstractContextManager[None]]
    _repo_lock: Callable[[str], contextlib.AbstractContextManager[None]]
    _claude_exe: Callable[[], str]
    _git: str
    _git_out: Callable[..., str]
    _sleep: Callable[[float], None]
    _timeouts: Any  # the host's Timeouts

    def poll(self, order_id: str, handle: str) -> Poll:
        """State of the run, changing nothing; an unreadable listing is a bare RunnerError."""
        try:
            return self._poll(order_id, handle)
        except Exception:  # noqa: BLE001, S110 - no OS or runner text may escape (FR-016)
            pass
        # Raised outside the handler so the error carries no chain.
        raise RunnerError()

    def cancel(self, order_id: str, handle: str) -> None:
        """Stop the order's sessions and kill what still works in its checkout.

        Sessions are removed only by ``release``. Returns only once both are confirmed; anything else is a bare RunnerError (FR-004).
        """
        try:
            self._cancel(order_id, handle)
            return
        except Exception:  # noqa: BLE001, S110 - no OS or runner text may escape (FR-016)
            pass
        raise RunnerError()

    def collect(self, order_id: str, handle: str, launch_description: dict) -> Outputs:
        """Commit what the run left uncommitted to the order's branch; never merge or push.

        An absent checkout is reported as ``checkout=None``; a refusal is a bare RunnerError
        and commits nothing (FR-005).
        """
        try:
            return self._collect(order_id, handle, launch_description)
        except Exception:  # noqa: BLE001, S110 - no OS or runner text may escape (FR-016)
            pass
        raise RunnerError()

    def release(self, order_id: str, handle: str, launch_description: dict) -> None:
        """Remove the order's sessions, then its checkout and worktree entry; keep the branch.

        Uncommitted work is discarded. A session that is not over, or a removal that cannot be
        completed, is a bare RunnerError; once done, calling again succeeds (FR-006).
        """
        try:
            self._release(order_id, handle, launch_description)
            return
        except Exception:  # noqa: BLE001, S110 - no OS or runner text may escape (FR-016)
            pass
        raise RunnerError()

    def save_transcripts(
        self, order_id: str, handle: str, launch_description: dict
    ) -> Saved:
        """Copy the session's transcripts to ``<artefact root>/<order id>/transcripts/`` (FR-013).

        Unsafe entries and absent transcripts are fixed problem codes (FR-015); any other
        failure is a bare RunnerError carrying no path or OS text (FR-014, FR-016).
        """
        try:
            return self._save_transcripts(order_id, handle, launch_description)
        except Exception:  # noqa: BLE001, S110 - no OS or runner text may escape (FR-016)
            pass
        # Raised outside the handler so the error carries no chain.
        raise RunnerError()

    def _save_transcripts(
        self, order_id: str, handle: str, launch_description: dict
    ) -> Saved:
        _require_valid_input(order_id, handle)
        checkout = self._root / order_id / CHECKOUT_DIR
        listed = self._listed_sessions(order_id, checkout)
        handled = [s for s in listed if s.get("id") == handle]
        if len(handled) != 1 or not _valid_transcript_id(handled[0].get("sessionId")):
            return Saved((), (_ABSENT,))
        # `release` removes the order's sessions, so every session listed for the checkout is
        # saved first; one that cannot be identified cannot be saved, which refuses (FR-014).
        transcript_ids = {
            handled[0]["sessionId"],
            *self._checkout_transcript_ids(checkout),
        }
        projects = Path(self._claude_env["HOME"]) / ".claude" / "projects"
        project = projects / _MANGLED.sub("-", os.path.realpath(checkout))
        chain = _chain_state([projects.parent, projects, project])
        if chain == "absent":
            return Saved((), (_ABSENT,))
        if chain == "unsafe":
            return Saved((), (_UNSAFE,))
        sources: list[tuple[Path, str]] = []
        unsafe = 0
        for transcript_id in sorted(transcript_ids):
            found, bad = _transcript_sources(project, transcript_id)
            sources += found
            unsafe += bad
        files: list[SavedFile] = []
        for source, rel_path in sources:
            if not _acceptable_name(rel_path):
                unsafe += 1
                continue
            saved = self._save_one(order_id, source, rel_path)
            if saved is None:
                unsafe += 1
            else:
                files.append(saved)
        if not files and not unsafe:
            return Saved((), (_ABSENT,))
        files.sort(key=lambda f: f.rel_path)
        return Saved(tuple(files), (_UNSAFE,) * unsafe)

    def _checkout_transcript_ids(self, checkout: Path) -> list[str]:
        """The ``sessionId`` of every session listed for ``checkout``, whatever its name.

        Mirrors ``ClaudeLocalRunner._listed_sessions`` (command, parse, cwd match) minus its
        name filter, which lives in claude_local.py and cannot be reused from here.

        A malformed listing, or a listed session without a usable id, raises RunnerError.
        """
        out = run_bounded(
            [self._claude_exe(), "agents", "--json", "--all", "--cwd", str(checkout)],
            timeout=self._timeouts.start,
            env=self._claude_env,
            max_bytes=_AGENTS_LISTING_MAX_BYTES,
        )
        try:
            entries = json.loads(out)
        except ValueError:
            entries = None
        if not isinstance(entries, list) or not all(
            isinstance(e, dict) for e in entries
        ):
            raise RunnerError()  # outside the handler: no cause or context
        where = os.path.realpath(checkout)
        ids = []
        for entry in entries:
            cwd = entry.get("cwd")
            if not isinstance(cwd, str) or os.path.realpath(cwd) != where:
                continue
            if not _valid_transcript_id(entry.get("sessionId")):
                raise RunnerError()
            ids.append(entry["sessionId"])
        return ids

    def _save_one(self, order_id: str, source: Path, rel_path: str) -> SavedFile | None:
        """Copy one file to its final name without replacing; None when it is unsafe.

        Copied to a temp name in the target directory while hashing, fsynced, then linked into
        place (so a crash leaves either nothing or a complete file) and the directory fsynced.
        """
        order_dir = self._artefact_root / order_id
        target = order_dir / rel_path
        # Ancestors above the artefact root keep os.makedirs' default mode; the root and
        # everything below it are 0700.
        os.makedirs(self._artefact_root.parent, exist_ok=True)
        chain = [self._artefact_root, order_dir]
        _make_private_dir(self._artefact_root)
        _make_private_dir(order_dir)
        directory = order_dir
        for part in Path(rel_path).parent.parts:
            directory = directory / part
            _make_private_dir(directory)
            chain.append(directory)
        tmp = directory / f".tmp-{os.urandom(8).hex()}"
        try:
            copied = self._copy_hashing(source, tmp)
            if copied is None:
                return None
            digest, size = copied
            try:
                os.link(tmp, target)
            except FileExistsError:
                # Kept when it holds the same bytes; anything else is not ours to replace.
                mode = _lstat_mode(target)
                if mode is None or not stat.S_ISREG(mode):
                    return None  # a link or another type at the target is unsafe
                if _hash_regular_file(target) != digest:
                    return None
                _fsync_directory(directory)  # the first attempt's fsync may have failed
            else:
                _fsync_directory(directory)
            # A directory's entry is durable only once its parent is fsynced. Done on every
            # call, created here or not, so a retry after a failed fsync still makes them
            # durable. Ancestors above the root that an earlier failed call created are
            # covered only through the root's parent.
            for parent in (self._artefact_root.parent, *chain[:-1]):
                _fsync_directory(parent)
            return SavedFile(rel_path, digest, size)
        finally:
            with contextlib.suppress(OSError):
                os.unlink(tmp)

    @staticmethod
    def _copy_hashing(source: Path, tmp: Path) -> tuple[str, int] | None:
        """Copy ``source`` to the new file ``tmp`` (0600) and fsync it; None if not a regular file."""
        src_fd = os.open(source, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(src_fd, "rb") as src:
            if not stat.S_ISREG(os.fstat(src.fileno()).st_mode):
                return None
            dst_fd = os.open(
                tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600
            )
            with os.fdopen(dst_fd, "wb") as dst:
                os.fchmod(dst.fileno(), 0o600)
                digest = hashlib.sha256()
                size = 0
                while chunk := src.read(_COPY_CHUNK):
                    digest.update(chunk)
                    dst.write(chunk)
                    size += len(chunk)
                dst.flush()
                os.fsync(dst.fileno())
        return digest.hexdigest(), size

    def _poll(self, order_id: str, handle: str) -> Poll:
        _require_valid_input(order_id, handle)
        checkout = self._root / order_id / CHECKOUT_DIR
        sessions = self._listed_sessions(order_id, checkout)
        # Only the one session that carries the handle may decide how the run ended.
        if len(sessions) != 1 or sessions[0]["id"] != handle:
            return Poll("unknown", None)
        listed = sessions[0].get("state")
        state = _POLL_STATES.get(listed) if isinstance(listed, str) else None
        if self._idle_finished(checkout, sessions[0]):
            state = "finished"
        return Poll(
            state or "unknown",
            self._last_activity(checkout, sessions[0].get("sessionId")),
        )

    def _cancel(self, order_id: str, handle: str) -> None:
        _require_valid_input(order_id, handle)
        # Absolute and inside the root by construction: the order id is one safe component.
        checkout = self._root / order_id / CHECKOUT_DIR
        with self._order_lock(order_id):
            for session in self._listed_sessions(order_id, checkout):
                self._run_claude("stop", session["id"])
            self._kill_processes_in(checkout)
            if not all(map(_is_stopped, self._listed_sessions(order_id, checkout))):
                raise RunnerError()

    def _collect(self, order_id: str, handle: str, launch_description: dict) -> Outputs:
        _require_valid_input(order_id, handle)
        args = parse_launch_args(order_id, launch_description)
        order_dir = self._root / order_id
        checkout = order_dir / CHECKOUT_DIR
        # Before the lock, which would otherwise write through a linked root.
        _require_no_symlink(order_dir)
        with self._order_lock(order_id):
            settings_unchanged = _settings_unchanged(
                order_dir / SETTINGS_FILE, self._settings_bytes(order_id)
            )
            if not _is_real_directory(checkout):
                return Outputs(args.branch, None, settings_unchanged)
            self._commit_leftovers(args, checkout)
        return Outputs(args.branch, str(checkout), settings_unchanged)

    def _commit_leftovers(self, args: LaunchArgs, checkout: Path) -> None:
        _require_no_nested_git(checkout)
        # No user or system setting applies to git over a run's files (009 FR-010).
        env = {
            **self._env,
            "GIT_CONFIG_GLOBAL": "/dev/null",
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_ATTR_NOSYSTEM": "1",
            # A promisor remote in the repository's configuration would otherwise run a program.
            "GIT_NO_LAZY_FETCH": "1",
        }
        common_dir = self._git_out(
            "-C", args.repo, "rev-parse", "--path-format=absolute", "--git-common-dir", env=env
        )
        git_dir = _worktree_git_dir(Path(common_dir), checkout)
        located = (f"--git-dir={git_dir}", f"--work-tree={checkout}")
        config_names = self._config_names(*located, env=env)
        # The run's own .gitattributes can select any filter the repository defines. Listed from
        # the run's worktree, so that includes conditional on its branch are read too.
        if any(map(_FILTER_PROGRAM_KEY.fullmatch, config_names.split(b"\0"))):
            raise RunnerError()
        hooks_off = _hooks_off(config_names)

        def git(*argv: str) -> str:
            return self._git_out(*_COMMIT_CONFIG, *hooks_off, *located, *argv, env=env)

        # A detached HEAD makes symbolic-ref fail, which raises as well.
        if git("symbolic-ref", "HEAD") != f"refs/heads/{args.branch}":
            raise RunnerError()
        # Explicit, so that a status.showUntrackedFiles=no setting cannot hide new files.
        if git("status", "--porcelain", "--untracked-files=normal"):
            git("add", "-A")
            git("commit", "--no-verify", "-m", f"{args.branch}: work left by the run")

    def _release(self, order_id: str, handle: str, launch_description: dict) -> None:
        _require_valid_input(order_id, handle)
        args = parse_launch_args(order_id, launch_description)
        checkout = self._root / order_id / CHECKOUT_DIR
        # Before the lock and any command: nothing may act through a planted link (FR-007).
        _require_no_symlink(checkout)
        with self._order_lock(order_id):
            sessions = self._listed_sessions(order_id, checkout)
            # A finished session may still list a process, which `stop` ends (research.md R3).
            if not all(
                s.get("state") in _STOPPED_STATES or self._idle_finished(checkout, s) for s in sessions
            ):
                raise RunnerError()
            for session in sessions:
                self._run_claude("stop", session["id"])
                self._run_claude("rm", session["id"])
            if self._listed_sessions(order_id, checkout):
                raise RunnerError()  # a listed session keeps its checkout
            self._remove_checkout(args.repo, checkout)
            self._untrust_worktree(checkout)

    def _update_claude_json(self, change: Callable[[dict], None]) -> dict:
        """Read-modify-write ``<runner home>/.claude.json`` under the runner-home lock.

        Temp file and rename, so a reader never sees a half-written document; returns the
        document as re-read from disk.
        """
        path = self._runner_home / _CLAUDE_JSON
        with self._runner_home_lock():
            try:
                data = json.loads(path.read_text())
            except FileNotFoundError:
                data = {}
            if not isinstance(data, dict):
                raise RunnerError()
            change(data)
            fd, tmp = tempfile.mkstemp(dir=self._runner_home, prefix=".claude-json-")
            try:
                with os.fdopen(fd, "w") as fh:
                    os.fchmod(fh.fileno(), 0o600)
                    json.dump(data, fh)
                os.replace(tmp, path)
            except BaseException:
                with contextlib.suppress(OSError):
                    os.unlink(tmp)
                raise
            reread = json.loads(path.read_text())
        if not isinstance(reread, dict):
            raise RunnerError()
        return reread

    def _trust_worktree(self, worktree: Path) -> None:
        """Mark ``worktree`` trusted for the runner home's CLI; a flag not found after is an error."""
        key = os.path.realpath(worktree)

        def mark(data: dict) -> None:
            projects = data.get("projects")
            if not isinstance(projects, dict):
                projects = data["projects"] = {}
            entry = projects.get(key)
            if not isinstance(entry, dict):
                entry = projects[key] = {}
            entry["hasTrustDialogAccepted"] = True

        document = self._update_claude_json(mark)
        projects = document.get("projects")
        entry = projects.get(key) if isinstance(projects, dict) else None
        if not (isinstance(entry, dict) and entry.get("hasTrustDialogAccepted") is True):
            raise RunnerError()

    def _untrust_worktree(self, worktree: Path) -> None:
        """Drop the worktree's entry from the runner home's ``.claude.json``, if it has one."""
        key = os.path.realpath(worktree)
        if not (self._runner_home / _CLAUDE_JSON).exists():
            return

        def drop(data: dict) -> None:
            projects = data.get("projects")
            if isinstance(projects, dict):
                projects.pop(key, None)

        self._update_claude_json(drop)

    def _remove_checkout(self, repo: str, checkout: Path) -> None:
        """Remove this one worktree: no ``prune``, which would reach the user's other entries."""
        with self._repo_lock(repo):
            # Again, because the session could still write while it was being stopped.
            _require_no_symlink(checkout)
            if not os.path.lexists(checkout) and not self._is_worktree(repo, checkout):
                return
            hooks_off = _hooks_off(self._config_names("-C", repo))
            self._git_out(
                *hooks_off, "-C", repo, "worktree", "remove", "--force", str(checkout)
            )

    def _is_worktree(self, repo: str, checkout: Path) -> bool:
        listing = self._git_whole("-C", repo, "worktree", "list", "--porcelain", "-z")
        wanted = b"worktree " + os.fsencode(os.path.realpath(checkout))
        return wanted in listing.split(b"\0")

    def _config_names(self, *located: str, env: Mapping[str, str] | None = None) -> bytes:
        """Names (no values) of all the configuration git reads at ``located``; read-only."""
        return self._git_whole(*located, "config", "--list", "--name-only", "-z", env=env)

    def _git_whole(self, *argv: str, env: Mapping[str, str] | None = None) -> bytes:
        """All of git's output as bytes, or a RunnerError when it exceeds the bound.

        Run directly because ``_git_out`` would cut it and alter bytes that are not UTF-8.
        """
        out = run_bounded(
            [
                self._git,
                "-c",
                "core.hooksPath=/dev/null",
                "-c",
                "core.fsmonitor=false",
                *argv,
            ],
            timeout=self._timeouts.git,
            env=self._env if env is None else env,
            max_bytes=_GIT_LISTING_MAX_BYTES + 1,
        )
        if len(out) > _GIT_LISTING_MAX_BYTES:
            raise RunnerError()
        return out

    def _run_claude(self, command: str, session_id: str) -> None:
        # The exit status proves nothing either way: the next listing decides.
        with contextlib.suppress(RunnerError):
            run_bounded(
                [self._claude_exe(), command, session_id],
                timeout=self._timeouts.stop,
                env=self._claude_env,
            )

    def _kill_processes_in(self, checkout: Path) -> None:
        """SIGKILL the user's processes working in ``checkout`` until a scan finds none.

        A process that survives the last try, a scan that fails, or an ancestry that cannot be
        read in full while there is something to kill, raises.
        """
        _require_on_disk_spelling(self._root)
        for attempt in range(_SCAN_TRIES):
            if attempt:
                self._sleep(_SCAN_PAUSE)
            directories = (
                _lsof_directories(self._env)
                if sys.platform == "darwin"
                else _proc_directories()
            )
            _require_no_symlink(checkout)
            spared, lineage_complete = _own_lineage()
            targets = [
                pid
                for pid, directory in directories.items()
                # By path components: "work-old" is not inside "work".
                if pid not in spared and Path(directory).is_relative_to(checkout)
            ]
            if not targets:
                return
            if not lineage_complete:
                raise RunnerError()  # a target could be an ancestor not identified
            for pid in targets:
                # Already gone is fine; anything still there shows in the next scan.
                with contextlib.suppress(OSError):
                    os.kill(pid, signal.SIGKILL)
        raise RunnerError()

    def _idle_finished(self, checkout: Path, session: dict) -> bool:
        """True for a session not labelled over whose turn is: no turn running, and quiet long enough.

        Without a readable transcript nothing shows it is quiet, so it is not finished.
        """
        if session.get("state") not in ("working", "blocked"):
            return False
        # The CLI may end an idle session's process, which then lists neither key.
        if session.get("status") != "idle" and ("status" in session or "pid" in session):
            return False
        session_id = session.get("sessionId")
        last = self._last_activity(checkout, session_id)
        if last is None:
            return False
        newest = last.timestamp()
        beside = self._transcript_dir(checkout) / str(session_id)  # subagent transcripts, if any ran
        try:
            if os.path.lexists(beside):
                for directory, _, files in os.walk(beside, onerror=_raise):
                    for name in files:
                        newest = max(newest, os.lstat(os.path.join(directory, name)).st_mtime)
        except OSError:
            return False  # a file that goes away meanwhile is a sign of activity too
        return time.time() - newest >= _IDLE_FINISHED_SECONDS

    def _transcript_dir(self, checkout: Path) -> Path:
        """Where the CLI keeps the transcripts of sessions started in ``checkout``."""
        return (
            Path(self._claude_env["HOME"])
            / ".claude"
            / "projects"
            / _MANGLED.sub("-", os.path.realpath(checkout))
        )

    def _last_activity(self, checkout: Path, session_id: object) -> datetime | None:
        """Modification time of the session's transcript, or None (research.md R5).

        ``session_id`` is CLI output that becomes a file name, so only a UUID is accepted;
        ``lstat`` keeps a symlink planted at the transcript from being followed.
        """
        if not isinstance(session_id, str) or not _TRANSCRIPT_ID.fullmatch(session_id):
            return None
        try:
            transcript = self._transcript_dir(checkout) / f"{session_id}.jsonl"
            info = os.lstat(transcript)
            if not stat.S_ISREG(info.st_mode):
                return None
            return datetime.fromtimestamp(info.st_mtime, timezone.utc)
        except (KeyError, OSError, OverflowError, ValueError):
            return None
