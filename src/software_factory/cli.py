"""The ``sf`` console script (FR-001): the repository's only entry point."""

from __future__ import annotations

import sys
from collections.abc import Sequence

USAGE = "usage: sf <command> [options]\n"


def main(argv: Sequence[str] | None = None) -> int:
    """Print usage; return the process exit code."""
    args = list(sys.argv[1:] if argv is None else argv)
    sys.stdout.write(USAGE)
    return 0 if not args or args[0] in ("-h", "--help") else 2
