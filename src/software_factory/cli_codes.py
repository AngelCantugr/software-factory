"""Reason codes that only the CLI reports; kept out of ``ReasonCode`` so the core's set stays core-only."""

from enum import StrEnum


class CliCode(StrEnum):
    """CLI-only outcomes (007 FR-009)."""

    RUNNER_PROBE_FAILED = "RUNNER_PROBE_FAILED"


CLI_CODES = frozenset(CliCode)
