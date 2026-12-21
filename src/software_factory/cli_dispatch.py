"""The gate in front of ``sf order dispatch``: every check that runs before the core is called (007 FR-004).

The order is fixed by contracts/cli.md: read the sealed hash (step 0), refuse inside a runner (1), check the
runner home and the auth probe (2), then take the approval from the Claude Code ``ask`` prompt (3) or from
the operator's terminal (4). A refusal here raises before the core is asked, so nothing is recorded and the
approval is not consumed; the one exception is a non-``sealed`` order, whose refusal is the core's own.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from software_factory import config, runner_home, user_settings
from software_factory.cli_codes import CliCode
from software_factory.core import OrderCore
from software_factory.errors import FactoryError, ReasonCode
from software_factory.runners import claude_local_control
from software_factory.runners._proc import RunnerError

OPERATOR = "operator"
SOURCE_PROMPT = "operator_prompt"
SOURCE_TERMINAL = "operator_terminal"
HASH_DIGITS = 12
GIT_TIMEOUT_SECONDS = 10
NOT_A_REPOSITORY_EXIT = 128
NOT_A_REPOSITORY_TEXT = "not a git repository"


class SignInRequired(FactoryError):
    """RUNNER_AUTH_MISSING carrying the one sign-in step to print after the code."""

    def __init__(self, sign_in: str) -> None:
        super().__init__(ReasonCode.RUNNER_AUTH_MISSING)
        self.sign_in = sign_in


def _claude_code() -> bool:
    return os.environ.get("CLAUDECODE") == "1"


def _ancestor_under(root: Path) -> bool:
    """Whether any ancestor process works under ``root``; an unreadable ancestry is no marker."""
    roots = {root, Path(os.path.realpath(root))}
    try:
        lineage, _complete = claude_local_control._own_lineage()  # noqa: SLF001 - the shared ancestry walk
        directories = (
            claude_local_control._lsof_directories(dict(os.environ))  # noqa: SLF001
            if sys.platform == "darwin"
            else claude_local_control._proc_directories()  # noqa: SLF001
        )
    except (RunnerError, OSError):
        return False
    return any(
        Path(directory).is_relative_to(candidate)
        for pid, directory in directories.items()
        if pid in lineage
        for candidate in roots
    )


def check_runner_markers(data_dir: Path) -> None:
    """Step 1: refuse RUNNER_CONTEXT when this process looks like it runs inside a runner."""
    home_differs = os.environ.get("HOME") is None or Path(os.environ["HOME"]) != config.pw_home()
    if (
        os.environ.get("SF_RUNNER_CONTEXT")
        or home_differs
        or _ancestor_under(data_dir / runner_home.RUNNERS_DIR_NAME)
    ):
        raise FactoryError(CliCode.RUNNER_CONTEXT)


def check_runner_home(settings: config.Config) -> None:
    """Step 2: the configured runner home is present and safe, and the real auth probe answers."""
    home = settings.runner_home
    refusal = runner_home.check(home)
    if refusal is not None:
        raise FactoryError(refusal.code, location=refusal.location)
    refusal = runner_home.probe(home, settings.default_model or "")
    if refusal is None:
        return
    if refusal.code == ReasonCode.RUNNER_AUTH_MISSING:
        raise SignInRequired(runner_home.SIGN_IN_TEMPLATE.format(home=home))
    raise FactoryError(refusal.code)


def _repository_root() -> Path:
    """The git top level of the working directory; the working directory itself outside a repository.

    Only git's own "not a git repository" answer (exit 128) makes the working directory the scanned
    scope. Any other failure (git missing, timing out, refusing the directory) leaves the repository
    unscanned, so it refuses PROMPT_RULE_MISSING rather than let a conflicting ``allow`` go unseen.
    """
    cwd = Path.cwd()
    try:
        done = subprocess.run(  # noqa: S603 - fixed argv, no shell
            ["git", "rev-parse", "--show-toplevel"],  # noqa: S607
            cwd=cwd, capture_output=True, text=True, check=True, timeout=GIT_TIMEOUT_SECONDS,
        )
    except subprocess.CalledProcessError as failed:
        if failed.returncode == NOT_A_REPOSITORY_EXIT and NOT_A_REPOSITORY_TEXT in str(failed.stderr):
            return cwd
        raise FactoryError(CliCode.PROMPT_RULE_MISSING) from None
    except (OSError, subprocess.SubprocessError):
        raise FactoryError(CliCode.PROMPT_RULE_MISSING) from None
    top = done.stdout.strip()
    if not top:
        raise FactoryError(CliCode.PROMPT_RULE_MISSING)
    return Path(top)


def check_prompt_rule() -> None:
    """Step 3: the user-scope ``ask`` rule is installed and no scope holds a conflicting ``allow``."""
    found = user_settings.scan(config.pw_home(), repo=_repository_root())
    if not found.ask_rule_present or found.conflicting_allow:
        raise FactoryError(CliCode.PROMPT_RULE_MISSING)


def confirm_on_terminal(order_id: str, request_hash: str) -> None:
    """Step 4: show the order id and the hash's first 12 hex digits; the typed line must be the order id."""
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        raise FactoryError(CliCode.PROMPT_REQUIRED)
    digits = request_hash.rpartition(":")[2][:HASH_DIGITS]
    sys.stdout.write(f"Dispatch {order_id} (request {digits}). Type the order id to approve:\n")
    sys.stdout.flush()
    if sys.stdin.readline().rstrip("\r\n") != order_id:
        raise FactoryError(CliCode.PROMPT_REQUIRED)


def dispatch(core: OrderCore, order_id: str, settings: config.Config, data_dir: Path) -> tuple[str, str]:
    """Run steps 0 to 5; returns the dispatched order's status and the approval source."""
    request_hash = core.sealed_hash(OPERATOR, order_id)
    check_runner_markers(data_dir)
    source = SOURCE_PROMPT if _claude_code() else SOURCE_TERMINAL
    if request_hash is not None:
        check_runner_home(settings)
        if _claude_code():
            check_prompt_rule()
        else:
            confirm_on_terminal(order_id, request_hash)
    status = core.dispatch(OPERATOR, order_id, {"request_hash": request_hash, "source": source})
    return status, source
