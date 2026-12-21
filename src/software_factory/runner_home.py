"""Runner home: FR-010 check, credentials check, auth probe and setup (007 FR-004, FR-008 to FR-010).

Every refusal is a ``Refusal`` carrying only a fixed code and, for an unsafe home, the location. No
probe output is ever kept: the probe's stdout and stderr are matched and then dropped.
"""

import json
import os
import pwd
import stat
import subprocess
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from software_factory import config
from software_factory.cli_codes import CliCode
from software_factory.errors import FactoryError, ReasonCode

# FR-010: credential locations that must not exist in the runner home.
FR010_LOCATIONS = (
    ".ssh",
    ".config/gh",
    ".git-credentials",
    ".netrc",
    ".aws",
    ".config/gcloud",
    ".azure",
    ".kube",
    ".docker/config.json",
    ".npmrc",
    ".pypirc",
)

RUNNER_HOME_NAME = "runner-home"
CREDENTIALS_RELATIVE = Path(".claude") / ".credentials.json"
OWNER_ONLY = 0o600

PROBE_PROMPT = "Reply with exactly the word READY."
PROBE_TIMEOUT_SECONDS = 60
PROBE_READY = "READY"
AUTH_FAILURE_MATCHERS = ("API Error: 401", "Failed to authenticate", "Not logged in")

SIGN_IN_TEMPLATE = (
    "HOME={home} claude        # sign in when asked, then /exit\n"
    '                          # if macOS shows "Keychain Not Found", click Cancel, '
    'never "Reset To Defaults"'
)

RUNNERS_DIR_NAME = "runners"


@dataclass(frozen=True)
class Refusal:
    """A refusal: a fixed code and, for an unsafe home, the offending location."""

    code: ReasonCode | CliCode
    location: str | None = None


@dataclass(frozen=True)
class SetupResult:
    """The outcome of ``setup``: ``code`` is ``None`` and ``auth`` ``"ok"`` on success."""

    code: ReasonCode | CliCode | None
    auth: str | None
    changed: bool
    location: str | None = None
    sign_in: str | None = None


def check(home: Path | str | None) -> Refusal | None:
    """None when ``home`` is a set, existing directory holding none of the FR-010 locations."""
    if home is None:
        return Refusal(ReasonCode.RUNNER_HOME_UNSET)
    home = Path(home)
    if not home.is_dir():
        return Refusal(ReasonCode.RUNNER_HOME_UNSET)
    for location in FR010_LOCATIONS:
        try:
            os.lstat(home / location)
        except OSError:
            continue
        return Refusal(ReasonCode.RUNNER_HOME_UNSAFE, location=location)
    return None


def check_credentials(home: Path | str) -> Refusal | None:
    """None when the credentials file is a regular file with mode 0600; never changes the mode."""
    try:
        st = os.lstat(Path(home) / CREDENTIALS_RELATIVE)
    except OSError:
        return Refusal(ReasonCode.RUNNER_AUTH_MISSING)
    if not stat.S_ISREG(st.st_mode) or stat.S_IMODE(st.st_mode) != OWNER_ONLY:
        return Refusal(ReasonCode.RUNNER_AUTH_MISSING)
    return None


def _launch_environment(home: Path) -> dict[str, str]:
    user = os.environ.get("USER") or pwd.getpwuid(os.getuid()).pw_name
    return {
        "PATH": os.environ.get("PATH", ""),
        "USER": user,
        "HOME": str(home),
        "SF_RUNNER_CONTEXT": "1",
    }


def probe(
    home: Path | str, model: str, timeout: float = PROBE_TIMEOUT_SECONDS
) -> Refusal | None:
    """Run the real auth probe; None when the runner answers READY, else a code-only refusal."""
    home = Path(home)
    command = [
        "claude",
        "-p",
        *(["--model", model] if model else []),
        "--setting-sources",
        "",
        "--strict-mcp-config",
        "--permission-mode",
        "dontAsk",
        PROBE_PROMPT,
    ]
    try:
        done = subprocess.run(
            command,
            env=_launch_environment(home),
            cwd=home,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return Refusal(CliCode.RUNNER_PROBE_FAILED)
    text = f"{done.stdout}\n{done.stderr}"
    if any(matcher in text for matcher in AUTH_FAILURE_MATCHERS):
        return Refusal(ReasonCode.RUNNER_AUTH_MISSING)
    if done.returncode == 0 and PROBE_READY in done.stdout:
        return None
    return Refusal(CliCode.RUNNER_PROBE_FAILED)


def _write_if_changed(path: Path, content: str) -> bool:
    """Write ``content`` (0600) unless the file already holds exactly it; True when written."""
    try:
        if path.read_text() == content:
            return False
    except OSError:
        pass
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, OWNER_ONLY)
    with os.fdopen(fd, "w") as handle:
        handle.write(content)
    path.chmod(OWNER_ONLY)
    return True


def _gitconfig_text(identity: Mapping[str, str]) -> str:
    def quoted(value: str) -> str:
        return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'

    lines = ["[user]"]
    for key in ("name", "email"):
        value = identity.get(f"user.{key}")
        if value:
            lines.append(f"\t{key} = {quoted(value)}")
    return "\n".join(lines) + "\n"


def _first_run_state(home: Path, factory_root: Path) -> bool:
    """Merge the onboarding and factory-root trust flags into ``.claude.json``; True if written."""
    path = home / ".claude.json"
    try:
        data = json.loads(path.read_text())
    except FileNotFoundError:
        data = {}
    except (OSError, ValueError):
        raise FactoryError(ReasonCode.INVALID_FIELD, field=".claude.json") from None
    if not isinstance(data, dict):
        raise FactoryError(ReasonCode.INVALID_FIELD, field=".claude.json")
    data["hasCompletedOnboarding"] = True
    projects = data.get("projects")
    if not isinstance(projects, dict):
        projects = data["projects"] = {}
    entry = projects.get(str(factory_root))
    if not isinstance(entry, dict):
        entry = projects[str(factory_root)] = {}
    entry["hasTrustDialogAccepted"] = True
    return _write_if_changed(path, json.dumps(data, indent=2))


def _create_home(home: Path) -> bool:
    changed = not home.is_dir()
    home.mkdir(parents=True, exist_ok=True)
    if stat.S_IMODE(home.stat().st_mode) != 0o700:
        home.chmod(0o700)
        changed = True
    return changed


def _repair_credentials_mode(home: Path) -> bool:
    """Set a regular credentials file to 0600; True when the mode was changed."""
    path = home / CREDENTIALS_RELATIVE
    try:
        st = os.lstat(path)
    except OSError:
        return False
    if stat.S_ISREG(st.st_mode) and stat.S_IMODE(st.st_mode) != OWNER_ONLY:
        path.chmod(OWNER_ONLY)
        return True
    return False


def setup(
    data_dir: Path | str, model: str | None, git_identity: Mapping[str, str]
) -> SetupResult:
    """Create and populate the runner home, then prove sign-in with the real probe (FR-009)."""
    data_dir = Path(data_dir)
    configured = config.load(data_dir).runner_home
    home = Path(configured) if configured else data_dir / RUNNER_HOME_NAME
    if home.exists() or home.is_symlink():
        refusal = check(home)
        if refusal is not None and refusal.code == ReasonCode.RUNNER_HOME_UNSAFE:
            return SetupResult(refusal.code, None, False, location=refusal.location)

    changed = _create_home(home)
    changed |= config.write_missing(data_dir, model)
    changed |= _write_if_changed(home / ".gitconfig", _gitconfig_text(git_identity))
    changed |= _first_run_state(
        home, Path(os.path.realpath(data_dir / RUNNERS_DIR_NAME))
    )

    if not (home / CREDENTIALS_RELATIVE).is_file() or (home / CREDENTIALS_RELATIVE).is_symlink():
        return SetupResult(
            ReasonCode.RUNNER_AUTH_MISSING,
            None,
            changed,
            sign_in=SIGN_IN_TEMPLATE.format(home=home),
        )
    changed |= _repair_credentials_mode(home)

    effective_model = model or config.load(data_dir).default_model or ""
    refusal = probe(home, effective_model)
    if refusal is not None:
        return SetupResult(refusal.code, None, changed)
    return SetupResult(None, "ok", changed)
