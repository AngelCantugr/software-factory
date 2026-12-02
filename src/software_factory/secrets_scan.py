"""Scaffold only: secret scan stub (FR-016)."""

from software_factory.errors import FactoryError


class SecretInBriefError(FactoryError):
    pattern: str


def scan_secrets(fields: dict) -> None:
    raise NotImplementedError
