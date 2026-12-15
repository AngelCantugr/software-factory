"""Start time of a process, which tells a live holder apart from a reused pid (006 FR-009)."""

import os
import subprocess

_PS_TIMEOUT_SECONDS = 10


def proc_start_ticks(pid: int) -> int | None:
    """Start time of `pid` in clock ticks (/proc/<pid>/stat field 22); None where unavailable."""
    try:
        with open(f"/proc/{pid}/stat") as fh:
            stat = fh.read()
        # The command name may hold spaces and ")", so count fields from the last ")".
        return int(stat[stat.rindex(")") + 2 :].split()[19])
    except (OSError, ValueError, IndexError):
        return None


def _ps_start_text(pid: int) -> str | None:
    # Pinned locale and zone: two callers with different settings must read the same identity.
    try:
        listed = subprocess.run(
            ["ps", "-o", "lstart=", "-p", str(pid)],
            env={**os.environ, "LC_ALL": "C", "TZ": "UTC"},
            capture_output=True,
            text=True,
            timeout=_PS_TIMEOUT_SECONDS,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if listed.returncode != 0:
        return None
    return listed.stdout.strip() or None


def start_time(pid: int) -> int | str | None:
    """Clock ticks where /proc exists, else the `ps` start text; None for a pid that cannot be read."""
    ticks = proc_start_ticks(pid)
    # On a /proc machine an unreadable pid must not fall back to `ps`: its text never equals ticks.
    if ticks is not None or proc_start_ticks(os.getpid()) is not None:
        return ticks
    return _ps_start_text(pid)
