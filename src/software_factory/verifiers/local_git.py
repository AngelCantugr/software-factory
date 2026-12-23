"""Verifier adapter backed by the local git checkout."""

import fcntl
import os
import shutil
import signal
import stat
import subprocess
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager, suppress
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Literal, NamedTuple

from software_factory import process_identity
from software_factory.errors import FactoryError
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
_ALWAYS_OFF = ("-c", "core.hooksPath=/dev/null", "-c", "core.fsmonitor=false")


class GitReadError(Exception):
    """A git read gave no answer.

    The message carries no path, argument or git output, because none may be raised.
    """


class UnsafeRootError(Exception):
    """The verification root cannot be trusted. The message carries no path."""


class _TreeEntry(NamedTuple):
    mode: bytes
    kind: bytes
    object_id: str
    size: bytes  # "-" for anything but a blob


class LocalGitVerifier:
    """Reads facts from a local repository's commits, never from its working tree.

    Commands run in a throwaway clone under `root`.
    """

    def __init__(
        self,
        root: Path,
        *,
        runner_home: Path,
        read_timeout: float = 30,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        # Absolute because git would resolve a relative clone target against the repository.
        self._root = Path(root).absolute()
        # Sealed verify commands get this as HOME; the adapter's own git calls keep the operator's.
        self._runner_home = str(runner_home)
        self._read_timeout = read_timeout
        self._clock = clock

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
    ) -> list[CommandResult]:
        """Run each argv in a shared clone detached at `head`; see the `Verifier` port."""
        deadline = self._clock() + timedelta(seconds=seconds_left)
        env = _command_environment(self._runner_home)
        with self._throwaway_checkout(repo, head, order_id, token) as checkout:
            return [
                self._run_command(
                    argv, checkout, env, limits.command_seconds, deadline, on_group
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
        """Remove the order's leftover directories and those of orders no run is using.

        A run holds a shared lock on its order's directory, which the kernel drops when the
        process dies, so another process sees a live run and not a crashed one.
        """
        _require_component(order_id)
        with self._private_root() as root_fd:
            # The caller holds this order's claim, so whatever is here was left behind.
            _remove(order_id, root_fd)
            for name in os.listdir(root_fd):
                _remove_if_unused(name, root_fd)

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
    def _throwaway_checkout(
        self, repo: str, head: str, order_id: str, token: str
    ) -> Iterator[Path]:
        """A clone of `repo` at `head` that is removed on the way out.

        A failure to make it raises; a failure to remove it is ignored, so that it cannot
        replace the results or the error that is already on its way to the caller.
        """
        _require_component(order_id)
        _require_component(token)
        checkout = self._root / order_id / token
        with self._private_root() as root_fd:
            order_fd = _lock_new_checkout(root_fd, order_id, token)
            try:
                # A clone, not a worktree: its refs and configuration are not the source's.
                self._run(
                    [*self._hooks_off(repo), "clone", "--quiet", "--shared"]
                    + [
                        "--origin",
                        "origin",
                        "--no-checkout",
                        "--",
                        repo,
                        str(checkout),
                    ],
                    (0,),
                    _CHECKOUT_TIMEOUT_SECONDS,
                )
                self._git(
                    str(checkout),
                    "checkout",
                    "--quiet",
                    "--detach",
                    head,
                    "--",
                    timeout=_CHECKOUT_TIMEOUT_SECONDS,
                )
                # So a command's `git push` has nowhere in the source to go. The clone
                # names the remote itself because `clone.defaultRemoteName` can rename it.
                self._git(str(checkout), "remote", "remove", "origin")
                yield checkout
            finally:
                # Relative to the descriptors: a command may have swapped a parent for a link.
                _remove(token, order_fd)
                # Fails, as wanted, while another run's directory is still in it.
                with suppress(OSError):
                    os.rmdir(order_id, dir_fd=root_fd)
                os.close(order_fd)

    def _run_command(
        self,
        argv: list[str],
        checkout: Path,
        env: dict[str, str],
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
        try:
            # The new session makes the child's pid the id of its group.
            on_group(process.pid, process_identity.start_time(process.pid))
            exit_code = self._wait(process, stop_at)
        finally:
            _kill_group(process)
        duration_ms = int((time.monotonic() - started) * 1000)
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
    ) -> tuple[int, bytes]:
        """Run one git subcommand in `repo` with everything it could be made to run off."""
        return self._run(
            [*self._hooks_off(repo), "--literal-pathspecs", "--no-replace-objects"]
            + ["-C", repo, *argv],
            accepted,
            timeout,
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
        self, argv: list[str], accepted: tuple[int, ...], timeout: float | None = None
    ) -> tuple[int, bytes]:
        env = _git_environment()
        git = shutil.which("git", path=env["PATH"])
        if git is None:
            raise GitReadError("git is not on PATH")
        # `from None`: subprocess errors quote argv, which holds the repository path.
        try:
            done = subprocess.run(
                [git, *argv],
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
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


def _base_environment() -> dict[str, str]:
    """PATH and USER, with the operator's HOME when there is one.

    Relative PATH entries are dropped so a file in a checkout cannot stand in for a program.
    """
    entries = os.environ.get("PATH", "").split(os.pathsep)
    env = {name: os.environ[name] for name in ("HOME", "USER") if name in os.environ}
    env["PATH"] = os.pathsep.join(entry for entry in entries if os.path.isabs(entry))
    return env


def _command_environment(runner_home: str) -> dict[str, str]:
    """The whole environment of a verify command: its HOME is the runner home, not the operator's."""
    return {**_base_environment(), "HOME": runner_home}


def _git_environment() -> dict[str, str]:
    """The whole environment of a git call, which keeps the operator's HOME."""
    return {
        **_base_environment(),
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_CONFIG_NOSYSTEM": "1",
    }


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


def _remove_if_unused(name: str, root_fd: int) -> None:
    """Remove an order's directory unless a run, in any process, holds its lock."""
    # OSError: not a directory, already gone, or locked by a run.
    with suppress(OSError):
        order_fd = os.open(name, DIR_FLAGS, dir_fd=root_fd)
        try:
            fcntl.flock(order_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            _remove(name, root_fd)
        finally:
            os.close(order_fd)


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
