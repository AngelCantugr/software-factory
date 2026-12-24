"""Launch-argument validation for the claude-local runner (FR-004, FR-005, FR-006, FR-007, FR-011)."""

import json
import os
import re
import string
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass
from pathlib import PurePosixPath

from software_factory.runners._proc import RunnerError

ENV_ALLOWLIST = ("PATH", "HOME", "USER")
# The session's own settings file (FR-011).
SETTINGS_FILE = "settings.json"
# The session gets no shell (009 FR-013), and no self-scheduling tool because a session that ends
# its turn is read as finished.
_DENIED_TOOLS = ("Bash", "Bash(sf:*)", "Bash(git push:*)", "CronCreate", "Monitor", "ScheduleWakeup")
# The first characters of the names that a denial of "every other name" covers. Lower case only:
# the rules may be matched ignoring case, and must never take in the name that is left out.
_NAME_CHARACTERS = string.ascii_lowercase + string.digits + "._-"
_ORDER_NAME = re.compile(r"(ord_)([0-9a-f]+)")
_HEX_DIGITS = "0123456789abcdef"
_PATTERN_CHARACTERS = re.compile(r"([*?\[\]\\])")
# A session id as the CLI lists it, which is also the handle the runner returns.
SESSION_ID = re.compile(r"[0-9a-f]{8}")
# An order's checkout is <root>/<order_id>/<CHECKOUT_DIR>.
CHECKOUT_DIR = "work"
ALLOWED_PERMISSION_MODES = frozenset({"acceptEdits", "dontAsk", "plan"})
# Below Linux's 128 KiB single-argument limit (research.md R4b).
MAX_BRIEF_BYTES = 100 * 1024
_ARG_KEYS = frozenset({"brief", "repo", "base_sha", "branch", "permission_mode"})
_SAFE_ORDER_ID = re.compile(r"[A-Za-z0-9_][A-Za-z0-9._-]*")
_BASE_SHA = re.compile(r"[0-9a-f]{40}")
_FULL_MODEL_ID = re.compile(r"claude-[a-z0-9]+(?:-[a-z0-9]+)+")


@dataclass(frozen=True)
class LaunchArgs:
    """Sealed, validated launch values."""

    model: str
    brief: str
    repo: str
    base_sha: str
    branch: str
    permission_mode: str


def _non_empty_str(value: object) -> bool:
    return isinstance(value, str) and value != ""


def is_safe_order_id(order_id: object) -> bool:
    """True if ``order_id`` is one safe path component (shared by launch and lookup)."""
    return isinstance(order_id, str) and _SAFE_ORDER_ID.fullmatch(order_id) is not None


def _valid(order_id: object, launch_description: object) -> bool:
    if not is_safe_order_id(order_id):
        return False
    if not isinstance(launch_description, Mapping):
        return False
    args = launch_description.get("args")
    if not isinstance(args, Mapping) or set(args) != _ARG_KEYS:
        return False
    model = launch_description.get("model")
    if not (isinstance(model, str) and _FULL_MODEL_ID.fullmatch(model)):
        return False
    brief = args["brief"]
    if (
        not _non_empty_str(brief)
        or "\0" in brief
        or len(brief.encode("utf-8", "surrogatepass")) > MAX_BRIEF_BYTES
    ):
        return False
    repo = args["repo"]
    if not (_non_empty_str(repo) and PurePosixPath(repo).is_absolute()):
        return False
    base_sha = args["base_sha"]
    if not (isinstance(base_sha, str) and _BASE_SHA.fullmatch(base_sha)):
        return False
    if args["branch"] != f"factory/{order_id}":
        return False
    mode = args["permission_mode"]
    return isinstance(mode, str) and mode in ALLOWED_PERMISSION_MODES


def parse_launch_args(order_id: str, launch_description: object) -> LaunchArgs:
    """Validate a sealed ``launch_description`` and return frozen ``LaunchArgs``.

    Any violation raises a bare ``RunnerError`` (no args, no chain).
    """
    if not _valid(order_id, launch_description):
        raise RunnerError()
    assert isinstance(launch_description, Mapping)
    args = launch_description["args"]
    return LaunchArgs(
        model=launch_description["model"],
        brief=args["brief"],
        repo=args["repo"],
        base_sha=args["base_sha"],
        branch=args["branch"],
        permission_mode=args["permission_mode"],
    )


def _literal(path: str) -> str:
    """``path`` as a rule pattern that matches only itself."""
    return _PATTERN_CHARACTERS.sub(r"\\\1", path)


def _other_names(name: str) -> Iterator[str]:
    """Patterns for the siblings of ``name``; a deny rule cannot say "all but one".

    They leave out what shares ``name``'s first character, except among order ids, where every
    other id is covered, those of orders not yet placed too.
    """
    yield from (f"{first}*" for first in _NAME_CHARACTERS if first != name[0].lower())
    if match := _ORDER_NAME.fullmatch(name):
        prefix, digits = match.groups()
        for index, own in enumerate(digits):
            yield from (f"{prefix}{digits[:index]}{other}*" for other in _HEX_DIGITS if other != own)


def _read_denials(path: str, checkout: str) -> Iterator[str]:
    """Rules denying reads of ``path``, all of it but the way to ``checkout`` if that is inside."""
    real, real_checkout = os.path.realpath(path), os.path.realpath(checkout)
    inside = real_checkout.startswith(real.rstrip("/") + "/")
    way = os.path.relpath(real_checkout, real).split(os.sep) if inside else []
    for spelling in dict.fromkeys((os.path.abspath(path), real)):
        directory = _literal(spelling).rstrip("/")
        if not way:
            patterns = [directory]
        else:
            patterns = []
            for name in way:
                patterns.extend(f"{directory}/{other}" for other in _other_names(name))
                directory = f"{directory}/{_literal(name)}"
        for pattern in patterns:
            # A leading "//" is the filesystem's root; one "/" would be the settings' directory.
            yield f"Read(/{pattern})"
            yield f"Read(/{pattern}/**)"


def settings_bytes(*, checkout: str | os.PathLike[str], denied: Iterable) -> bytes:
    """The session's settings file (FR-011, 009 FR-013), as hashing.py canonicalises it.

    Under `dontAsk` anything not allowed is refused at once: edits only inside the checkout (a
    leading `/` is this file's directory, and an Edit rule covers every file-writing tool). Each
    path in ``denied`` is closed to reads; a denial cannot be undone by an allowance, so one that
    holds the checkout is denied around it.
    """
    reads = [
        rule
        for path in denied
        for rule in _read_denials(os.fspath(path), os.fspath(checkout))
    ]
    return json.dumps(
        {
            "permissions": {
                "allow": ["Edit(/work/**)"],
                "deny": [*_DENIED_TOOLS, *dict.fromkeys(reads)],
            }
        },
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8", "surrogateescape")


def build_env(environ: Mapping[str, str]) -> dict[str, str]:
    """Return only the allowlisted variables that are set in ``environ`` (FR-006)."""
    return {name: environ[name] for name in ENV_ALLOWLIST if name in environ}


def build_runner_env(environ: Mapping[str, str], runner_home: str) -> dict[str, str]:
    """The allowlisted variables with ``HOME`` replaced by the runner home (research R11)."""
    return {**build_env(environ), "HOME": runner_home}


def build_launch_env(environ: Mapping[str, str], runner_home: str) -> dict[str, str]:
    """``build_runner_env`` plus the runner-context marker, for the ``--bg`` call only."""
    return {**build_runner_env(environ, runner_home), "SF_RUNNER_CONTEXT": "1"}
