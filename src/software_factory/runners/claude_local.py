"""Claude-local runner: launch of a background Claude Code session (FR-004 to FR-007).

Only the launch path lives here so far: worktree creation, ``claude --bg`` start and the
returned handle. Receipt, idempotency and refusal behaviour arrive with later slices.
"""

import os
import re
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path

from software_factory.runners._proc import RunnerError, run_bounded
from software_factory.runners.claude_local_args import (
    LaunchArgs,
    build_env,
    parse_launch_args,
)

RUNNER_ID = "claude@local"
_HANDLE = re.compile(r"backgrounded · ([0-9a-f]{8}) · ")


@dataclass(frozen=True)
class Timeouts:
    """Per-call bounds in seconds (R6)."""

    git: float = 20.0
    start: float = 60.0


DEFAULT_TIMEOUTS = Timeouts()


class ClaudeLocalRunner:
    """Starts one ``claude --bg`` session per order in its own git worktree."""

    RUNNER_ID = RUNNER_ID

    def __init__(
        self,
        *,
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
        self._root = Path(root)
        self._claude = claude
        self._git = git
        self._env = build_env(os.environ if env is None else env)
        self._sleep = sleep
        self._timeouts = timeouts

    def launch(self, order_id: str, launch_description: dict) -> str:
        args = parse_launch_args(order_id, launch_description)
        worktree = self._root / order_id / "work"
        self._create_worktree(args, worktree)
        return self._start(args, order_id, worktree)

    def lookup(self, order_id: str) -> str | None:
        raise RunnerError()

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

    def _create_worktree(self, args: LaunchArgs, worktree: Path) -> None:
        self._git_run("-C", args.repo, "cat-file", "-e", f"{args.base_sha}^{{commit}}")
        worktree.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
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

    def _start(self, args: LaunchArgs, order_id: str, worktree: Path) -> str:
        out = run_bounded(
            [
                self._claude,
                "--bg",
                "--model",
                args.model,
                "--permission-mode",
                args.permission_mode,
                "--setting-sources",
                "",
                "--strict-mcp-config",
                "-n",
                f"factory/{order_id}",
                "--",
                args.brief,
            ],
            timeout=self._timeouts.start,
            env=self._env,
            cwd=worktree,
        )
        match = _HANDLE.search(out.decode("utf-8", errors="replace"))
        if match is None:
            raise RunnerError()
        return match.group(1)
