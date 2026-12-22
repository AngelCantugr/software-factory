"""User-scope Claude Code settings: the R5 conflict list, the scan and the ask-rule install (007 FR-004)."""

import contextlib
import json
import os
import stat
import tempfile
from collections.abc import Iterable
from pathlib import Path
from types import SimpleNamespace

from software_factory.cli_codes import CliCode
from software_factory.errors import FactoryError, ReasonCode

ASK_RULE = "Bash(sf order dispatch:*)"
REPO_SETTINGS = (Path(".claude") / "settings.json", Path(".claude") / "settings.local.json")
SETTINGS_RELATIVE = REPO_SETTINGS[0]

# research.md R5 "What counts as a conflict": allows matching the dispatch command, then the wrapper and
# interpreter allows that could run it without a prompt.
CONFLICTING_ALLOWS = frozenset(
    {
        "Bash",
        "Bash(*)",
        "Bash(sf:*)",
        "Bash(sf order:*)",
        ASK_RULE,
        "Bash(uv:*)",
        "Bash(uv run:*)",
        "Bash(uvx:*)",
        "Bash(env:*)",
        "Bash(bash:*)",
        "Bash(sh:*)",
        "Bash(zsh:*)",
        "Bash(python:*)",
        "Bash(python3:*)",
        "Bash(xargs:*)",
        "Bash(exec:*)",
        "Bash(nohup:*)",
        "Bash(timeout:*)",
        "Bash(command:*)",
    }
)


def conflicts(rules: Iterable[object]) -> list[str]:
    """The members of ``rules`` that R5 counts as a conflicting ``allow``."""
    return [rule for rule in rules if isinstance(rule, str) and rule in CONFLICTING_ALLOWS]


def _rules(data: object, kind: str) -> list[object]:
    permissions = data.get("permissions") if isinstance(data, dict) else None
    rules = permissions.get(kind) if isinstance(permissions, dict) else None
    return rules if isinstance(rules, list) else []


def _load(path: Path) -> object:
    """The parsed JSON of ``path``; ``None`` when it is absent or unreadable."""
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return None


def scan(pw_home: Path | str, repo: Path | str) -> SimpleNamespace:
    """Whether the user-scope file holds the ask rule and whether any scope holds a conflicting allow."""
    user = _load(Path(pw_home) / SETTINGS_RELATIVE)
    scopes = [user, *(_load(Path(repo) / relative) for relative in REPO_SETTINGS)]
    return SimpleNamespace(
        ask_rule_present=ASK_RULE in _rules(user, "ask"),
        conflicting_allow=any(conflicts(_rules(data, "allow")) for data in scopes),
    )


def _after_read(path: Path) -> None:
    """Seam between the first read and the re-read that guards the rename; a no-op."""


def _read(path: Path) -> bytes | None:
    try:
        return path.read_bytes()
    except FileNotFoundError:
        return None


def install_ask_rule(pw_home: Path | str) -> bool:
    """Merge the ask rule into the user-scope file; True when the file changed.

    A symlinked file is only read: it is accepted when it already holds the rule, never written through.
    """
    path = Path(pw_home) / SETTINGS_RELATIVE
    try:
        raw = _read(path)
    except OSError:
        if path.is_symlink():  # a link loop or a link to a directory
            raise FactoryError(CliCode.USER_SETTINGS_LINKED) from None
        raise
    if raw is None:
        data: dict = {}
    else:
        try:
            data = json.loads(raw)
        except ValueError:
            raise FactoryError(ReasonCode.INVALID_FIELD, field=path.name) from None
        if not isinstance(data, dict):
            raise FactoryError(ReasonCode.INVALID_FIELD, field=path.name)
    if conflicts(_rules(data, "allow")):
        raise FactoryError(CliCode.PROMPT_RULE_CONFLICT)
    if ASK_RULE in _rules(data, "ask"):
        return False
    if path.is_symlink():  # a dangling link reads as absent and is refused here too
        raise FactoryError(CliCode.USER_SETTINGS_LINKED)
    permissions = data.setdefault("permissions", {})
    if not isinstance(permissions, dict):
        raise FactoryError(ReasonCode.INVALID_FIELD, field=path.name)
    ask = permissions.setdefault("ask", [])
    if not isinstance(ask, list):
        raise FactoryError(ReasonCode.INVALID_FIELD, field=path.name)
    ask.append(ASK_RULE)

    _after_read(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".settings-")
    try:
        with os.fdopen(fd, "w") as handle:
            handle.write(json.dumps(data, indent=2) + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        try:
            mode = stat.S_IMODE(path.stat().st_mode) if raw is not None else 0o600
        except FileNotFoundError:
            raise FactoryError(CliCode.USER_SETTINGS_CHANGED) from None
        os.chmod(tmp, mode)
        if _read(path) != raw:
            raise FactoryError(CliCode.USER_SETTINGS_CHANGED)
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(tmp)
        raise
    return True
