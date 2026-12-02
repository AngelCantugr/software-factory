"""Secret scan over sealed fields (FR-016, FR-015).

Refusals name the leaf path, line, and a fixed pattern name, never the matched value.
"""

import re

from software_factory.errors import FactoryError, ReasonCode

_TOKEN = r"[A-Za-z0-9_\-]{20,}"

# Fixed table: (short fixed name, compiled pattern).
_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("private-key-header", re.compile(r"-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY-----")),
    ("github-token", re.compile(r"(?:ghp_|github_pat_)" + _TOKEN)),
    ("api-key", re.compile(r"(?<![A-Za-z0-9])sk-" + _TOKEN)),
    ("aws-key-id", re.compile(r"AKIA[A-Z0-9]{16}")),
)


class SecretInBriefError(FactoryError):
    def __init__(self, *, field: str, location: str, pattern: str) -> None:
        super().__init__(ReasonCode.SECRET_IN_BRIEF, field=field, location=location)
        self.pattern = pattern

    def __str__(self) -> str:
        return f"{self.code.value} at {self.location} ({self.pattern})"


def _leaves(node: object, path: str):
    """Yield (path, string) for every string leaf of nested dicts/lists/tuples.

    A string dict key is itself a leaf, located at ``<parent>.[key]`` (or ``[key]`` at the top
    level); the key text never appears in the path.
    """
    if isinstance(node, str):
        yield path, node
    elif isinstance(node, dict):
        key_path = f"{path}.[key]" if path else "[key]"
        for key, value in node.items():
            if isinstance(key, str):
                yield key_path, key
            yield from _leaves(value, f"{path}.{key}" if path else str(key))
    elif isinstance(node, (list, tuple)):
        for index, value in enumerate(node):
            yield from _leaves(value, f"{path}[{index}]")


def scan_secrets(fields: dict) -> None:
    for path, text in _leaves(fields, ""):
        for line_no, line in enumerate(text.splitlines(), start=1):
            for name, regex in _PATTERNS:
                if regex.search(line):
                    raise SecretInBriefError(
                        field=path, location=f"{path}:{line_no}", pattern=name
                    )
