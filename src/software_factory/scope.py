"""Scope rules (spec 008): allow lists, protected paths and removed tests."""

import string
import unicodedata
from collections.abc import Collection
from fnmatch import fnmatchcase

from software_factory.verifier import Change

MAX_ALLOW_PATHS = 100
MAX_ENTRY_BYTES = 255
FORBIDDEN_COMPONENTS = frozenset({".", "..", ".git"})

# The FR-003 and FR-004 names are compared with casefolded paths, so keep them in that form.
PROTECTED_COMPONENTS = frozenset({".claude", ".githooks", ".husky", ".circleci"})
WORKFLOWS_DIRECTORY = ".github/workflows/"
PROTECTED_ROOT_PATHS = frozenset(
    {
        ".github",
        ".github/workflows",
        ".gitlab-ci.yml",
        ".pre-commit-config.yaml",
        "lefthook.yml",
        "lefthook.yaml",
        ".lefthook.yml",
        ".lefthook.yaml",
    }
)
# Closed list (FR-004(a)), matched on the base name at any depth.
VERIFY_CONFIG_PATTERNS = tuple(
    pattern.casefold()
    for pattern in (
        "pytest.ini",
        ".pytest.ini",
        "pytest.toml",
        ".pytest.toml",
        "tox.ini",
        "noxfile.py",
        "conftest.py",
        "Makefile",
        "GNUmakefile",
        "justfile",
        ".justfile",
        "Taskfile.yml",
        "Taskfile.yaml",
        "Taskfile.dist.yml",
        "Taskfile.dist.yaml",
        "jest.config.*",
        "vitest.config.*",
        "vite.config.*",
        "playwright.config.*",
        ".mocharc.*",
        "karma.conf.*",
    )
)

# The FR-006 test rules are byte-exact, unlike the protected ones.
TEST_DIRECTORIES = frozenset({"test", "tests", "__tests__"})
TEST_NAME_PATTERNS = (
    "test_*.py",
    "*_test.py",
    "*_test.go",
    *(
        f"*.{kind}.{extension}"
        for kind in ("test", "spec")
        for extension in ("js", "jsx", "ts", "tsx", "mjs", "cjs")
    ),
    "*Test.java",
    "*Tests.java",
    "*Test.kt",
    "*Tests.kt",
    "*Tests.cs",
    "*_spec.rb",
    "*_test.rb",
    "*Test.php",
    "*_test.exs",
)

ABSENT_MODE = "000000"
REGULAR_FILE_MODE_PREFIX = "100"

# FR-012: a session chooses file names, so no other byte (whitespace, control) is shown as is.
UNESCAPED_BYTES = frozenset(
    (string.ascii_letters + string.digits + "._/@+-").encode("ascii")
)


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


def offences(
    changes: list[Change],
    argvs: list[list[str]],
    existing: Collection[str],
    allow_paths: list[str],
    colliding: Collection[str] = (),
) -> list[tuple[str, str]]:
    """Return ``(path, reason)`` for each change outside the order's scope, in path byte order.

    ``argvs`` are the verify commands already split, and ``existing`` the arguments found at
    base; neither carries a leading ``./``. ``colliding`` is what ``colliding_paths`` found.
    """
    named = _command_named_paths(changes, argvs, existing)
    found = []
    for change in changes:
        # Protection is tested first: a protected test file is reported once, as protected.
        if change.path in colliding or _is_protected(change.path, named):
            reason = "protected_path_changed"
        elif _is_removed_test(change):
            reason = "test_removed"
        else:
            continue
        if not covers(allow_paths, change.path):
            found.append((change.path, reason))
    return sorted(
        found, key=lambda offence: offence[0].encode("utf-8", "surrogateescape")
    )


def colliding_paths(changes: list[Change], head_paths: list[str]) -> set[str]:
    """Changed paths that a checkout of head would merge with another spelling (FR-019).

    A file system that ignores case or Unicode form keeps one entry for both, so a new link
    or file can stand in for a protected directory without sharing its spelling. Only the
    head tree counts: a clash the base already had can still be changed to the same end.
    """
    spellings: dict[str, set[str]] = {}
    for path in head_paths:
        for prefix in _prefixes(path):
            spellings.setdefault(checkout_name(prefix), set()).add(prefix)
    return {
        change.path
        for change in changes
        if change.head_mode != ABSENT_MODE
        and any(
            len(spellings.get(checkout_name(prefix), ())) > 1
            for prefix in _prefixes(change.path)
        )
    }


def _prefixes(path: str) -> list[str]:
    """``a/b/c`` as ``a``, ``a/b`` and ``a/b/c``."""
    components = path.split("/")
    return ["/".join(components[:end]) for end in range(1, len(components) + 1)]


def checkout_name(path: str) -> str:
    """``path`` folded so that spellings a checkout may treat as one file compare equal."""
    return unicodedata.normalize(
        "NFD", unicodedata.normalize("NFD", path).casefold()
    )


def _command_named_paths(
    changes: list[Change], argvs: list[list[str]], existing: Collection[str]
) -> set[str]:
    """Arguments of the verify commands that name something at base (FR-004(b)), folded."""
    arguments = {checkout_name(argument) for argv in argvs for argument in argv}
    at_base = {checkout_name(path) for path in existing}
    # A command may spell a changed path in another case or Unicode form than the tree does.
    at_base.update(
        checkout_name(change.path)
        for change in changes
        if change.base_mode != ABSENT_MODE
    )
    return arguments & at_base


def _is_protected(path: str, named: set[str]) -> bool:
    folded = path.casefold()
    components = folded.split("/")
    return (
        not PROTECTED_COMPONENTS.isdisjoint(components)
        or folded in PROTECTED_ROOT_PATHS
        or folded.startswith(WORKFLOWS_DIRECTORY)
        or any(
            fnmatchcase(components[-1], pattern) for pattern in VERIFY_CONFIG_PATTERNS
        )
        or checkout_name(path) in named
    )


def _is_removed_test(change: Change) -> bool:
    """Whether a regular test file at base is no longer a regular file at head (FR-007)."""
    if not change.base_mode.startswith(REGULAR_FILE_MODE_PREFIX):
        return False
    if change.head_mode.startswith(REGULAR_FILE_MODE_PREFIX):
        return False
    *directories, name = change.path.split("/")
    return not TEST_DIRECTORIES.isdisjoint(directories) or any(
        fnmatchcase(name, pattern) for pattern in TEST_NAME_PATTERNS
    )


def covers(allow_paths: list[str], path: str) -> bool:
    """Whether an entry equals ``path`` or is a ``/``-terminated prefix of it (FR-008)."""
    return any(
        path.startswith(entry) if entry.endswith("/") else path == entry
        for entry in allow_paths
    )


def escape(text: str) -> str:
    """Return ``text`` as one token of printable ASCII (FR-012), not cut to any length.

    A surrogate left by ``surrogateescape`` decoding is written as the raw byte it stands for.
    """
    return "".join(
        chr(byte) if byte in UNESCAPED_BYTES else f"\\x{byte:02x}"
        for byte in text.encode("utf-8", "surrogateescape")
    )
