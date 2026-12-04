"""Bounded subprocess layer of the claude-local runner (FR-009, FR-010)."""

import subprocess
import tempfile
from collections.abc import Mapping, Sequence
from os import PathLike

DEFAULT_MAX_BYTES = 64 * 1024


class RunnerError(Exception):
    """Bare runner failure: carries no args, no runner text, no chain (FR-009)."""


def run_bounded(
    argv: Sequence[str],
    *,
    timeout: float,
    env: Mapping[str, str],
    cwd: str | PathLike[str] | None = None,
    max_bytes: int = DEFAULT_MAX_BYTES,
) -> bytes:
    """Run ``argv`` (no shell) and return at most ``max_bytes`` of its stdout.

    stdout goes to an anonymous temporary file, not a pipe; stderr is discarded.
    A non-zero exit or a timeout (the child is killed) raises a bare RunnerError.
    """
    failed = False
    data = b""
    try:
        with tempfile.TemporaryFile() as out:
            proc = subprocess.Popen(
                list(argv),
                stdin=subprocess.DEVNULL,
                stdout=out,
                stderr=subprocess.DEVNULL,
                env=dict(env),
                cwd=cwd,
                shell=False,
            )
            try:
                failed = proc.wait(timeout=timeout) != 0
            except subprocess.TimeoutExpired:
                failed = True
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait()
            if not failed:
                out.seek(0)
                data = out.read(max_bytes)
    except Exception:  # noqa: BLE001 - runner text must never escape (FR-009)
        failed = True
    if failed:
        raise RunnerError()
    return data
