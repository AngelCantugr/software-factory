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
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path

from software_factory import (
    cli_dispatch,
    cli_report,
    config,
    confinement,
    runner_home,
    user_settings,
)
from software_factory.cli_codes import CliCode
from software_factory.core import OrderCore
from software_factory.errors import FactoryError, ReasonCode
from software_factory.scope import allow_paths_problem, escape
from software_factory.verifiers.local_git import LocalGitVerifier

EXIT_OK = 0
EXIT_OTHER = 1
EXIT_REFUSED = 2
EXIT_USAGE = 64

OPERATOR = cli_dispatch.OPERATOR
CORE = "core"  # the only actor `resolve` and `observe_order` accept
VERIFY_ROOT_NAME = "verify"
STORE_NAME = "factory.db"
DEFAULT_RUNNER = "claude@local"
MAX_SOURCE_BYTES = 256 * 1024
MAX_SCOPE_LINES = 10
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
    home = settings.runner_home or data_dir / runner_home.RUNNER_HOME_NAME
    factory_dirs = (home, settings.artefact_root or data_dir / "artefacts")
    verifier = LocalGitVerifier(
        data_dir / VERIFY_ROOT_NAME,
        runner_home=home,
        confinement=confinement,
        denied=(data_dir, *factory_dirs),
    )
    return OrderCore(
        data_dir,
        _runners(data_dir, settings),
        clock=CLOCK,
        verifier=verifier,
        toolchain_dirs=settings.toolchain_dirs,
        protected_dirs=factory_dirs,
    )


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


class _EntryList(list):
    """Escaped entries: plain output lists them space separated (``[]`` when empty), ``--json`` as an array.

    JSON rendering in plain output would double every backslash of the escapes.
    """


def _toolchain_field(toolchain_dirs: Sequence[str]) -> object:
    return _EntryList(map(escape, toolchain_dirs)) or "none"


def _check_allow_paths(entries: list[str], base_sha: str) -> None:
    """Refuse a value FR-009 refuses, or a directory at ``base_sha`` named without a trailing ``/``."""
    # The value check runs first: git cannot take a NUL, and it reads ``./`` as relative to the working directory.
    if allow_paths_problem(entries) or any(
        # ``<commit>:<path>`` is read from the repository's root, whatever directory ``sf`` runs in.
        not entry.endswith("/") and _git("cat-file", "-t", f"{base_sha}:{entry}") == "tree\n"
        for entry in entries
    ):
        raise FactoryError(ReasonCode.INVALID_FIELD, field="allow_paths")


def _order_new(args) -> Mapping[str, object]:
    """Freeze a draft at the working tree's HEAD; every refusal comes before the order is created."""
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
    core = _core(settings)  # opens the store; the refusals below still create no order or event
    if args.report is None or not args.report.strip():
        raise FactoryError(ReasonCode.MISSING_FIELD, field="report")
    repo, base_sha, dirty = _repository()
    brief = args.brief if args.source_path is None else _read_source(args.source_path, repo)
    if not brief:
        raise FactoryError(ReasonCode.MISSING_FIELD, field="brief")
    _check_allow_paths(args.allow_path, base_sha)
    # What `claude@local` launches with (004 data-model "Launch args"); seal adds `branch`, which needs the order id.
    launch_args = {"brief": brief, "repo": repo, "base_sha": base_sha, "permission_mode": "dontAsk"}
    launch_description: dict[str, object] = {"model": model, "args": launch_args}
    if args.time_limit is not None:  # recorded as given; the core's range check runs at seal
        launch_description["time_limit_seconds"] = args.time_limit
    order_id = core.create_order(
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
                "tasks": [],
                "report_path": args.report,
                "verify": [{"cmd": command, "expect": "0"} for command in args.verify],
                "allow_paths": args.allow_path,
            },
        },
    )
    return {
        "order_id": order_id,
        "status": "draft",
        "base_sha": base_sha,
        "uncommitted_changes": str(dirty).lower(),
        "allow_paths": _EntryList(map(escape, args.allow_path)),
        "toolchain_dirs": _toolchain_field(settings.toolchain_dirs),
    }


def _order_seal(args) -> Mapping[str, object]:
    settings = config.load(config.data_dir(os.environ))
    core = _core(settings)
    request_hash = core.seal_order(OPERATOR, args.order_id)
    return {
        "order_id": args.order_id,
        "status": "sealed",
        "request_hash": request_hash,
        # Read back from the sealed request, so the operator sees what was sealed, not what the draft says.
        "allow_paths": _EntryList(core.get_allow_paths(OPERATOR, args.order_id)),
        # The very list the core was built with, and so the one it sealed.
        "toolchain_dirs": _toolchain_field(settings.toolchain_dirs),
    }


_SignInRequired = cli_dispatch.SignInRequired


class _Refused(FactoryError):
    """A refusal that also prints the order's fields after its code (exit 2, FR-006)."""

    def __init__(self, code: ReasonCode, fields: Mapping[str, object]) -> None:
        super().__init__(code)
        self.fields = dict(fields)


class _Rows(dict):
    """A handler result that prints one line of space-separated ``key=value`` pairs per row."""

    def __init__(self, rows: Sequence[Mapping[str, object]]) -> None:
        super().__init__()
        self.rows = [dict(row) for row in rows]


# Statuses whose session is torn down by a status call, and the launch reasons that need `sf runner setup`.
_TEARDOWN_STATUSES = frozenset({"delivered", "partial", "failed", "cancelled"})
_SETUP_REASONS = frozenset({ReasonCode.RUNNER_HOME_UNSET, ReasonCode.RUNNER_HOME_UNSAFE, ReasonCode.RUNNER_AUTH_MISSING})
_VERIFY_BUSY = frozenset({ReasonCode.STORE_BUSY, ReasonCode.VERIFY_IN_PROGRESS})
_CANCEL_TEARDOWN_CODES = frozenset(
    {ReasonCode.TRANSCRIPT_NOT_SAVED, ReasonCode.STOP_UNCONFIRMED, ReasonCode.TEARDOWN_INCOMPLETE}
)


# What to do about a run that could not be judged, per contracts/cli-output.md (009).
_UNJUDGED_NEXT = {
    ReasonCode.CONFINEMENT_UNAVAILABLE: "run_sf_outside_sandbox",
    ReasonCode.PROCESSES_LEFT: "retry",
}


def _verify_finished(core: OrderCore, order_id: str) -> ReasonCode | None:
    """Verify a run that finished; busy or in progress is another caller's work, so status just re-reads.

    Returns why the run could not be judged, when the order stays running for that reason.
    """
    try:
        core.verify_order(CORE, order_id)
    except FactoryError as refusal:
        if refusal.code in _UNJUDGED_NEXT:
            return refusal.code
        if refusal.code not in _VERIFY_BUSY:
            raise
    return None


def _advance(core: OrderCore, order_id: str) -> tuple[str | None, ReasonCode | None]:
    """Make the one core call the order's current status calls for (never a launch).

    Returns what the run was seen doing, or None when no run was observed, and why a finished
    run could not be judged, or None.
    """
    run = unjudged = None
    status = core.get_order(CORE, order_id)["status"]
    if status == "launching":
        core.resolve(CORE, order_id)
    elif status == "running":
        run = core.observe_order(CORE, order_id)["run"]
        finished = any(e["type"] == "run_finished" for e in core.get_events(CORE, order_id))
        if core.get_order(CORE, order_id)["status"] == "running" and finished:
            unjudged = _verify_finished(core, order_id)
    return run, unjudged


def _teardown_field(core: OrderCore, order_id: str, status: str) -> tuple[str, ReasonCode | None]:
    """``done``, ``refused:<code>`` or ``n/a`` for the status's teardown, and the refusal's code."""
    if status not in _TEARDOWN_STATUSES:
        return "n/a", None
    try:
        core.teardown_order(CORE, order_id)
    except FactoryError as refusal:
        if refusal.code == ReasonCode.INVALID_TRANSITION:  # the order never got a handle
            return "n/a", None
        return f"refused:{refusal.code.value}", refusal.code
    return "done", None


def _scope_failures(checks: Sequence[Mapping[str, object]]) -> dict[str, str]:
    """The ``scope_fail_<i>`` lines of the failing scope rows, then ``scope_more`` (008 FR-015)."""
    failed = [check for check in checks if check["kind"] == "scope" and check["outcome"] == "fail"]
    shown = failed[:MAX_SCOPE_LINES]
    # A row's `ref` is stored already escaped; a row without one has its reason alone.
    lines = {
        f"scope_fail_{number}": " ".join(filter(None, (check["reason"], check["ref"])))
        for number, check in enumerate(shown, start=1)
    }
    # `found` counts every offence, including those past the stored rows; a path-less row has none.
    if shown and (found := shown[0]["found"]) is not None and found > len(shown):
        lines["scope_more"] = f"+{found - len(shown)} more"
    return lines


def _order_status(args) -> Mapping[str, object]:
    """Advance the order as its status calls for, then print where it stands (FR-005)."""
    core, order_id = _core(), args.order_id
    run, unjudged = _advance(core, order_id)
    order = core.get_order(CORE, order_id)
    status = order["status"]
    teardown, refusal = _teardown_field(core, order_id, status)
    last = core.get_events(CORE, order_id)[-1]
    fields: dict[str, object] = {
        "order_id": order_id,
        "status": status,
        "last_event": last["type"],
        "last_event_at": last["at"],
    }
    if status == "running" and run is not None:
        fields["run"] = run
    verification = core.get_verification(CORE, order_id)["verification"]
    if verification is not None:
        counts = Counter(check["outcome"] for check in verification["checks"])
        fields.update({f"checks_{outcome}": count for outcome, count in sorted(counts.items())})
        fields.update(_scope_failures(verification["checks"]))
    fields["teardown"] = teardown
    if status == "failed" and order.get("reason") in _SETUP_REASONS:
        fields["next"] = "sf runner setup"
    if unjudged is not None:
        fields["verification"] = unjudged.value.lower()
        fields["next"] = _UNJUDGED_NEXT[unjudged]
    if refusal is not None:
        raise _Refused(refusal, fields)
    return fields


def _order_teardown(args) -> Mapping[str, object]:
    status = _core().teardown_order(OPERATOR, args.order_id)
    return {"order_id": args.order_id, "status": status}


def _order_cancel(args) -> Mapping[str, object]:
    """Cancel through the core; a teardown failing after the cancel committed keeps ``cancelled``."""
    core = _core()
    try:
        status = core.cancel_order(OPERATOR, args.order_id)
    except FactoryError as refusal:
        if refusal.code in _CANCEL_TEARDOWN_CODES:
            raise _Refused(refusal.code, {"order_id": args.order_id, "status": "cancelled"}) from None
        if refusal.code == ReasonCode.INVALID_TRANSITION and core.get_order(OPERATOR, args.order_id)["status"] == "launching":
            raise _Refused(refusal.code, {"next": "sf order status"}) from None
        raise
    return {"order_id": args.order_id, "status": status}


def _order_list(args) -> Mapping[str, object]:
    """One row per order, newest last event first; ``updated_at`` misses event-only appends."""
    core = _core()
    rows = []
    for order in core.list_orders(OPERATOR, repo=args.repo, status=args.status):
        last_at = core.get_events(OPERATOR, order["order_id"])[-1]["at"]
        rows.append(
            {"order_id": order["order_id"], "repo": order["repo"], "status": order["status"], "last_event_at": last_at}
        )
    rows.sort(key=lambda row: datetime.fromisoformat(row["last_event_at"]), reverse=True)
    return _Rows(rows)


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


def _report_week(args) -> Mapping[str, object]:  # noqa: ARG001 - plain and --json carry the same keys
    """The weekly report; ``_plain`` renders ``denied_calls`` as compact space-free JSON, ``--json`` nests it."""
    data_dir = config.data_dir(os.environ)
    settings = config.load(data_dir)
    now = CLOCK() if CLOCK is not None else datetime.now(UTC)
    artefact_root = Path(settings.artefact_root or data_dir / "artefacts")
    return cli_report.week(_core(settings), now, cli_report.ZONE, artefact_root)


Handler = Callable[[argparse.Namespace], Mapping[str, object]]

COMMANDS: dict[tuple[str, str], Handler] = {
    ("order", "new"): _order_new,
    ("order", "seal"): _order_seal,
    ("order", "dispatch"): _order_dispatch,
    ("order", "status"): _order_status,
    ("order", "teardown"): _order_teardown,
    ("order", "cancel"): _order_cancel,
    ("order", "list"): _order_list,
    ("report", "week"): _report_week,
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
    new.add_argument("--verify", action="extend", nargs="+")
    new.add_argument("--time-limit", type=int)
    new.add_argument("--report")
    new.add_argument("--allow-path", action="append", default=[])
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
    if isinstance(value, _EntryList):
        return " ".join(value) or "[]"
    if isinstance(value, (dict, list, tuple)):
        return json.dumps(value, separators=(",", ":"), sort_keys=True)
    return str(value)


def _print(fields: Mapping[str, object], as_json: bool, stream) -> None:
    if isinstance(fields, _Rows):
        for row in fields.rows:
            stream.write(json.dumps(row) + "\n" if as_json else " ".join(f"{k}={_plain(v)}" for k, v in row.items()) + "\n")
    elif as_json:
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
        if refusal.location:
            refused["location"] = refusal.location
        refused.update(getattr(refusal, "fields", {}))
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
