"""`sf report week`: ISO-week counts, the kill rule and the bounded denied-call parser (007 FR-017, FR-018).

Reads only through the core's public reads (``list_orders``, ``get_events``, ``list_artefacts``) and the
saved transcript files under the artefact root; it never writes and never returns call content.
"""

from __future__ import annotations

import json
import os
import stat
from collections.abc import Mapping
from datetime import UTC, date, datetime, time, timedelta, tzinfo
from pathlib import Path

from software_factory.cli_dispatch import OPERATOR

# The local zone the weeks are cut in; ``None`` means the machine's local zone. Tests inject one.
ZONE: tzinfo | None = None

WEEKLY_TARGET = 3
KILL_WEEKS = 4  # the kill rule looks at this many full weeks
MAX_LINE_BYTES = 1024 * 1024
MAX_FILE_BYTES = 64 * 1024 * 1024
UNKNOWN = "unknown"
NOT_AVAILABLE = "n/a"

_COUNTED = ("created", "dispatched", "delivered", "partial", "failed", "cancelled")
_ENDED = ("delivered", "partial", "failed", "cancelled")
_DENIAL_PREFIX = "Permission to use "
_DENIAL_MARKER = " has been denied"


# -- weeks (FR-017) --------------------------------------------------------------------------------


def _instant(text: str) -> datetime:
    """An event's ``at`` as an aware instant (a naive stamp is read as UTC)."""
    stamp = datetime.fromisoformat(text)
    return stamp if stamp.tzinfo is not None else stamp.replace(tzinfo=UTC)


def _week_start(monday: date, tz: tzinfo | None) -> datetime:
    """Monday 00:00 local on ``monday`` as a UTC instant (DST-correct: cut in the zone, not by 7 days of UTC)."""
    wall = datetime.combine(monday, time())
    local = wall.replace(tzinfo=tz) if tz is not None else wall.astimezone()
    return local.astimezone(UTC)


def _week_starts(now: datetime, tz: tzinfo | None) -> list[datetime]:
    """UTC instants of this week's Monday 00:00 local, then each earlier Monday, newest first."""
    today = now.astimezone(tz).date()
    this_monday = today - timedelta(days=today.weekday())
    return [
        _week_start(this_monday - timedelta(weeks=back), tz)
        for back in range(KILL_WEEKS + 1)
    ]


def _in_week(when: datetime, starts: list[datetime], back: int) -> bool:
    """Whether ``when`` is in the week ``back`` weeks before this one; a week start is inclusive."""
    if back == 0:
        return when >= starts[0]
    return starts[back] <= when < starts[back - 1]


def _kill_rule(
    first_dispatch: datetime | None, dispatches: list[datetime], starts: list[datetime]
) -> str:
    """`not yet evaluable` until 4 full weeks lie after the first dispatch; then `tripped` or `ok`.

    "4 full weeks since the first dispatch" is read as: the oldest of the last 4 full ISO weeks starts at
    or after the first dispatch, so every one of those weeks was a whole week in which dispatching was possible.
    """
    if first_dispatch is None or first_dispatch > starts[KILL_WEEKS]:
        return "not yet evaluable"
    if any(starts[KILL_WEEKS] <= when < starts[0] for when in dispatches):
        return "ok"
    return "tripped"


# -- denied calls (FR-018) -------------------------------------------------------------------------


def _is_denial(block: object) -> bool:
    if (
        not isinstance(block, dict)
        or block.get("type") != "tool_result"
        or block.get("is_error") is not True
    ):
        return False
    content = block.get("content")
    if isinstance(
        content, list
    ):  # text blocks: the denial wording is their joined text
        content = "".join(
            part["text"]
            for part in content
            if isinstance(part, dict) and isinstance(part.get("text"), str)
        )
    return (
        isinstance(content, str)
        and content.startswith(_DENIAL_PREFIX)
        and _DENIAL_MARKER in content
    )


def _line_denials(line: object) -> int | None:
    """Denials in one parsed line, or ``None`` when the line is not a transcript line."""
    if not isinstance(line, dict):
        return None
    message = line.get("message")
    content = message.get("content") if isinstance(message, dict) else None
    if line.get("type") != "user" or not isinstance(content, list):
        return 0
    return sum(1 for block in content if _is_denial(block))


def _file_denials(path: Path) -> int | None:
    """Denials in one saved transcript, or ``None`` (unknown) when it is unreadable, unbounded or no transcript."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
        with os.fdopen(fd, "rb") as handle:
            if (
                not stat.S_ISREG(os.fstat(handle.fileno()).st_mode)
                or os.fstat(handle.fileno()).st_size > MAX_FILE_BYTES
            ):
                return None
            denials, parsed, total = 0, False, 0
            while line := handle.readline(MAX_LINE_BYTES + 2):
                total += len(line)
                body = line.rstrip(b"\r\n")
                if len(body) > MAX_LINE_BYTES or total > MAX_FILE_BYTES:
                    return None
                if not body.strip():
                    continue
                try:
                    found = _line_denials(json.loads(body))
                except RecursionError:
                    return None  # a line nested too deeply to parse is no readable transcript
                except ValueError:
                    continue
                if found is not None:
                    parsed = True
                    denials += found
    except OSError:
        return None
    return denials if parsed else None


def _transcript_files(directory: Path) -> list[Path] | None:
    """Every file under the order's transcripts directory (symlinks not followed), or ``None`` when unreadable."""
    failed = False

    def note(_error: OSError) -> None:
        nonlocal failed
        failed = True

    files = [
        Path(root) / name
        for root, _dirs, names in os.walk(directory, onerror=note, followlinks=False)
        for name in names
    ]
    return None if failed or not files else files


def _denied_calls(core, order_id: str, artefact_root: Path) -> str:
    """The order's denied-call count as text: a number, ``unknown`` or ``n/a`` (never any call content)."""
    if not core.list_artefacts(OPERATOR, order_id):
        return NOT_AVAILABLE
    files = _transcript_files(Path(artefact_root) / order_id / "transcripts")
    if files is None:
        return UNKNOWN
    total = 0
    for path in files:
        denials = _file_denials(path)
        if denials is None:
            return UNKNOWN
        total += denials
    return str(total)


# -- the report ------------------------------------------------------------------------------------


def _has_handle(types: set[str]) -> bool:
    """Whether the order ever held a runner handle (a ``launched`` or ``late_handle`` event)."""
    return bool(types & {"launched", "late_handle"})


def week(
    core, now: datetime, tz: tzinfo | None, artefact_root: Path
) -> Mapping[str, object]:
    """The weekly report fields (FR-017, FR-018)."""
    starts = _week_starts(now, tz)
    counts = {scope: dict.fromkeys(_COUNTED, 0) for scope in ("this_week", "last_week")}
    dispatches: list[datetime] = []
    recent_dispatches: list[str] = []
    not_torn_down = 0
    for order in core.list_orders(OPERATOR):
        order_id = order["order_id"]
        events = core.get_events(OPERATOR, order_id)
        types = {event["type"] for event in events}
        for event in events:
            kind = event["type"]
            when = _instant(event["at"])
            if kind == "dispatched":
                dispatches.append(when)
                if when >= starts[1]:
                    recent_dispatches.append(order_id)
            if kind not in _COUNTED:
                continue
            for scope, back in (("this_week", 0), ("last_week", 1)):
                if _in_week(when, starts, back):
                    counts[scope][kind] += 1
        if order["status"] in _ENDED and _has_handle(types) and "released" not in types:
            not_torn_down += 1
    fields: dict[str, object] = {}
    for scope, scoped in counts.items():
        for name in _COUNTED:
            fields[f"{scope}_{name}"] = scoped[name]
    fields["weekly_target"] = WEEKLY_TARGET
    fields["kill_rule"] = _kill_rule(min(dispatches, default=None), dispatches, starts)
    fields["denied_calls"] = {
        order_id: _denied_calls(core, order_id, artefact_root)
        for order_id in dict.fromkeys(recent_dispatches)
    }
    fields["not_torn_down"] = not_torn_down
    return fields
