"""Kill targets for the crash-and-recover journeys (spec FR-003, research R2)."""

import multiprocessing
import os

from tests.support import defects

KILL_EXIT_CODE = 77
_JOIN_SECONDS = 60


def _kill_hook(point, nth):
    """A store fault hook that ends the process at the ``nth`` call of the named ``point``."""
    seen = {}

    def fault(name):
        seen[name] = seen.get(name, 0) + 1
        if name == point and seen[name] == nth:
            os._exit(KILL_EXIT_CODE)

    return fault


def run_to_kill(root, log, operation, point, nth, args):
    """Victim target (spawn child): run ``operation`` and die with exit 77 at ``point`` call ``nth``."""
    defects.apply_from_env()
    from software_factory.core import OrderCore
    from tests.fakes.runner import FakeRunner

    core = OrderCore(root, {"stub": FakeRunner(log)}, store_options={"fault": _kill_hook(point, nth)})
    if operation == "seal":
        core.seal_order("operator", args["order_id"])
    elif operation == "cancel":
        core.cancel_order("operator", args["order_id"])
    elif operation == "dispatch":
        core.dispatch("operator", args["order_id"], {"request_hash": args["request_hash"], "source": "operator_signal"})
    else:
        raise ValueError(f"unknown operation {operation!r}")


def kill_and_join(root, log, operation, point, nth, args, survivor=None):
    """Spawn the victim, join it, require exit code 77, then call ``survivor``; return the exit code."""
    proc = multiprocessing.get_context("spawn").Process(
        target=run_to_kill, args=(root, log, operation, point, nth, args)
    )
    proc.start()
    proc.join(_JOIN_SECONDS)
    if proc.is_alive():
        proc.kill()
        proc.join()
    code = proc.exitcode
    assert code == KILL_EXIT_CODE, (
        f"FR-003: the victim must end with exit code {KILL_EXIT_CODE} at {point} #{nth}, got {code}"
    )
    if survivor is not None:
        survivor()
    return code
