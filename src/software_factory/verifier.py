"""The `Verifier` port: how the core reads a repository and runs the order's commands.

Every method may raise any exception, and the core stores none of the exception's text. A raise
from a read fails that check as `check_error`; a raise from `open` or from `run_commands` setting
up its checkout is `OUTPUTS_UNAVAILABLE`, with nothing stored.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Literal, Protocol


@dataclass(frozen=True)
class CommandResult:
    """Outcome of one command. It carries no text, so command output cannot reach the store."""

    state: Literal["ran", "timed_out", "not_started"]
    exit_code: int | None  # None unless state == "ran"
    duration_ms: int


@dataclass(frozen=True)
class Change:
    """One path that differs between two trees. A mode of ``000000`` means absent."""

    path: str
    base_mode: str
    head_mode: str


@dataclass(frozen=True)
class VerifyLimits:
    command_seconds: float = 600
    total_seconds: float = 3600
    claim_seconds: float = 4000


class Verifier(Protocol):
    def head(self, repo: str, branch: str) -> str | None:
        """40-hex tip of refs/heads/<branch>, or None if it does not resolve."""

    def is_ancestor(self, repo: str, base: str, head: str) -> bool: ...

    def count_commits(self, repo: str, base: str, head: str) -> int: ...

    def changes(self, repo: str, base: str, head: str) -> list[Change]:
        """One entry per path that differs between the two trees, with no rename pairing."""

    def tree_paths(self, repo: str, rev: str) -> list[str]:
        """Every path in the tree of `rev`, as git stores it."""

    def file_kind(self, repo: str, head: str, path: str) -> Literal["file", "absent", "unsafe"]: ...

    def file_size(self, repo: str, head: str, path: str) -> int: ...

    def read_file(self, repo: str, head: str, path: str) -> str:
        """Text of a regular file at head, at most 1 MiB, else raises."""

    def uses_git_filter(self, repo: str, base: str | None) -> bool:
        """True if the repository's own config defines a filter, or `base`'s attributes name one.

        False for what is not a git repository; a `base` that is not there has no attributes.
        """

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
        """Run each argv, confined, in a new repository of its own detached at `head`.

        That repository holds only what `head` reaches, and it is removed in all cases. A command
        may also read `toolchain_dirs`.

        Returns one result per argv, in order. Raises (the caller stores nothing) if a checkout
        cannot be made, and `FactoryError` with `CONFINEMENT_UNAVAILABLE` or `PROCESSES_LEFT` if
        a command cannot be confined or cleared up after. `on_group(pgid, started_at)` is called before each wait so the core records
        the group in the claim.
        """

    def holder_alive(self, pid: int, started_at: int | str | None) -> bool:
        """True if a process has this pid and start time; unreadable start time is True."""

    def stop_group(self, pgid: int, started_at: int | str | None) -> bool:
        """Kill the group only if its start time is readable and matches; True if it is gone."""

    def clean(self, order_id: str) -> None:
        """Remove leftover throwaway directories of the order, and of orders with no live claim.

        Processes an earlier run left are killed first; see `run_commands` for what it raises.
        """
