#!/usr/bin/env python3
"""Opt-in, paid acceptance runs for the claude-local runner (004 FR-013, FR-014; 005 FR-018).

Order: no ``SF_ACCEPTANCE=1`` -> say why, exit 0; opt-in with an unknown target, without a terminal or
with an answer other than ``yes`` -> exit 2; otherwise run pytest on the target's test file with
``SF_ACCEPTANCE_RESULT`` set, append one line to the target's runs file and exit with pytest's code.
Unreadable token usage fails the run (fail closed).

Environment seams: ``SF_ACCEPTANCE``, ``SF_ACCEPTANCE_TARGET`` (unset, ``observe`` or ``sf``),
``SF_ACCEPTANCE_RUNS_FILE``, ``SF_ACCEPTANCE_PYTEST``, ``SF_ACCEPTANCE_MODEL``,
``SF_ACCEPTANCE_RESULT`` (set by this script for pytest).

007 FR-008: ``runner_home`` and ``artefact_root`` are read from ``<data dir>/config.json`` (``SF_HOME``,
else the password database's home). Without ``runner_home`` the script prints ``RUNNER_HOME_UNSET`` and
exits 1 before any ``claude`` call or pytest run; otherwise pytest gets ``SF_ACCEPTANCE_RUNNER_HOME`` and
``SF_ACCEPTANCE_ARTEFACT_ROOT`` (set by this script, to build the runner and the verifier from).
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
# SF_ACCEPTANCE_TARGET -> (pytest file, spec directory of the runs file). One file per target, so
# neither run pays for the other's sessions.
TARGETS = {
    None: ("acceptance/test_claude_local_real.py", "004-claude-local-runner"),
    "observe": (
        "acceptance/test_claude_local_observe_real.py",
        "005-claude-local-observation",
    ),
    "sf": ("acceptance/test_sf_real.py", "007-order-cli"),
}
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
    name = os.environ.get("SF_ACCEPTANCE_TARGET")
    if name not in TARGETS:
        # Never fall back to the default: that would pay for a run nobody asked for.
        print(
            "Unknown SF_ACCEPTANCE_TARGET: unset it or use `observe` or `sf`; nothing was run."
        )
        return 2
    test_file, spec_dir = TARGETS[name]
    model = os.environ.get("SF_ACCEPTANCE_MODEL", DEFAULT_MODEL)
    if not _confirmed(model):
        return 2
    # Imported here, from the checkout's src/, because the package need not be installed.
    sys.path.insert(0, str(REPO / "src"))
    from software_factory import config

    settings = config.load(config.data_dir(os.environ))
    if not settings.runner_home:
        print("RUNNER_HOME_UNSET: runner_home is not set in the factory config.json.")
        return 1

    runs_file = Path(
        os.environ.get("SF_ACCEPTANCE_RUNS_FILE")
        or REPO / "specs" / spec_dir / "acceptance-runs.md"
    )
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
            "SF_ACCEPTANCE_RUNNER_HOME": settings.runner_home,
        }
        if settings.artefact_root:
            env["SF_ACCEPTANCE_ARTEFACT_ROOT"] = settings.artefact_root
        else:
            env.pop("SF_ACCEPTANCE_ARTEFACT_ROOT", None)
        code = subprocess.run(
            [*command, test_file, "-p", "no:cacheprovider"],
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
