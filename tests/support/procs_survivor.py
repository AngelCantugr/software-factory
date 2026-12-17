"""The fresh survivor process of the crash-and-recover journeys (spec FR-003).

``survive`` is a top-level spawn-child target: it builds its own ``OrderCore`` and fake runner from
the files alone, so nothing the setup interpreter held (modules, runner instance) can help it
recover. ``run_survivor`` spawns it and hands back its results.
"""

import json
import multiprocessing
import os
from datetime import datetime, timedelta
from pathlib import Path

from tests.support import defects

_JOIN_SECONDS = 120


def _fixed_clock_after_marker(root, runner, spec):
    from software_factory.core import OrderCore

    probe = OrderCore(root, {"stub": runner})
    try:
        marker = probe._store.read_order(spec["order_id"])["launch_attempt"]
    finally:
        probe._store.close()
    assert marker is not None, "the killed dispatch must have left its in-flight marker"
    at = datetime.fromisoformat(marker["started_at"]) + timedelta(seconds=spec["seconds"])
    return lambda: at


def _step(core, step):
    from software_factory.errors import FactoryError

    op, order_id = step["op"], step["order_id"]
    if op == "state":
        order = core.get_order("operator", order_id)
        types = [event["type"] for event in core.get_events("operator", order_id)]
        return {"status": order["status"], "reason": order["reason"], "types": types}
    calls = {
        "seal": lambda: core.seal_order("operator", order_id),
        "dispatch": lambda: core.dispatch(
            "operator", order_id, {"request_hash": step["request_hash"], "source": "operator_signal"}
        ),
        "cancel": lambda: core.cancel_order("operator", order_id),
        "resolve": lambda: core.resolve("core", order_id),
    }
    if op not in calls:
        raise ValueError(f"unknown op {op!r}")
    try:
        return calls[op]()
    except FactoryError as refusal:
        return str(refusal.code.value)


def survive(root, log, script, out_path):
    """Spawn-child target: run ``script["steps"]`` on a fresh core and write the results."""
    defects.apply_from_env()
    from software_factory.core import OrderCore
    from tests.fakes.runner import FakeRunner

    runner = FakeRunner(log)
    options = script.get("runner", {})
    if "lookup_returns" in options:
        runner.lookup_returns(options["lookup_returns"])
    if "raise_on_lookup" in options:
        runner.raise_on_lookup(RuntimeError(options["raise_on_lookup"]))
    kwargs = {}
    if script.get("clock_after_marker"):
        kwargs["clock"] = _fixed_clock_after_marker(root, runner, script["clock_after_marker"])
    core = OrderCore(root, {"stub": runner}, **kwargs)
    try:
        results = [_step(core, step) for step in script["steps"]]
    finally:
        core._store.close()
    Path(out_path).write_text(json.dumps({"pid": os.getpid(), "results": results}), encoding="utf-8")


def run_survivor(root, log, script, directory):
    """Spawn the survivor, require exit 0 in another process, and return its results list."""
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    out_path = directory / "survivor.json"
    proc = multiprocessing.get_context("spawn").Process(
        target=survive, args=(root, log, script, out_path)
    )
    proc.start()
    proc.join(_JOIN_SECONDS)
    if proc.is_alive():
        proc.kill()
        proc.join()
    assert proc.exitcode == 0, f"FR-003: the survivor must exit 0, got {proc.exitcode}"
    report = json.loads(out_path.read_text(encoding="utf-8"))
    assert report["pid"] != os.getpid(), "FR-003: recovery must run in a fresh process"
    return report["results"]
