"""Scope rules (spec 008). Empty scaffold: the GREEN tasks implement these."""


def allow_paths_problem(value: object) -> str | None: ...


def covers(allow_paths: list[str], path: str) -> bool: ...
