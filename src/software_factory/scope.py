"""Scope rules (spec 008): which allow lists are valid and which paths they cover."""

import unicodedata

MAX_ALLOW_PATHS = 100
MAX_ENTRY_BYTES = 255
FORBIDDEN_COMPONENTS = frozenset({".", "..", ".git"})


def allow_paths_problem(value: object) -> str | None:
    """Return why ``value`` is not a valid allow list (FR-009), or None when it is valid."""
    if not isinstance(value, list):
        return "not a list"
    if len(value) > MAX_ALLOW_PATHS:
        return f"more than {MAX_ALLOW_PATHS} entries"
    for index, entry in enumerate(value):
        problem = _entry_problem(entry)
        if problem:
            return f"entry {index} {problem}"
    return None


def _entry_problem(entry: object) -> str | None:
    if not isinstance(entry, str):
        return "is not a string"
    if not entry:
        return "is empty"
    try:
        encoded = entry.encode("utf-8")
    except UnicodeEncodeError:
        return "is not valid UTF-8"
    if len(encoded) > MAX_ENTRY_BYTES:
        return f"is longer than {MAX_ENTRY_BYTES} bytes"
    if entry.startswith("/"):
        return "is an absolute path"
    if "\\" in entry:
        return "contains a backslash"
    if "//" in entry:
        return "contains '//'"
    # Category Cc is C0 (NUL included), DEL and C1.
    if any(unicodedata.category(char) == "Cc" for char in entry):
        return "contains a control character"
    # Also refuses the entries "." and "./" and any "./" prefix.
    if not FORBIDDEN_COMPONENTS.isdisjoint(entry.split("/")):
        return "has a '.', '..' or '.git' component"
    return None


def offences(changes, argvs, existing, allow_paths) -> list[tuple[str, str]]:
    """Scaffold: not implemented yet."""
    return []


def covers(allow_paths: list[str], path: str) -> bool:
    """Whether an entry equals ``path`` or is a ``/``-terminated prefix of it (FR-008)."""
    return any(
        path.startswith(entry) if entry.endswith("/") else path == entry
        for entry in allow_paths
    )
