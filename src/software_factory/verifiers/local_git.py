"""Verifier adapter backed by the local git checkout."""

import fcntl
import hashlib
import os
import re
import shutil
import signal
import stat
import subprocess
import tempfile
import time
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Literal, NamedTuple, Protocol

from software_factory import process_identity
from software_factory.errors import FactoryError, ReasonCode
from software_factory.git_hooks import disable_configured_hooks
from software_factory.safe_paths import DIR_FLAGS, open_root
from software_factory.verifier import Change, CommandResult, VerifyLimits

_MAX_READ_BYTES = 1024 * 1024
# A clone and checkout write a whole working tree, so they get longer than a read.
_CHECKOUT_TIMEOUT_SECONDS = 120
# The wait is sliced so that a jump of the wall clock, or a sleep, is noticed.
_WAIT_SLICE_SECONDS = 0.25
# A killed group lasts until its parent has reaped it.
_STOP_WAIT_SECONDS = 5
_STOP_POLL_SECONDS = 0.02
_REGULAR_FILE_MODES = (b"100644", b"100755")
_ALWAYS_OFF = (
    "-c", "core.hooksPath=/dev/null",
    "-c", "core.fsmonitor=false",
    "-c", "core.attributesFile=/dev/null",
)
# Commands run here, outside the data directory and short enough for a unix socket path.
_SCRATCH_PARENT = os.path.realpath("/tmp")
# The files by which a run's processes are found, kept beside the order's runs: `marker-<token>`,
# and the twin that the confinement does not let a command read.
_MARKER_PREFIX = "marker-"
_TWIN_SUFFIX = ".not"
_FILTER_PROGRAMS = (b"clean", b"smudge", b"process")
# The scopes of the settings a repository holds itself, included files among them.
_REPOSITORY_SCOPES = (b"local", b"worktree")
_OBJECT_ID_LINE = re.compile(rb"[0-9a-f]{40}(?:[0-9a-f]{24})?")


class GitReadError(Exception):
    """A git read gave no answer.

    The message carries no path, argument or git output, because none may be raised.
    """


class UnsafeRootError(Exception):
    """The verification root cannot be trusted. The message carries no path."""


class Confinement(Protocol):
    """What `software_factory.confinement` provides; the adapter's only way to start a command."""

    def self_test(self) -> None: ...

    def build_argv(
        self, argv: list[str], *, work, vhome, vtmp, marker, toolchain_dirs=(), denied=()
    ) -> list[str]: ...

    def environment(self, *, vhome, vtmp) -> dict[str, str]: ...

    def sweep(self, marker) -> None: ...


@dataclass
class _Run:
    """One `run_commands` call: its marker, and whether a command may still have processes."""

    marker: Path
    unswept: bool = False


class _TreeEntry(NamedTuple):
    mode: bytes
    kind: bytes
    object_id: str
    size: bytes  # "-" for anything but a blob


class LocalGitVerifier:
    """Reads facts from a local repository's commits, never from its working tree.

    Each command runs confined, in a new repository of its own outside `root`.
    """

    def __init__(
        self,
        root: Path,
        *,
        runner_home: Path,
        confinement: Confinement,
        read_timeout: float = 30,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        denied: Sequence[str | os.PathLike[str]] = (),
    ) -> None:
        # Absolute because a confined command is given paths under it.
        self._root = Path(root).absolute()
        # Still part of the constructor's contract; 009 FR-011 gives commands a HOME of their own.
        del runner_home
        self._confinement = confinement
        self._read_timeout = read_timeout
        self._clock = clock
        # What no command may read, whatever else is allowed: the factory's own directories.
        self._denied = tuple(denied)

    def uses_git_filter(self, repo: str, base: str | None) -> bool:
        """See the `Verifier` port. The operator's own settings are never looked at."""
        if not os.path.isdir(repo):
            return False
        status, said = self._run(
            [*_ALWAYS_OFF, "-C", repo, "rev-parse", "--git-dir"], (0, 128), stderr=subprocess.STDOUT
        )
        if status != 0:
            # git exits 128 for a repository it cannot read too; only finding none means no filter.
            found_none = b"fatal: not a git repository (" in said
            if found_none and not os.path.lexists(os.path.join(repo, ".git")):
                return False
            raise GitReadError("git cannot read the repository")
        return self._configures_filter(repo) or (
            base is not None and self._attributes_name_filter(repo, base)
        )

    def _configures_filter(self, repo: str) -> bool:
        _, listing = self._run(
            [*_ALWAYS_OFF, "-C", repo, "config", "--list", "--show-scope", "--name-only", "-z"],
            (0,),
        )
        fields = listing.split(b"\0")[:-1]
        return any(
            scope in _REPOSITORY_SCOPES
            and name.startswith(b"filter.")
            and name.rpartition(b".")[2] in _FILTER_PROGRAMS
            for scope, name in zip(fields[::2], fields[1::2], strict=True)
        )

    def _attributes_name_filter(self, repo: str, base: str) -> bool:
        """Whether a `.gitattributes` anywhere in the tree of `base` sets `filter=<name>`."""
        if not _OBJECT_ID_LINE.fullmatch(os.fsencode(base).lower()):
            return False
        status, _ = self._git(repo, "cat-file", "-e", f"{base}^{{commit}}", accepted=(0, 1, 128))
        if status != 0:
            return False
        listing = self._read(
            repo, "ls-tree", "-r", "-z", "--long", "--full-tree", "--end-of-options", base
        )
        for record in listing.split(b"\0")[:-1]:
            facts, _, path = record.partition(b"\t")
            mode, kind, object_id, size = facts.split()
            # Any letter case: git reads ".GitAttributes" too on a case-insensitive disk.
            if path.rpartition(b"/")[2].lower() != b".gitattributes":
                continue
            if not _is_regular_file(_TreeEntry(mode, kind, "", size)):
                continue
            if int(size) > _MAX_READ_BYTES:
                raise GitReadError("an attributes file is over the read limit")
            content = self._read(repo, "cat-file", "blob", object_id.decode("ascii"))
            if any(_names_filter(line) for line in content.splitlines()):
                return True
        return False

    def head(self, repo: str, branch: str) -> str | None:
        """40-hex tip of refs/heads/<branch>, or None if it does not resolve."""
        # for-each-ref, not rev-parse: rev-parse would read "main~1" as an expression.
        ref = f"refs/heads/{branch}"
        listing = self._read(
            repo, "for-each-ref", "--format=%(refname)%00%(objectname)", ref
        )
        wanted = os.fsencode(ref)
        for line in listing.splitlines():
            name, _, object_id = line.partition(b"\0")
            # The pattern also matches refs below it and globs, so compare exactly.
            if name == wanted:
                return object_id.decode("ascii")
        return None

    def is_ancestor(self, repo: str, base: str, head: str) -> bool:
        status, _ = self._git(
            repo,
            "merge-base",
            "--is-ancestor",
            "--end-of-options",
            base,
            head,
            accepted=(0, 1),
        )
        return status == 0

    def count_commits(self, repo: str, base: str, head: str) -> int:
        return int(
            self._read(
                repo, "rev-list", "--count", "--end-of-options", f"{base}..{head}"
            )
        )

    def changes(self, repo: str, base: str, head: str) -> list[Change]:
        """One entry per path that differs between the two trees; see the `Verifier` port."""
        listing = self._read(
            repo,
            "diff-tree",
            "-r",
            "-z",
            "--no-renames",
            "--full-index",
            "--ignore-submodules=none",
            "--no-ext-diff",
            "--no-textconv",
            "--end-of-options",
            base,
            head,
        )
        # A record is ":<modes> <ids> <status>" and then the path, each ended by a NUL.
        fields = listing.split(b"\0")[:-1]
        changes = []
        for facts, path in zip(fields[::2], fields[1::2], strict=True):
            base_mode, head_mode = facts.removeprefix(b":").split()[:2]
            changes.append(
                Change(
                    # A name need not be UTF-8, and dropping or replacing bytes would hide it.
                    path.decode("utf-8", "surrogateescape"),
                    base_mode.decode("ascii"),
                    head_mode.decode("ascii"),
                )
            )
        return changes

    def tree_paths(self, repo: str, rev: str) -> list[str]:
        """Every path in the tree of `rev`; see the `Verifier` port."""
        listing = self._read(
            repo, "ls-tree", "-r", "-z", "--name-only", "--full-tree", "--end-of-options", rev
        )
        return [
            path.decode("utf-8", "surrogateescape")
            for path in listing.split(b"\0")[:-1]
        ]

    def file_kind(
        self, repo: str, head: str, path: str
    ) -> Literal["file", "absent", "unsafe"]:
        return self._look_up(repo, head, path)[0]

    def file_size(self, repo: str, head: str, path: str) -> int:
        return int(self._file_entry(repo, head, path).size)

    def read_file(self, repo: str, head: str, path: str) -> str:
        """Text of a regular file at head, at most 1 MiB, else raises."""
        entry = self._file_entry(repo, head, path)
        if int(entry.size) > _MAX_READ_BYTES:
            raise GitReadError("file is over the read limit")
        content = self._read(repo, "cat-file", "blob", entry.object_id)
        try:
            return content.decode("utf-8")
        except (
            UnicodeDecodeError
        ):  # it holds the file's bytes, which must not be raised
            raise GitReadError("file is not UTF-8 text") from None

    def run_commands(
        self,
        repo: str,
        head: str,
        order_id: str,
        token: str,
        argvs: list[list[str]],
        limits: VerifyLimits,
        seconds_left: float,
        on_group: Callable[[int, int | str | None], None],
        toolchain_dirs: Sequence[str] = (),
    ) -> list[CommandResult]:
        """Run each argv in its own repository detached at `head`; see the `Verifier` port."""
        deadline = self._clock() + timedelta(seconds=seconds_left)
        self._confinement.self_test()
        with self._order_run(order_id, token) as run:
            return [
                self._run_confined(
                    argv, repo, head, order_id, run, limits.command_seconds, deadline, on_group,
                    toolchain_dirs,
                )
                for argv in argvs
            ]

    def holder_alive(self, pid: int, started_at: int | str | None) -> bool:
        """False only when no process has this pid and start time; see the `Verifier` port."""
        try:
            os.kill(pid, 0)  # signal 0 delivers nothing
        except ProcessLookupError:
            return False
        except PermissionError:
            pass  # exists but is not ours to signal
        current = process_identity.start_time(pid)
        return started_at is None or current is None or current == started_at

    def stop_group(self, pgid: int, started_at: int | str | None) -> bool:
        """Kill the group if its leader still has this start time; True once no group is left."""
        # 0 is the caller's own group and 1 means every process to killpg.
        if pgid <= 1 or pgid == os.getpgrp():
            return False
        if not _group_exists(pgid):
            return True
        if started_at is None or process_identity.start_time(pgid) != started_at:
            return False
        _signal_group(pgid)
        give_up_at = time.monotonic() + _STOP_WAIT_SECONDS
        while _group_exists(pgid):
            if time.monotonic() >= give_up_at:
                return False
            time.sleep(_STOP_POLL_SECONDS)
        return True

    def clean(self, order_id: str) -> None:
        """Kill and remove the order's leftovers and those of orders no run is using.

        A run holds a shared lock on its order's directory, which the kernel drops when the
        process dies, so another process sees a live run and not a crashed one.
        """
        _require_component(order_id)
        with self._private_root() as root_fd:
            # The caller holds this order's claim, so whatever is here was left behind.
            self._discard_order(order_id, root_fd)
            for name in os.listdir(root_fd):
                self._discard_if_unused(name, root_fd)

    def _discard_order(self, order_id: str, root_fd: int) -> None:
        """Sweep the processes of an earlier run, then remove what it left on disk.

        A sweep that fails raises and keeps the order's marker, so that it can be tried again.
        """
        markers = self._left_markers(order_id, root_fd)
        if markers:
            # Inside another sandbox a sweep would find nothing and pass for clean.
            self._confinement.self_test()
            for marker in markers:
                self._sweep(marker)
        _remove_scratch(self._scratch_prefix(order_id))
        _remove(order_id, root_fd)

    def _left_markers(self, order_id: str, root_fd: int) -> list[Path]:
        """The markers that earlier runs of the order left behind."""
        try:
            info = os.stat(order_id, dir_fd=root_fd, follow_symlinks=False)
        except FileNotFoundError:
            return []
        if not stat.S_ISDIR(info.st_mode):
            return []
        order_fd = os.open(order_id, DIR_FLAGS, dir_fd=root_fd)
        try:
            names = os.listdir(order_fd)
        finally:
            os.close(order_fd)
        return [
            self._root / order_id / name
            for name in names
            if name.startswith(_MARKER_PREFIX) and not name.endswith(_TWIN_SUFFIX)
        ]

    def _discard_if_unused(self, name: str, root_fd: int) -> None:
        """Discard an order's leftovers unless a run, in any process, holds its lock."""
        # OSError: not a directory, already gone, or locked by a run. FactoryError: its processes
        # cannot be swept now, which is no reason to fail the caller's own order.
        with suppress(OSError, FactoryError):
            order_fd = os.open(name, DIR_FLAGS, dir_fd=root_fd)
            try:
                fcntl.flock(order_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                self._discard_order(name, root_fd)
            finally:
                os.close(order_fd)

    def _sweep(self, marker: Path) -> None:
        try:
            self._confinement.sweep(marker)
        except OSError:  # the processes cannot be listed, so none can be said to be gone
            raise FactoryError(ReasonCode.PROCESSES_LEFT) from None

    def _scratch_prefix(self, order_id: str) -> str:
        """The start of the names of an order's command directories, for finding leftovers."""
        key = os.fsencode(os.path.realpath(self._root)) + b"\0" + os.fsencode(order_id)
        return f"sf-{hashlib.sha256(key).hexdigest()[:10]}-"

    @contextmanager
    def _private_root(self) -> Iterator[int]:
        """A descriptor of the root, which is created if missing and refused if not private."""
        try:
            root_fd = open_root(str(self._root))
        except (FactoryError, OSError):
            raise UnsafeRootError("verification root cannot be opened") from None
        try:
            info = os.fstat(root_fd)
            if info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o700:
                raise UnsafeRootError("verification root is not private")
            # Commands can plant links, so removal must not be one that can be redirected.
            if not shutil.rmtree.avoids_symlink_attacks:
                raise UnsafeRootError("leftovers cannot be removed safely here")
            yield root_fd
        finally:
            os.close(root_fd)

    @contextmanager
    def _order_run(self, order_id: str, token: str) -> Iterator[_Run]:
        """The order's locked directory and this run's marker files, removed on the way out.

        A failure to remove them is ignored, so that it cannot replace the results or the error
        that is already on its way to the caller.
        """
        _require_component(order_id)
        _require_component(token)
        with self._private_root() as root_fd:
            order_fd = _lock_new_checkout(root_fd, order_id, token)
            marker = f"{_MARKER_PREFIX}{token}"
            names = (marker, f"{marker}{_TWIN_SUFFIX}")
            run = _Run(self._root / order_id / marker)
            try:
                for name in names:
                    os.close(os.open(name, os.O_WRONLY | os.O_CREAT, 0o600, dir_fd=order_fd))
                yield run
            finally:
                # Relative to the descriptor, so another run's files are never the ones removed.
                _remove(token, order_fd)
                # With processes perhaps still there, the marker is what a later sweep needs.
                if not run.unswept:
                    for name in names:
                        _remove(name, order_fd)
                # Fails, as wanted, while another run's files are still in it.
                with suppress(OSError):
                    os.rmdir(order_id, dir_fd=root_fd)
                os.close(order_fd)

    @contextmanager
    def _command_directory(self, order_id: str) -> Iterator[Path]:
        """A new private directory for one command, removed on the way out."""
        scratch = Path(
            tempfile.mkdtemp(prefix=self._scratch_prefix(order_id), dir=_SCRATCH_PARENT)
        )
        try:
            yield scratch
        finally:
            _remove_scratch(scratch.name)

    def _check_out(self, repo: str, head: str, work: Path, pack: Path) -> None:
        """A new repository in `work` holding what `head` reaches and nothing else, at `head`.

        `head` descends from the base commit, so these are also the objects of the base.
        """
        self._run(
            [*_ALWAYS_OFF, "init", "--quiet", "--template=", "--", str(work)],
            (0,),
            _CHECKOUT_TIMEOUT_SECONDS,
        )
        # Before the objects arrive: index-pack must know where the history is cut.
        shallow = self._shallow_list(repo)
        if shallow is not None:
            (work / ".git" / "shallow").write_bytes(shallow)
        with pack.open("xb") as packed:
            self._git(
                repo,
                "pack-objects",
                "--revs",
                "--stdout",
                "--quiet",
                timeout=_CHECKOUT_TIMEOUT_SECONDS,
                stdin=f"{head}\n".encode(),
                stdout=packed,
            )
        with pack.open("rb") as packed:
            # --strict: a corrupt or incomplete source must fail here, not under a command.
            self._git(
                str(work),
                "index-pack",
                "--strict",
                "--stdin",
                timeout=_CHECKOUT_TIMEOUT_SECONDS,
                stdin=packed,
            )
        pack.unlink()
        self._git(
            str(work),
            "checkout",
            "--quiet",
            "--detach",
            head,
            "--",
            timeout=_CHECKOUT_TIMEOUT_SECONDS,
        )

    def _shallow_list(self, repo: str) -> bytes | None:
        """The source's list of the commits where its history is cut, or None if it has all of it.

        A command can read its copy, so a link to another file is refused and so is any content
        but object ids.
        """
        # Not `--git-path shallow`: git would answer with the target of a link.
        git_dir = self._read(repo, "rev-parse", "--path-format=absolute", "--git-common-dir")
        path = os.path.join(git_dir.removesuffix(b"\n"), b"shallow")
        try:
            # O_NONBLOCK: opening a FIFO must not wait for a writer.
            shallow_fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        except FileNotFoundError:
            return None
        except OSError:
            raise GitReadError("the shallow list cannot be opened") from None
        try:
            if not stat.S_ISREG(os.fstat(shallow_fd).st_mode):
                raise GitReadError("the shallow list is not a regular file")
            with os.fdopen(shallow_fd, "rb", closefd=False) as shallow:
                content = shallow.read(_MAX_READ_BYTES + 1)
        finally:
            os.close(shallow_fd)
        if len(content) > _MAX_READ_BYTES:
            raise GitReadError("the shallow list is over the read limit")
        if not all(_OBJECT_ID_LINE.fullmatch(line) for line in content.splitlines()):
            raise GitReadError("the shallow list holds more than object ids")
        return content

    def _run_confined(
        self,
        argv: list[str],
        repo: str,
        head: str,
        order_id: str,
        run: _Run,
        command_seconds: float,
        deadline: datetime,
        on_group: Callable[[int, int | str | None], None],
        toolchain_dirs: Sequence[str],
    ) -> CommandResult:
        with self._command_directory(order_id) as scratch:
            work, home, tmp = scratch / "work", scratch / "home", scratch / "tmp"
            for directory in (work, home, tmp):
                directory.mkdir(mode=0o700)
            self._check_out(repo, head, work, scratch / "pack")
            env = {
                **self._confinement.environment(vhome=home, vtmp=tmp),
                # A relative entry would let a file in the checkout stand in for a program.
                "PATH": _search_path(),
            }
            # Asked here: the wrapper would report a missing program as an exit code of its own.
            if not _is_program(argv[0], work, env["PATH"]):
                return CommandResult("not_started", None, 0)
            options = {"toolchain_dirs": toolchain_dirs, "denied": self._denied}
            confined = self._confinement.build_argv(
                argv,
                work=work,
                vhome=home,
                vtmp=tmp,
                marker=run.marker,
                **{name: value for name, value in options.items() if value},
            )
            return self._run_command(
                confined, work, env, run, command_seconds, deadline, on_group
            )

    def _run_command(
        self,
        argv: list[str],
        checkout: Path,
        env: dict[str, str],
        run: _Run,
        command_seconds: float,
        deadline: datetime,
        on_group: Callable[[int, int | str | None], None],
    ) -> CommandResult:
        now = self._clock()
        if now >= deadline:
            return CommandResult("timed_out", None, 0)
        stop_at = min(now + timedelta(seconds=command_seconds), deadline)
        started = time.monotonic()
        try:
            process = subprocess.Popen(
                argv,
                cwd=checkout,
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
                shell=False,
            )
        # Not only a missing program: also no shebang, a file used as a directory, a NUL byte.
        except (OSError, ValueError):
            return CommandResult("not_started", None, 0)
        run.unswept = True
        try:
            # The new session makes the child's pid the id of its group.
            on_group(process.pid, process_identity.start_time(process.pid))
            exit_code = self._wait(process, stop_at)
            duration_ms = int((time.monotonic() - started) * 1000)
        finally:
            _kill_group(process)
            # Whatever left the group must be gone before the next command and before a verdict.
            self._sweep(run.marker)
            run.unswept = False
        state = "timed_out" if exit_code is None else "ran"
        return CommandResult(state, exit_code, duration_ms)

    def _wait(self, process: subprocess.Popen, stop_at: datetime) -> int | None:
        """The exit code, or None if the wall clock reached `stop_at` first."""
        while (remaining := (stop_at - self._clock()).total_seconds()) > 0:
            with suppress(subprocess.TimeoutExpired):
                return process.wait(timeout=min(_WAIT_SLICE_SECONDS, remaining))
        return None

    def _file_entry(self, repo: str, head: str, path: str) -> _TreeEntry:
        entry = self._look_up(repo, head, path)[1]
        if entry is None:
            raise GitReadError("not a regular file")
        return entry

    def _look_up(
        self, repo: str, head: str, path: str
    ) -> tuple[Literal["file", "absent", "unsafe"], _TreeEntry | None]:
        """What `path` is in the commit's tree, with its entry when it is a regular file."""
        if (
            not path
            or "\0" in path
            or "\\" in path
            or path.startswith("/")
            or ".." in path.split("/")
        ):
            return "unsafe", None
        entries = self._tree_entries(repo, head, path)
        if not entries:
            return "absent", None
        # A different name means git expanded the path, as "docs/" lists a directory.
        entry = entries.get(os.fsencode(path))
        if entry is None or not _is_regular_file(entry):
            return "unsafe", None
        return "file", entry

    def _tree_entries(self, repo: str, head: str, path: str) -> dict[bytes, _TreeEntry]:
        listing = self._read(
            repo,
            "ls-tree",
            "-z",
            "--long",
            "--full-tree",
            "--end-of-options",
            head,
            path,
        )
        entries = {}
        for record in listing.split(b"\0")[:-1]:
            facts, _, name = record.partition(b"\t")
            mode, kind, object_id, size = facts.split()
            entries[name] = _TreeEntry(mode, kind, object_id.decode("ascii"), size)
        return entries

    def _read(self, repo: str, *argv: str) -> bytes:
        return self._git(repo, *argv)[1]

    def _git(
        self,
        repo: str,
        *argv: str,
        accepted: tuple[int, ...] = (0,),
        timeout: float | None = None,
        stdin=None,
        stdout=None,
    ) -> tuple[int, bytes]:
        """Run one git subcommand in `repo` with everything it could be made to run off."""
        return self._run(
            [*self._hooks_off(repo), "--literal-pathspecs", "--no-replace-objects"]
            + ["-C", repo, *argv],
            accepted,
            timeout,
            stdin,
            stdout,
        )

    def _hooks_off(self, repo: str) -> list[str]:
        """Options that disable hooks, including those defined in configuration.

        core.hooksPath does not reach a `hook.<name>.command`, so each name is read and
        disabled. Read on every call because the configuration can change between calls.
        """
        _, names = self._run(
            [*_ALWAYS_OFF, "-C", repo, "config", "--list", "--name-only", "-z"], (0,)
        )
        disabled = disable_configured_hooks(names)
        if disabled is None:
            raise GitReadError("a configured hook cannot be disabled")
        return [*_ALWAYS_OFF, *disabled]

    def _run(
        self,
        argv: list[str],
        accepted: tuple[int, ...],
        timeout: float | None = None,
        stdin: bytes | object | None = None,
        stdout: object | None = None,
        stderr: int = subprocess.DEVNULL,
    ) -> tuple[int, bytes]:
        """Run git. `stdin` is bytes or an open file; `stdout` a file to write to, else captured.

        `stderr=subprocess.STDOUT` captures what git said along with its output.
        """
        env = _git_environment()
        git = shutil.which("git", path=env["PATH"])
        if git is None:
            raise GitReadError("git is not on PATH")
        # `from None`: subprocess errors quote argv, which holds the repository path.
        try:
            done = subprocess.run(
                [git, *argv],
                env=env,
                **(
                    {"input": stdin}
                    if isinstance(stdin, bytes)
                    else {"stdin": subprocess.DEVNULL if stdin is None else stdin}
                ),
                stdout=subprocess.PIPE if stdout is None else stdout,
                stderr=stderr,
                timeout=self._read_timeout if timeout is None else timeout,
                check=False,
            )
        except subprocess.TimeoutExpired:
            raise GitReadError("git timed out") from None
        except (OSError, ValueError):
            raise GitReadError("git could not be started") from None
        if done.returncode not in accepted:
            raise GitReadError("git failed")
        return done.returncode, done.stdout


def _names_filter(line: bytes) -> bool:
    """Whether an attributes line gives a pattern, or a macro, a named filter."""
    fields = line.split()
    if not fields or fields[0].startswith(b"#"):
        return False
    return any(field.startswith(b"filter=") for field in fields[1:])


def _search_path() -> str:
    """PATH without its relative entries, so a file in a checkout cannot stand in for a program."""
    entries = os.environ.get("PATH", "").split(os.pathsep)
    return os.pathsep.join(entry for entry in entries if os.path.isabs(entry))


def _git_environment() -> dict[str, str]:
    """The whole environment of a git call, which takes no user or system setting."""
    env = {name: os.environ[name] for name in ("HOME", "USER") if name in os.environ}
    return {
        **env,
        "PATH": _search_path(),
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": "/dev/null",
        "GIT_ATTR_NOSYSTEM": "1",
        # A promisor remote in the source's configuration would otherwise run a program.
        "GIT_NO_LAZY_FETCH": "1",
    }


def _is_program(name: str, work: Path, search_path: str) -> bool:
    """Whether `name` names an executable file, looked up as the command's own start would."""
    if os.sep not in name:
        return shutil.which(name, path=search_path) is not None
    path = os.path.join(work, name)
    return os.path.isfile(path) and os.access(path, os.X_OK)


def _kill_group(process: subprocess.Popen) -> None:
    """Kill the command and whatever it left in its group, then reap it."""
    _signal_group(process.pid)
    process.wait()


def _signal_group(pgid: int) -> None:
    # macOS reports PermissionError, not ProcessLookupError, for a group of only zombies.
    with suppress(ProcessLookupError, PermissionError):
        os.killpg(pgid, signal.SIGKILL)


def _group_exists(pgid: int) -> bool:
    try:
        os.killpg(pgid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        pass  # only zombies are left, or it is not ours
    return True


def _require_component(name: str) -> None:
    """Refuse a name that could lead out of the directory it is looked up in."""
    if name in ("", ".", "..") or "/" in name:
        raise ValueError("not a single path component")


def _lock_new_checkout(root_fd: int, order_id: str, token: str) -> int:
    """Make `<order_id>/<token>` and return the order directory, held with a shared lock."""
    while True:
        with suppress(FileExistsError):
            os.mkdir(order_id, 0o700, dir_fd=root_fd)
        try:
            order_fd = os.open(order_id, DIR_FLAGS, dir_fd=root_fd)
        except FileNotFoundError:
            continue
        try:
            fcntl.flock(order_fd, fcntl.LOCK_SH)
            os.mkdir(token, 0o700, dir_fd=order_fd)
            return order_fd
        except FileNotFoundError:  # a sweep removed the directory before it was locked
            os.close(order_fd)
        except BaseException:
            os.close(order_fd)
            raise


def _remove_scratch(prefix: str) -> None:
    """Remove this user's command directories whose names start with `prefix`."""
    parent_fd = os.open(_SCRATCH_PARENT, DIR_FLAGS)
    try:
        for name in os.listdir(parent_fd):
            if name.startswith(prefix):
                with suppress(OSError):  # gone since the listing
                    info = os.stat(name, dir_fd=parent_fd, follow_symlinks=False)
                    if info.st_uid == os.getuid():
                        _remove(name, parent_fd)
    finally:
        os.close(parent_fd)


def _remove(name: str, dir_fd: int) -> None:
    """Remove `name` in `dir_fd` without following a link; what cannot be removed stays."""
    # RecursionError: a command can leave a tree deeper than the walk can go.
    with suppress(OSError, RecursionError):
        if stat.S_ISDIR(os.stat(name, dir_fd=dir_fd, follow_symlinks=False).st_mode):
            shutil.rmtree(name, ignore_errors=True, dir_fd=dir_fd)
        else:
            os.unlink(name, dir_fd=dir_fd)


def _is_regular_file(entry: _TreeEntry) -> bool:
    return entry.kind == b"blob" and entry.mode in _REGULAR_FILE_MODES
