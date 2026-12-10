"""Verifier adapter backed by the local git checkout."""

import os
import shutil
import subprocess
from pathlib import Path
from typing import Literal, NamedTuple

from software_factory.git_hooks import disable_configured_hooks

_MAX_READ_BYTES = 1024 * 1024
_REGULAR_FILE_MODES = (b"100644", b"100755")
_ALWAYS_OFF = ("-c", "core.hooksPath=/dev/null", "-c", "core.fsmonitor=false")


class GitReadError(Exception):
    """A git read gave no answer.

    The message carries no path, argument or git output, because none may be raised.
    """


class _TreeEntry(NamedTuple):
    mode: bytes
    kind: bytes
    object_id: str
    size: bytes  # "-" for anything but a blob


class LocalGitVerifier:
    """Reads facts from a local repository's commits, never from its working tree."""

    def __init__(self, root: Path, read_timeout: float = 30) -> None:
        self._root = Path(root)
        self._read_timeout = read_timeout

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
        self, repo: str, *argv: str, accepted: tuple[int, ...] = (0,)
    ) -> tuple[int, bytes]:
        """Run one git subcommand in `repo` with everything it could be made to run off."""
        return self._run(
            [*self._hooks_off(repo), "--literal-pathspecs", "--no-replace-objects"]
            + ["-C", repo, *argv],
            accepted,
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

    def _run(self, argv: list[str], accepted: tuple[int, ...]) -> tuple[int, bytes]:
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
                timeout=self._read_timeout,
                check=False,
            )
        except subprocess.TimeoutExpired:
            raise GitReadError("git timed out") from None
        except (OSError, ValueError):
            raise GitReadError("git could not be started") from None
        if done.returncode not in accepted:
            raise GitReadError("git failed")
        return done.returncode, done.stdout


def _git_environment() -> dict[str, str]:
    """The whole environment of a git call; nothing else is inherited.

    Relative PATH entries are dropped so a file in a checkout cannot stand in for a program.
    """
    entries = os.environ.get("PATH", "").split(os.pathsep)
    env = {name: os.environ[name] for name in ("HOME", "USER") if name in os.environ}
    env["PATH"] = os.pathsep.join(entry for entry in entries if os.path.isabs(entry))
    env["GIT_TERMINAL_PROMPT"] = "0"
    env["GIT_CONFIG_NOSYSTEM"] = "1"
    return env


def _is_regular_file(entry: _TreeEntry) -> bool:
    return entry.kind == b"blob" and entry.mode in _REGULAR_FILE_MODES
