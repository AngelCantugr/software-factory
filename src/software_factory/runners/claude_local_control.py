"""Claude-local runner: operations on an already launched run (005 FR-002, FR-003).

A mixin of ``ClaudeLocalRunner``; it uses the host's attributes and listing and never imports it.
"""

import os
import re
import stat
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

from software_factory.runner import Outputs, Poll
from software_factory.runners._proc import RunnerError
from software_factory.runners.claude_local_args import (
    CHECKOUT_DIR,
    SESSION_ID,
    is_safe_order_id,
)

# research.md R1 as confirmed by s7-findings.md Q1; any other listed value is "unknown".
_POLL_STATES: dict[str, Literal["running", "finished", "failed"]] = {
    "working": "running",
    "blocked": "running",
    "done": "finished",
    "stopped": "finished",
    "failed": "failed",
}
_TRANSCRIPT_ID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")
# The characters the CLI turns into "-" in a project directory name (s7-findings.md Q2).
_MANGLED = re.compile(r"[/._]")


def _require_valid_input(order_id: object, handle: object) -> None:
    """FR-002: refuse a malformed order id or handle before any external command."""
    if not (
        is_safe_order_id(order_id)
        and isinstance(handle, str)
        and SESSION_ID.fullmatch(handle)
    ):
        raise RunnerError()


class ClaudeLocalControl:
    """``poll``, ``cancel``, ``collect`` and ``release`` for a stored handle."""

    _root: Path
    _env: dict[str, str]
    _listed_sessions: Callable[[str, Path], list[dict]]

    def poll(self, order_id: str, handle: str) -> Poll:
        """State of the run, changing nothing; an unreadable listing is a bare RunnerError."""
        try:
            return self._poll(order_id, handle)
        except Exception:  # noqa: BLE001, S110 - no OS or runner text may escape (FR-016)
            pass
        # Raised outside the handler so the error carries no chain.
        raise RunnerError()

    def cancel(self, order_id: str, handle: str) -> None:
        _require_valid_input(order_id, handle)
        raise RunnerError()  # stopping is not built yet: never report an unconfirmed stop

    def collect(self, order_id: str, handle: str, launch_description: dict) -> Outputs:
        _require_valid_input(order_id, handle)
        raise RunnerError()  # collecting is not built yet

    def release(self, order_id: str, handle: str, launch_description: dict) -> None:
        _require_valid_input(order_id, handle)
        raise RunnerError()  # removal is not built yet: never report it as done

    def _poll(self, order_id: str, handle: str) -> Poll:
        _require_valid_input(order_id, handle)
        checkout = self._root / order_id / CHECKOUT_DIR
        sessions = self._listed_sessions(order_id, checkout)
        # Only the one session that carries the handle may decide how the run ended.
        if len(sessions) != 1 or sessions[0]["id"] != handle:
            return Poll("unknown", None)
        listed = sessions[0].get("state")
        state = _POLL_STATES.get(listed) if isinstance(listed, str) else None
        return Poll(
            state or "unknown",
            self._last_activity(checkout, sessions[0].get("sessionId")),
        )

    def _last_activity(self, checkout: Path, session_id: object) -> datetime | None:
        """Modification time of the session's transcript, or None (research.md R5).

        ``session_id`` is CLI output that becomes a file name, so only a UUID is accepted;
        ``lstat`` keeps a symlink planted at the transcript from being followed.
        """
        if not isinstance(session_id, str) or not _TRANSCRIPT_ID.fullmatch(session_id):
            return None
        try:
            transcript = (
                Path(self._env["HOME"])
                / ".claude"
                / "projects"
                / _MANGLED.sub("-", os.path.realpath(checkout))
                / f"{session_id}.jsonl"
            )
            info = os.lstat(transcript)
            if not stat.S_ISREG(info.st_mode):
                return None
            return datetime.fromtimestamp(info.st_mtime, timezone.utc)
        except (KeyError, OSError, OverflowError, ValueError):
            return None
