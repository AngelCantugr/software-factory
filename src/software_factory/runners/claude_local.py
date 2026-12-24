"""Claude-local runner: launch of a background Claude Code session (FR-004 to FR-007).

Launch path: argument validation before any side effect, private worktree layout,
refusal of a non-git repository or an absent base commit, idempotent reuse of a listed
session, ``claude --bg`` start, the returned handle, the receipt and symlink refusal.
A failure that precedes any start of the CLI removes the worktree and branch the launch
created; a failure after the CLI was invoked keeps the checkout.
"""

import contextlib
import fcntl
import hashlib
import json
import os
import re
import shutil
import stat
import tempfile
import time
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path

from software_factory import config
from software_factory import runner_home as runner_home_checks
from software_factory.confinement import credential_locations
from software_factory.runner import RunnerRefused
from software_factory.runners._proc import RunnerError, run_bounded
from software_factory.runners.claude_local_args import (
    CHECKOUT_DIR,
    SESSION_ID,
    SETTINGS_FILE,
    LaunchArgs,
    build_env,
    build_launch_env,
    build_runner_env,
    is_safe_order_id,
    parse_launch_args,
    settings_bytes,
)
from software_factory.runners.claude_local_control import ClaudeLocalControl
from software_factory.safe_paths import open_root

RUNNER_ID = "claude@local"
_HANDLE = re.compile(r"backgrounded · ([0-9a-f]{8}) · ")
_LISTING_MAX_BYTES = 1024 * 1024
_LOOKUP_TRIES = 3
_LOOKUP_PAUSE = 1
_LOCK_PAUSE = 0.05


@dataclass(frozen=True)
class Timeouts:
    """Per-call bounds in seconds (R6)."""

    git: float = 20.0
    start: float = 60.0
    stop: float = 30.0
    # Longer than one launch, or several queued cancels, can hold a lock.
    lock: float = 300.0


DEFAULT_TIMEOUTS = Timeouts()


class ClaudeLocalRunner(ClaudeLocalControl):
    """Starts one ``claude --bg`` session per order in its own git worktree."""

    RUNNER_ID = RUNNER_ID

    def __init__(
        self,
        *,
        runner_home: str | os.PathLike[str],
        artefact_root: str | os.PathLike[str],
        root: str | os.PathLike[str] | None = None,
        claude: str = "claude",
        git: str = "git",
        env: Mapping[str, str] | None = None,
        sleep: Callable[[float], None] = time.sleep,
        timeouts: Timeouts = DEFAULT_TIMEOUTS,
    ) -> None:
        if root is None:
            root = os.environ.get("SF_RUNNER_ROOT") or (
                Path.home() / ".software-factory" / "runners"
            )
        self._root = Path(os.path.abspath(root))
        self._runner_home = Path(runner_home)
        self._artefact_root = Path(artefact_root)
        self._data_dir = config.data_dir(os.environ)
        self._claude = claude
        self._git = git
        self._env = build_env(os.environ if env is None else env)
        self._claude_env = build_runner_env(self._env, str(self._runner_home))
        self._sleep = sleep
        self._timeouts = timeouts

    def launch(self, order_id: str, launch_description: dict) -> str:
        """Start the session; every failure is one argument-less RunnerError (FR-009)."""
        failed = False
        try:
            return self._launch(order_id, launch_description)
        except RunnerRefused:
            raise
        except Exception:  # noqa: BLE001 - no OS or runner text may escape (FR-009)
            failed = True
        assert failed
        raise RunnerError()

    def _launch(self, order_id: str, launch_description: dict) -> str:
        # The refusals come first: nothing may start, and no git call may run, before them.
        refusal = runner_home_checks.check(self._runner_home)
        if refusal is None:
            refusal = runner_home_checks.check_credentials(self._runner_home)
        if refusal is not None:
            raise RunnerRefused(str(refusal.code))
        args = parse_launch_args(order_id, launch_description)
        order_dir = self._root / order_id
        worktree = order_dir / CHECKOUT_DIR
        if self._is_inside(self._root, args.repo) or self._is_inside(
            self._root, self._checkout_root(args.repo)
        ):
            raise RunnerError()
        os.close(open_root(str(self._root)))  # O_NOFOLLOW walk of every component (R4b)
        self._ensure_private_dir(self._root)
        self._ensure_private_dir(order_dir)
        with self._order_lock(order_id):
            return self._launch_locked(args, order_id, order_dir, worktree)

    def _checkout_root(self, repo: str) -> str:
        """Top level of the source checkout (``repo`` itself for a bare repository)."""
        try:
            top = self._git_out("-C", repo, "rev-parse", "--show-toplevel")
        except RunnerError:
            return repo
        return top or repo

    @staticmethod
    def _is_inside(path: Path, repo: str) -> bool:
        """True if ``path`` (resolved through any existing prefix) lies within ``repo``."""
        real_repo = Path(os.path.realpath(repo))
        real_path = Path(os.path.realpath(path))
        return real_path == real_repo or real_repo in real_path.parents

    def _launch_locked(
        self, args: LaunchArgs, order_id: str, order_dir: Path, worktree: Path
    ) -> str:
        listed = self._listed_sessions(order_id, worktree)
        if len(listed) > 1:
            raise RunnerError()
        if listed:
            return listed[0]["id"]
        if (order_dir / "receipt.json").exists():
            raise RunnerError()
        created = not os.path.lexists(worktree)
        if created:
            self._create_worktree(args, worktree)
        else:
            self._require_matching_checkout(args, worktree)
        if not self._cli_startable():
            # The CLI was never invoked: remove only what this launch created.
            if created:
                self._remove_worktree(args, worktree)
            raise RunnerError()
        try:
            settings = self._write_settings(order_id, order_dir)
            self._trust_worktree(worktree)
        except Exception:  # noqa: BLE001 - nothing was started: undo, then fail bare
            if created:
                self._remove_worktree(args, worktree)
            raise RunnerError() from None
        handle = self._start(args, order_id, worktree, settings)
        self._write_receipt(order_dir, order_id, handle, args.base_sha)
        return handle

    def lookup(self, order_id: str) -> str | None:
        """Handle of the one listed session for the order, else None (FR-008).

        Reads only. A failed, invalid or ambiguous listing is one argument-less RunnerError.
        """
        failed = False
        try:
            return self._lookup(order_id)
        except Exception:  # noqa: BLE001 - no OS or runner text may escape (FR-009)
            failed = True
        assert failed
        raise RunnerError()

    def _lookup(self, order_id: str) -> str | None:
        if not is_safe_order_id(order_id):
            raise RunnerError()
        order_dir = self._root / order_id
        worktree = order_dir / CHECKOUT_DIR
        # Only an order that was started (receipt and checkout) can be slow to show up.
        tries = (
            _LOOKUP_TRIES
            if (order_dir / "receipt.json").exists() and os.path.lexists(worktree)
            else 1
        )
        for attempt in range(tries):
            if attempt:
                self._sleep(_LOOKUP_PAUSE)
            listed = self._listed_sessions(order_id, worktree)
            if len(listed) > 1:
                raise RunnerError()
            if listed:
                return listed[0]["id"]
        return None

    @staticmethod
    def _is_refused(path: Path, *, must_exist: bool) -> bool:
        """True unless ``path`` is (or, when absent is allowed, is not) a real directory.

        Uses lstat, so a symlink is never followed; any OSError counts as a refusal.
        """
        try:
            mode = os.lstat(path).st_mode
        except FileNotFoundError:
            return must_exist
        except OSError:
            return True
        return not stat.S_ISDIR(mode)

    def _ensure_private_dir(self, path: Path) -> None:
        """Create ``path`` with plain mkdir (or reuse a real directory) at mode 0700.

        FR-011: a symlink at ``path`` makes mkdir fail with FileExistsError and the lstat
        re-check then refuses it; nothing is created or followed through it.
        """
        failed = False
        try:
            try:
                os.mkdir(path, 0o700)
            except FileExistsError:
                pass
            if self._is_refused(path, must_exist=True):
                failed = True
            else:
                os.chmod(path, 0o700)
        except OSError:
            failed = True
        if failed:
            raise RunnerError()

    def _settings_bytes(self, order_id: str) -> bytes:
        """The order's session settings: computed, so ``collect`` can tell whether they changed."""
        return settings_bytes(
            checkout=self._root / order_id / CHECKOUT_DIR,
            denied=[
                *credential_locations(config.pw_home()),
                self._data_dir,
                self._runner_home,
                self._artefact_root,
            ],
        )

    def _write_settings(self, order_id: str, order_dir: Path) -> Path:
        """Write ``settings.json`` (mode 0600, canonical bytes) beside the receipt, atomically."""
        target = order_dir / SETTINGS_FILE
        fd, tmp = tempfile.mkstemp(dir=order_dir, prefix=".settings-")
        try:
            with os.fdopen(fd, "wb") as fh:
                os.fchmod(fh.fileno(), 0o600)
                fh.write(self._settings_bytes(order_id))
            os.replace(tmp, target)
        except BaseException:
            with contextlib.suppress(OSError):
                os.unlink(tmp)
            raise
        return target

    @staticmethod
    def _write_receipt(
        order_dir: Path, order_id: str, handle: str, base_sha: str
    ) -> None:
        """Write ``receipt.json`` (mode 0600) atomically once the handle is known."""
        receipt = {"order_id": order_id, "handle": handle, "base_sha": base_sha}
        failed = False
        try:
            fd, tmp = tempfile.mkstemp(dir=order_dir, prefix=".receipt-")
            try:
                with os.fdopen(fd, "w") as fh:
                    json.dump(receipt, fh)
                os.replace(tmp, order_dir / "receipt.json")
            except BaseException:
                with contextlib.suppress(OSError):
                    os.unlink(tmp)
                raise
        except OSError:
            failed = True
        if failed:
            raise RunnerError()

    def _repo_lock(self, repo: str) -> contextlib.AbstractContextManager[None]:
        """Exclusive lock for one repository's worktree/branch mutations.

        Concurrent mutations in one repository can corrupt each other (git: "failed to read
        .git/worktrees/<name>/commondir"). Keyed by the hash of realpath(repo).
        """
        return self._lock("repo", os.path.realpath(repo))

    def _runner_home_lock(self) -> contextlib.AbstractContextManager[None]:
        """Exclusive lock, shared by every runner on this runner home, for ``.claude.json`` (R11)."""
        return self._flocked(Path(os.path.realpath(self._runner_home)), None)

    def _order_lock(self, order_id: str) -> contextlib.AbstractContextManager[None]:
        """Exclusive lock held across one order's whole launch decision (one session per order)."""
        return self._lock("order", order_id)

    def _lock(self, kind: str, name: str) -> contextlib.AbstractContextManager[None]:
        """Hold an exclusive flock, kept under the runner root and never in the repository."""
        key = hashlib.sha256(os.fsencode(name)).hexdigest()
        return self._flocked(self._root / ".locks", f"{kind}-{key}.lock", private_dir=True)

    @contextlib.contextmanager
    def _flocked(
        self, directory: Path, filename: str | None, *, private_dir: bool = False
    ) -> Iterator[None]:
        """Hold an exclusive flock on ``directory/filename``, or on ``directory`` itself.

        With no ``filename`` the (already canonical) directory is the lock object, so a runner
        home is locked without adding an entry to it. A symlink at the lock directory (when
        ``private_dir`` makes it) or file is refused and any failure to lock, including a
        holder that outlasts the bounded wait (FR-016), is a bare RunnerError.
        """
        fd = -1
        failed = False
        try:
            if private_dir:
                self._ensure_private_dir(directory)
            if filename is None:
                fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
                is_expected = stat.S_ISDIR(os.fstat(fd).st_mode)
            else:
                fd = os.open(
                    directory / filename,
                    os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC,
                    0o600,
                )
                is_expected = stat.S_ISREG(os.fstat(fd).st_mode)
            if not is_expected:
                failed = True
            else:
                self._flock_within_bound(fd)
        except (OSError, RunnerError):
            failed = True
        try:
            if failed:
                raise RunnerError()
            yield
        finally:
            if fd >= 0:
                os.close(fd)

    def _flock_within_bound(self, fd: int) -> None:
        """Take the exclusive flock, or let BlockingIOError out once the wait is spent."""
        deadline = time.monotonic() + self._timeouts.lock
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    raise
            time.sleep(_LOCK_PAUSE)

    def _git_run(self, *argv: str) -> None:
        run_bounded(
            [
                self._git,
                "-c",
                "core.hooksPath=/dev/null",
                "-c",
                "core.fsmonitor=false",
                *argv,
            ],
            timeout=self._timeouts.git,
            env=self._env,
        )

    def _listed_sessions(self, order_id: str, worktree: Path) -> list[dict]:
        """Listing entries of the sessions named ``factory/<order_id>`` running in ``worktree``."""
        out = run_bounded(
            [
                self._claude_exe(),
                "agents",
                "--json",
                "--all",
                "--cwd",
                str(worktree),
            ],
            timeout=self._timeouts.start,
            env=self._claude_env,
            max_bytes=_LISTING_MAX_BYTES,
        )
        try:
            entries = json.loads(out)
        except ValueError:
            entries = None
        if not isinstance(entries, list) or not all(
            isinstance(e, dict) for e in entries
        ):
            raise RunnerError()
        name = f"factory/{order_id}"
        where = os.path.realpath(worktree)
        sessions = []
        for entry in entries:
            cwd = entry.get("cwd")
            if entry.get("name") != name or not isinstance(cwd, str):
                continue
            if os.path.realpath(cwd) != where:
                continue
            session_id = entry.get("id")
            if not isinstance(session_id, str) or not SESSION_ID.fullmatch(session_id):
                raise RunnerError()
            sessions.append(entry)
        return sessions

    def _git_out(self, *argv: str, env: Mapping[str, str] | None = None) -> str:
        return (
            run_bounded(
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
            )
            .decode("utf-8", errors="replace")
            .strip()
        )

    def _require_matching_checkout(self, args: LaunchArgs, worktree: Path) -> None:
        """Reuse an existing checkout only if it is at the base SHA on the order's branch.

        Inspection only (``rev-parse``, ``symbolic-ref``): a mismatch is refused without any
        git command that could change the checkout, a branch or a ref.
        """
        if self._is_refused(worktree, must_exist=True):
            raise RunnerError()
        head = self._git_out("-C", str(worktree), "rev-parse", "HEAD")
        branch = self._git_out("-C", str(worktree), "symbolic-ref", "--short", "HEAD")
        if head != args.base_sha or branch != args.branch:
            raise RunnerError()
        # The checkout must belong to the sealed repository, not another clone with the same
        # SHA and branch name.
        common = self._git_out(
            "-C",
            str(worktree),
            "rev-parse",
            "--path-format=absolute",
            "--git-common-dir",
        )
        sealed = self._git_out(
            "-C", args.repo, "rev-parse", "--path-format=absolute", "--git-common-dir"
        )
        if os.path.realpath(common) != os.path.realpath(sealed):
            raise RunnerError()

    def _create_worktree(self, args: LaunchArgs, worktree: Path) -> None:
        self._git_run("-C", args.repo, "rev-parse", "--git-dir")
        self._git_run("-C", args.repo, "cat-file", "-e", f"{args.base_sha}^{{commit}}")
        if self._is_refused(worktree, must_exist=False):
            raise RunnerError()
        with self._repo_lock(args.repo):
            branch_existed = self._branch_exists(args)
            try:
                self._git_run(
                    "-C",
                    args.repo,
                    "worktree",
                    "add",
                    "-b",
                    args.branch,
                    str(worktree),
                    args.base_sha,
                )
            except RunnerError:
                # Remove only what this attempt may have created; the CLI never started.
                self._discard_partial(args, worktree, branch_existed)
                raise

    def _branch_exists(self, args: LaunchArgs) -> bool:
        try:
            self._git_run(
                "-C",
                args.repo,
                "rev-parse",
                "--verify",
                "-q",
                f"refs/heads/{args.branch}",
            )
        except RunnerError:
            return False
        return True

    def _discard_partial(
        self, args: LaunchArgs, worktree: Path, branch_existed: bool
    ) -> None:
        """Best-effort cleanup after a failed ``worktree add`` (caller holds the repo lock)."""
        steps = [
            ("worktree", "remove", "--force", str(worktree)),
            ("worktree", "prune"),
        ]
        if not branch_existed:
            steps.append(("branch", "-D", args.branch))
        for argv in steps:
            with contextlib.suppress(RunnerError):
                self._git_run("-C", args.repo, *argv)

    def _cli_startable(self) -> bool:
        """True if ``claude`` resolves to an executable file, so that starting it can begin."""
        return shutil.which(self._claude, path=self._env.get("PATH")) is not None

    def _claude_exe(self) -> str:
        """Absolute path of the CLI, resolved against the allowlisted PATH in this process.

        A relative name or PATH entry must never be re-resolved inside the order's checkout, where
        the sealed repository could supply its own ``claude``.
        """
        found = shutil.which(self._claude, path=self._env.get("PATH"))
        if found is None:
            raise RunnerError()
        return os.path.abspath(found)

    def _remove_worktree(self, args: LaunchArgs, worktree: Path) -> None:
        """Best-effort removal of the worktree, its git entry and the order's branch."""
        with self._repo_lock(args.repo):
            for argv in (
                ("worktree", "remove", "--force", str(worktree)),
                ("worktree", "prune"),
                ("branch", "-D", args.branch),
            ):
                with contextlib.suppress(RunnerError):
                    self._git_run("-C", args.repo, *argv)

    def _start(
        self, args: LaunchArgs, order_id: str, worktree: Path, settings: Path
    ) -> str:
        out = run_bounded(
            [
                self._claude_exe(),
                "--bg",
                "--model",
                args.model,
                "--permission-mode",
                args.permission_mode,
                "--setting-sources",
                "",
                "--settings",
                str(settings),
                "--strict-mcp-config",
                "-n",
                f"factory/{order_id}",
                "--",
                args.brief,
            ],
            timeout=self._timeouts.start,
            env=build_launch_env(self._env, str(self._runner_home)),
            cwd=worktree,
        )
        match = _HANDLE.search(out.decode("utf-8", errors="replace"))
        if match is None:
            raise RunnerError()
        return match.group(1)
