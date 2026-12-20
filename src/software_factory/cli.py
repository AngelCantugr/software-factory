"""The ``sf`` console script (FR-001): the repository's only entry point.

``main`` parses the command line (FR-002), looks the handler up in ``COMMANDS`` and prints the fixed
fields it returns (FR-006). Exit status: 0 success, 2 refusal with its code, 64 usage, 1 anything
else; no traceback or exception text is ever printed (FR-007).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import stat
import subprocess
import sys
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path

from software_factory import cli_dispatch, config, runner_home, user_settings
from software_factory.cli_codes import CliCode
from software_factory.core import OrderCore
from software_factory.errors import FactoryError, ReasonCode

EXIT_OK = 0
EXIT_OTHER = 1
EXIT_REFUSED = 2
EXIT_USAGE = 64

OPERATOR = cli_dispatch.OPERATOR
STORE_NAME = "factory.db"
DEFAULT_RUNNER = "claude@local"
MAX_SOURCE_BYTES = 256 * 1024
_URL = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*://")

# The clock handed to the core; ``None`` lets the core use UTC now. Tests and callers may inject one.
CLOCK: Callable[[], object] | None = None


class _UsageError(Exception):
    """A command line the parser rejected; carries the usage text to print."""

    def __init__(self, usage: str) -> None:
        super().__init__(usage)
        self.usage = usage


class _Parser(argparse.ArgumentParser):
    def error(self, message: str):  # noqa: ARG002 - the message is not printed, only the usage
        raise _UsageError(self.format_usage())


def _runners(data_dir: Path, settings: config.Config) -> dict[str, object]:
    """The runners this CLI can seal against; building one touches no file (the home may not exist yet)."""
    from software_factory.runners.claude_local import ClaudeLocalRunner

    runner = ClaudeLocalRunner(
        runner_home=settings.runner_home or data_dir / "runner-home",
        artefact_root=settings.artefact_root or data_dir / "artefacts",
        root=data_dir / runner_home.RUNNERS_DIR_NAME,
    )
    return {DEFAULT_RUNNER: runner}


def _core(settings: config.Config | None = None) -> OrderCore:
    """The composition root: data dir, config, store and runners. Only handlers call this, never ``main``."""
    data_dir = config.data_dir(os.environ)
    settings = settings if settings is not None else config.load(data_dir)
    return OrderCore(data_dir, _runners(data_dir, settings), clock=CLOCK)


def _git(*argv: str) -> str | None:
    """Stdout of a fixed-argument git call in the working directory, or None when it fails."""
    try:
        done = subprocess.run(["git", *argv], capture_output=True, text=True, check=True)  # noqa: S603, S607
    except (OSError, subprocess.CalledProcessError):
        return None
    return done.stdout


def _repository() -> tuple[str, str, bool]:
    """The working tree's root, its HEAD commit and whether it has uncommitted changes."""
    top = _git("rev-parse", "--show-toplevel")
    head = _git("rev-parse", "--verify", "HEAD")
    status = _git("status", "--porcelain", "--untracked-files=normal")
    if not top or not head or status is None:
        raise FactoryError(ReasonCode.INVALID_FIELD, field="repo")
    return top.strip(), head.strip(), bool(status.strip())


def _read_source(raw: str, root: str) -> str:
    """The text of a regular, non-symlink file inside the repository, at most 256 KiB."""
    if _URL.match(raw):
        raise FactoryError(CliCode.UNSUPPORTED_SOURCE)
    path = os.path.abspath(raw)
    real_root = os.path.realpath(root)
    if os.path.commonpath([path, real_root]) != real_root:
        raise FactoryError(CliCode.INVALID_SOURCE)
    try:
        info = os.lstat(path)
    except FileNotFoundError:
        raise FactoryError(CliCode.SOURCE_NOT_FOUND) from None
    except OSError:
        raise FactoryError(CliCode.INVALID_SOURCE) from None
    if not stat.S_ISREG(info.st_mode) or os.path.realpath(path) != path:
        raise FactoryError(CliCode.INVALID_SOURCE)
    if info.st_size > MAX_SOURCE_BYTES:
        raise FactoryError(CliCode.SOURCE_TOO_LARGE)
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
        with os.fdopen(fd, "rb") as handle:
            data = handle.read(MAX_SOURCE_BYTES + 1)
        if len(data) > MAX_SOURCE_BYTES:
            raise FactoryError(CliCode.SOURCE_TOO_LARGE)
        return data.decode("utf-8")
    except (OSError, UnicodeDecodeError):
        raise FactoryError(CliCode.INVALID_SOURCE) from None


def _order_new(args) -> Mapping[str, object]:
    """Freeze a draft at the working tree's HEAD; every check runs before the store is opened."""
    if not args.intent:
        raise FactoryError(ReasonCode.MISSING_FIELD, field="intent")
    if not args.verify or not all(args.verify):
        raise FactoryError(ReasonCode.MISSING_FIELD, field="verify")
    if args.brief is not None and not args.brief:
        raise FactoryError(ReasonCode.MISSING_FIELD, field="brief")
    if args.runner is not None and not args.runner:
        raise FactoryError(ReasonCode.MISSING_FIELD, field="runner")
    settings = config.load(config.data_dir(os.environ))
    model = args.model or settings.default_model
    if not model:
        raise FactoryError(ReasonCode.MISSING_FIELD, field="model")
    repo, base_sha, dirty = _repository()
    brief = args.brief if args.source_path is None else _read_source(args.source_path, repo)
    if not brief:
        raise FactoryError(ReasonCode.MISSING_FIELD, field="brief")
    launch_description: dict[str, object] = {"model": model}
    if args.time_limit is not None:  # recorded as given; the core's range check runs at seal
        launch_description["time_limit_seconds"] = args.time_limit
    order_id = _core(settings).create_order(
        OPERATOR,
        {
            "intent": args.intent,
            "brief": brief,
            "repo": repo,
            "base_sha": base_sha,
            "runner_id": DEFAULT_RUNNER if args.runner is None else args.runner,
            "launch_description": launch_description,
            "deliverable_predicate": {
                "min_commits_past_base": 1,
                "pr": "optional",
                "verify": [{"cmd": command, "expect": "0"} for command in args.verify],
            },
        },
    )
    return {
        "order_id": order_id,
        "status": "draft",
        "base_sha": base_sha,
        "uncommitted_changes": str(dirty).lower(),
    }


def _order_seal(args) -> Mapping[str, object]:
    request_hash = _core().seal_order(OPERATOR, args.order_id)
    return {"order_id": args.order_id, "status": "sealed", "request_hash": request_hash}


def _order_summary(args) -> Mapping[str, object]:
    """Look the order up through the core's public read; an unknown id is ORDER_NOT_FOUND."""
    order = _core().get_order(OPERATOR, args.order_id)
    return {"order_id": args.order_id, "status": order.get("status")}


_SignInRequired = cli_dispatch.SignInRequired


def _git_identity() -> dict[str, str]:
    """``user.name`` and ``user.email`` from the operator's global git config, when set."""
    identity = {}
    for key in ("user.name", "user.email"):
        value = _git("config", "--global", key)
        if value and value.strip():
            identity[key] = value.strip()
    return identity


def _runner_setup(args) -> Mapping[str, object]:
    """Create and populate the runner home, install the ask rule, prove sign-in (FR-004, FR-009)."""
    data_dir = config.data_dir(os.environ)
    pw_home = config.pw_home()
    result = runner_home.setup(data_dir, args.model, _git_identity())
    if result.code == ReasonCode.RUNNER_AUTH_MISSING and result.sign_in:
        raise _SignInRequired(result.sign_in)
    if result.code is not None:
        raise FactoryError(result.code, location=result.location)
    settings_changed = user_settings.install_ask_rule(pw_home)
    settings = config.load(data_dir)
    return {
        "runner_home": settings.runner_home or data_dir / runner_home.RUNNER_HOME_NAME,
        "default_model": settings.default_model,
        "user_settings_changed": str(settings_changed).lower(),
        "auth": result.auth,
    }


def _order_dispatch(args) -> Mapping[str, object]:
    """Run the dispatch gate, then the core's dispatch with the approval it produced (FR-004)."""
    data_dir = config.data_dir(os.environ)
    settings = config.load(data_dir)
    status, source = cli_dispatch.dispatch(_core(settings), args.order_id, settings, data_dir)
    return {"order_id": args.order_id, "status": status, "approval_source": source}


def _not_built(args) -> Mapping[str, object]:
    raise NotImplementedError


Handler = Callable[[argparse.Namespace], Mapping[str, object]]

COMMANDS: dict[tuple[str, str], Handler] = {
    ("order", "new"): _order_new,
    ("order", "seal"): _order_seal,
    ("order", "dispatch"): _order_dispatch,
    ("order", "status"): _order_summary,
    ("order", "teardown"): _order_summary,
    ("order", "cancel"): _order_summary,
    ("order", "list"): _not_built,
    ("report", "week"): _not_built,
    ("runner", "setup"): _runner_setup,
}


def _build_parser() -> argparse.ArgumentParser:
    parser = _Parser(prog="sf")
    groups = parser.add_subparsers(dest="group", required=True, parser_class=_Parser)

    def leaf(subparsers, verb: str) -> argparse.ArgumentParser:
        sub = subparsers.add_parser(verb)
        sub.add_argument("--json", action="store_true", dest="json")
        return sub

    order = groups.add_parser("order").add_subparsers(dest="verb", required=True, parser_class=_Parser)
    new = leaf(order, "new")
    new.add_argument("--intent")
    source = new.add_mutually_exclusive_group(required=True)
    source.add_argument("--brief")
    source.add_argument("--from", dest="source_path")
    new.add_argument("--runner")
    new.add_argument("--model")
    new.add_argument("--verify", nargs="+")
    new.add_argument("--time-limit", type=int)
    for verb in ("seal", "dispatch", "status", "teardown", "cancel"):
        leaf(order, verb).add_argument("order_id")
    listing = leaf(order, "list")
    listing.add_argument("--repo")
    listing.add_argument("--status")

    report = groups.add_parser("report").add_subparsers(dest="verb", required=True, parser_class=_Parser)
    leaf(report, "week")
    runner = groups.add_parser("runner").add_subparsers(dest="verb", required=True, parser_class=_Parser)
    leaf(runner, "setup").add_argument("--model")
    return parser


def _plain(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, (dict, list, tuple)):
        return json.dumps(value, separators=(",", ":"), sort_keys=True)
    return str(value)


def _print(fields: Mapping[str, object], as_json: bool, stream) -> None:
    if as_json:
        stream.write(json.dumps(dict(fields)) + "\n")
    else:
        for key, value in fields.items():
            stream.write(f"{key}={_plain(value)}\n")


def main(argv: Sequence[str] | None = None) -> int:
    """Run one ``sf`` command; return the process exit code."""
    args = list(sys.argv[1:] if argv is None else argv)
    try:
        parsed = _build_parser().parse_args(args)
    except _UsageError as usage:
        sys.stderr.write(usage.usage)
        return EXIT_USAGE
    except SystemExit as done:  # -h/--help
        return done.code if isinstance(done.code, int) else EXIT_OK
    try:
        fields = COMMANDS[(parsed.group, parsed.verb)](parsed)
    except FactoryError as refusal:
        refused: dict[str, object] = {"code": refusal.code.value}
        if refusal.field:
            refused["field"] = refusal.field
        sign_in = getattr(refusal, "sign_in", None)
        if sign_in and parsed.json:
            refused["sign_in"] = sign_in
        _print(refused, parsed.json, sys.stdout)
        if sign_in and not parsed.json:
            sys.stdout.write(sign_in + "\n")
        return EXIT_REFUSED
    except Exception:  # noqa: BLE001 - never print exception text (FR-007)
        _print({"error": "failed"}, parsed.json, sys.stdout)
        return EXIT_OTHER
    _print(fields, parsed.json, sys.stdout)
    return EXIT_OK
