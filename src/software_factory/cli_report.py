"""SCAFFOLD ONLY (RED stage): public names for ``tests/unit/test_cli_report.py``; no logic.

The GREEN tasks T151, T153, T155, T157 and T159 replace every body here.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime, tzinfo
from pathlib import Path

# The local zone the weeks are cut in; ``None`` means the machine's local zone. Tests inject one.
ZONE: tzinfo | None = None

WEEKLY_TARGET = 3


def week(core, now: datetime, tz: tzinfo, artefact_root: Path) -> Mapping[str, object]:
    """The weekly report fields (FR-017, FR-018). Neutral constants until implemented."""
    fields: dict[str, object] = {}
    for scope in ("this_week", "last_week"):
        for name in ("created", "dispatched", "delivered", "partial", "failed", "cancelled"):
            fields[f"{scope}_{name}"] = 0
    fields["weekly_target"] = 0
    fields["kill_rule"] = ""
    fields["denied_calls"] = {}
    fields["not_torn_down"] = 0
    return fields
