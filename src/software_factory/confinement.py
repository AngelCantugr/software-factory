"""Confined command execution (009 FR-010 to FR-012). Empty scaffold: inert stubs, no behaviour."""

from collections.abc import Sequence
from pathlib import Path

SANDBOX_EXEC = "/usr/bin/sandbox-exec"


def build_argv(
    argv: Sequence[str],
    *,
    work: Path,
    vhome: Path,
    vtmp: Path,
    marker: Path,
    toolchain_dirs: Sequence[str] = (),
) -> list[str]:
    return ["/usr/bin/false"]


def environment(*, vhome: Path, vtmp: Path) -> dict[str, str]:
    return {}


def self_test() -> None:
    return None


def may_read(pid: int, path: str) -> bool | None:
    return None


def marked_processes(marker: Path) -> list[int]:
    return []


def sweep(marker: Path) -> None:
    return None
