"""The ``sf`` console script (FR-001): the repository's only entry point.

``main`` parses the command line (FR-002), looks the handler up in ``COMMANDS`` and prints the fixed
fields it returns (FR-006). Exit status: 0 success, 2 refusal with its code, 64 usage, 1 anything
else; no traceback or exception text is ever printed (FR-007).
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Callable, Mapping, Sequence

from software_factory import config
from software_factory.core import OrderCore
from software_factory.errors import FactoryError

EXIT_OK = 0
EXIT_OTHER = 1
EXIT_REFUSED = 2
EXIT_USAGE = 64

OPERATOR = "operator"
STORE_NAME = "factory.db"


class _UsageError(Exception):
    """A command line the parser rejected; carries the usage text to print."""

    def __init__(self, usage: str) -> None:
        super().__init__(usage)
        self.usage = usage


class _Parser(argparse.ArgumentParser):
    def error(self, message: str):  # noqa: ARG002 - the message is not printed, only the usage
        raise _UsageError(self.format_usage())


def _core() -> OrderCore:
    """Open the store lazily; only handlers call this, never ``main`` or a usage path."""
    return OrderCore(config.data_dir(os.environ), {})


def _order_summary(args) -> Mapping[str, object]:
    """Look the order up through the core's public read; an unknown id is ORDER_NOT_FOUND."""
    order = _core().get_order(OPERATOR, args.order_id)
    return {"order_id": args.order_id, "status": order.get("status")}


def _not_built(args) -> Mapping[str, object]:
    raise NotImplementedError


Handler = Callable[[argparse.Namespace], Mapping[str, object]]

COMMANDS: dict[tuple[str, str], Handler] = {
    ("order", "new"): _not_built,
    ("order", "seal"): _order_summary,
    ("order", "dispatch"): _order_summary,
    ("order", "status"): _order_summary,
    ("order", "teardown"): _order_summary,
    ("order", "cancel"): _order_summary,
    ("order", "list"): _not_built,
    ("report", "week"): _not_built,
    ("runner", "setup"): _not_built,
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
    new.add_argument("--intent", required=True)
    source = new.add_mutually_exclusive_group(required=True)
    source.add_argument("--brief")
    source.add_argument("--from", dest="source_path")
    new.add_argument("--runner")
    new.add_argument("--model")
    new.add_argument("--verify", nargs="+", required=True)
    new.add_argument("--time-limit", type=int)
    for verb in ("seal", "dispatch", "status", "teardown", "cancel"):
        leaf(order, verb).add_argument("order_id")
    listing = leaf(order, "list")
    listing.add_argument("--repo")
    listing.add_argument("--status")

    report = groups.add_parser("report").add_subparsers(dest="verb", required=True, parser_class=_Parser)
    leaf(report, "week")
    runner = groups.add_parser("runner").add_subparsers(dest="verb", required=True, parser_class=_Parser)
    leaf(runner, "setup")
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
        _print(refused, parsed.json, sys.stdout)
        return EXIT_REFUSED
    except Exception:  # noqa: BLE001 - never print exception text (FR-007)
        _print({"error": "failed"}, parsed.json, sys.stdout)
        return EXIT_OTHER
    _print(fields, parsed.json, sys.stdout)
    return EXIT_OK
