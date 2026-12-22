"""The Runner interface: how the core asks an external runner to start, observe and end work."""

from dataclasses import dataclass
from datetime import datetime
from typing import Literal, Protocol


REFUSAL_CODES = frozenset({"RUNNER_HOME_UNSET", "RUNNER_HOME_UNSAFE", "RUNNER_AUTH_MISSING"})


class RunnerRefused(Exception):  # noqa: N818 - the plan names it RunnerRefused
    """A launch refused before any process started; ``code`` is validated by the core."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class Poll:
    """What a runner reports about a run; the core treats it as untrusted."""

    # "waiting" is a run stopped at something only a person can answer; it is not over.
    state: Literal["running", "waiting", "finished", "failed", "unknown"]
    last_activity: datetime | None  # aware UTC


@dataclass(frozen=True)
class Outputs:
    branch: str
    checkout: str | None  # None when the checkout is absent
    # Whether the settings file still has the constant's SHA-256; None when not reported.
    settings_unchanged: bool | None = None


Problem = Literal["TRANSCRIPT_UNSAFE", "TRANSCRIPT_ABSENT"]
PROBLEM_CODES = frozenset({"TRANSCRIPT_UNSAFE", "TRANSCRIPT_ABSENT"})


@dataclass(frozen=True)
class SavedFile:
    """One transcript file a runner saved under the order's artefacts."""

    rel_path: str  # relative to the artefact root; never absolute
    sha256: str  # lowercase hex digest of the saved bytes
    bytes: int


@dataclass(frozen=True)
class Saved:
    """What ``save_transcripts`` saved, and the problem codes (TRANSCRIPT_*) it ran into."""

    files: tuple[SavedFile, ...]
    problems: tuple[Problem, ...]


class Runner(Protocol):
    """Interface declaration only; implementations live outside the core."""

    def launch(self, order_id: str, launch_description: dict) -> str:
        """Start the order and return a handle.

        The core treats any Exception raised here as an unknown outcome, except a
        ``RunnerRefused`` whose code is in ``REFUSAL_CODES``: that ends the order failed.
        """
        ...

    def lookup(self, order_id: str) -> str | None:
        """Return the handle for an already-launched order, or None if none is found.

        The core treats any Exception raised here as an inconclusive lookup.
        """
        ...

    def poll(self, order_id: str, handle: str) -> Poll:
        """Report the state of the run, changing nothing.

        The core treats any Exception raised here as an unreadable poll.
        """
        ...

    def cancel(self, order_id: str, handle: str) -> None:
        """Stop the run.

        The core treats any Exception raised here as an unconfirmed stop.
        """
        ...

    def collect(self, order_id: str, handle: str, launch_description: dict) -> Outputs:
        """Return where the run's work is.

        The core treats any Exception raised here as outputs unavailable.
        """
        ...

    def release(self, order_id: str, handle: str, launch_description: dict) -> None:
        """Tear down what the run holds.

        The core treats any Exception raised here as an incomplete teardown.
        """
        ...

    def save_transcripts(self, order_id: str, handle: str, launch_description: dict) -> Saved:
        """Save the run's transcripts and return what was saved and any problem codes.

        The core treats any Exception raised here as transcripts not saved.
        """
        ...
