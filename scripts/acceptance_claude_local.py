#!/usr/bin/env python3
"""Opt-in, paid acceptance run for the claude-local runner (spec FR-013, FR-014; research R8a).

Order: no ``SF_ACCEPTANCE=1`` -> say why, exit 0; opt-in without a terminal or an answer other than
``yes`` -> exit 2; otherwise run pytest on ``acceptance/`` with ``SF_ACCEPTANCE_RESULT`` set, append one
line to the runs file and exit with pytest's code. Unreadable token usage fails the run (fail closed).

Environment seams: ``SF_ACCEPTANCE``, ``SF_ACCEPTANCE_RUNS_FILE``, ``SF_ACCEPTANCE_PYTEST``,
``SF_ACCEPTANCE_MODEL``, ``SF_ACCEPTANCE_RESULT`` (set by this script for pytest).
"""

import json
import math
import os
import shlex
import subprocess
import sys
import tempfile
from datetime import UTC, datetime
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
DEFAULT_RUNS_FILE = REPO / "specs" / "004-claude-local-runner" / "acceptance-runs.md"
DEFAULT_MODEL = "claude-haiku-5-5"
UNREADABLE = "unreadable"


def _read_usage(path: Path) -> tuple[str, int, float] | None:
    """The (cli_version, tokens, seconds) pytest wrote, or None when missing or malformed."""
    try:
        data = json.loads(path.read_text())
        version, tokens, seconds = (
            data["cli_version"],
            data["tokens"],
            data["seconds"],
        )
    except (OSError, ValueError, KeyError, TypeError):
        return None
    if not isinstance(version, str):
        return None
    version = version.strip()
    if not version or "|" in version or len(version.splitlines()) != 1:
        return None
    if isinstance(tokens, bool) or not isinstance(tokens, int) or tokens < 0:
        return None
    if (
        isinstance(seconds, bool)
        or not isinstance(seconds, int | float)
        or not math.isfinite(seconds)
        or seconds < 0
    ):
        return None
    return version, tokens, seconds


def _append_line(runs_file: Path, line: str) -> None:
    """Append `line` with one write, first ending any unterminated last line."""
    try:
        with runs_file.open("rb") as handle:
            handle.seek(0, os.SEEK_END)
            if handle.tell():
                handle.seek(-1, os.SEEK_END)
                if handle.read(1) != b"\n":
                    line = "\n" + line
    except FileNotFoundError:
        pass
    with runs_file.open("a") as handle:
        handle.write(line)


def _confirmed(model: str) -> bool:
    """Ask on a real terminal; only the exact answer ``yes`` confirms."""
    if not os.isatty(sys.stdin.fileno()):
        print("A terminal is required to confirm the paid run; nothing was run.")
        return False
    print(
        f"This acceptance run is paid: it starts real Claude sessions on model {model}. "
        "Type yes to continue: ",
        end="",
        flush=True,
    )
    return sys.stdin.readline().rstrip("\r\n") == "yes"


def main() -> int:
    if os.environ.get("SF_ACCEPTANCE") != "1":
        print("Acceptance run skipped: set SF_ACCEPTANCE=1 to opt in to this paid run.")
        return 0
    model = os.environ.get("SF_ACCEPTANCE_MODEL", DEFAULT_MODEL)
    if not _confirmed(model):
        return 2

    runs_file = Path(os.environ.get("SF_ACCEPTANCE_RUNS_FILE", DEFAULT_RUNS_FILE))
    command = shlex.split(
        os.environ.get("SF_ACCEPTANCE_PYTEST")
        or f"{shlex.quote(sys.executable)} -m pytest"
    )
    with tempfile.TemporaryDirectory() as tmp:
        result_path = Path(tmp) / "result.json"
        env = {
            **os.environ,
            "SF_ACCEPTANCE_RESULT": str(result_path),
            "SF_ACCEPTANCE_MODEL": model,
        }
        code = subprocess.run(
            [*command, "acceptance", "-p", "no:cacheprovider"],
            cwd=REPO,
            env=env,
            check=False,
        ).returncode
        usage = _read_usage(result_path)

    passed = code == 0 and usage is not None
    version, tokens, seconds = usage or (UNREADABLE, UNREADABLE, UNREADABLE)
    today = datetime.now(tz=UTC).date().isoformat()
    verdict = "pass" if passed else "fail"
    _append_line(
        runs_file, f"| {today} | {version} | {tokens} | {seconds} | {verdict} |\n"
    )
    if code != 0:
        return code if code > 0 else 1
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
