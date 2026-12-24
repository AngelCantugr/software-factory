"""Factory configuration: the data dir and its ``config.json`` (007 FR-003, FR-008, FR-009)."""

import json
import os
import pwd
import tempfile
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from software_factory.errors import FactoryError, ReasonCode

CONFIG_NAME = "config.json"
_KEYS = ("runner_home", "default_model", "artefact_root")


@dataclass(frozen=True)
class Config:
    """The factory settings; an absent setting is ``None``."""

    runner_home: str | None = None
    default_model: str | None = None
    artefact_root: str | None = None
    toolchain_dirs: tuple[str, ...] = ()


def pw_home() -> Path:
    """The user's home from the password database, never ``$HOME``."""
    return Path(pwd.getpwuid(os.getuid()).pw_dir)


def data_dir(environ: Mapping[str, str]) -> Path:
    """``$SF_HOME`` when set, else ``<password-database home>/.software-factory`` (never ``$HOME``)."""
    override = environ.get("SF_HOME")
    if override:
        return Path(override)
    return pw_home() / ".software-factory"


def _read(directory: Path) -> dict[str, object]:
    path = Path(directory) / CONFIG_NAME
    try:
        text = path.read_text()
    except FileNotFoundError:
        return {}
    except OSError:
        raise FactoryError(ReasonCode.INVALID_FIELD, field=CONFIG_NAME) from None
    try:
        data = json.loads(text)
    except ValueError:
        raise FactoryError(ReasonCode.INVALID_FIELD, field=CONFIG_NAME) from None
    if not isinstance(data, dict):
        raise FactoryError(ReasonCode.INVALID_FIELD, field=CONFIG_NAME)
    return data


def load(directory: Path) -> Config:
    """Read ``config.json``; a missing file or key is ``None``, a malformed file a fixed-code error.

    An absent `toolchain_dirs` is empty.
    """
    data = _read(directory)
    values = {k: data[k] if isinstance(data.get(k), str) else None for k in _KEYS}
    return Config(**values, toolchain_dirs=_toolchain_dirs(data))


def _toolchain_dirs(data: Mapping[str, object]) -> tuple[str, ...]:
    """The `toolchain_dirs` list; refused when malformed, so that no entry is silently dropped."""
    entries = data.get("toolchain_dirs", [])
    if isinstance(entries, list) and all(_is_path_text(entry) for entry in entries):
        return tuple(entries)
    raise FactoryError(ReasonCode.INVALID_FIELD, field="toolchain_dirs")


def _is_path_text(value: object) -> bool:
    if not isinstance(value, str) or not value or "\0" in value:
        return False
    try:
        value.encode()
    except UnicodeEncodeError:  # a lone surrogate cannot be hashed or printed
        return False
    return True


def write_missing(directory: Path, model: str | None) -> bool:
    """Add absent keys to ``config.json`` (0600, temp file and rename); True when it changed."""
    directory = Path(directory)
    data = _read(directory)
    wanted = {
        "runner_home": str(directory / "runner-home"),
        "artefact_root": str(directory / "artefacts"),
    }
    if model is not None:
        wanted["default_model"] = model
    additions = {k: v for k, v in wanted.items() if k not in data}
    if not additions:
        return False
    data.update(additions)

    directory.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=directory, prefix=".config-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w") as handle:
            json.dump(data, handle, indent=2)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(tmp, 0o600)
        os.replace(tmp, directory / CONFIG_NAME)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
    return True
