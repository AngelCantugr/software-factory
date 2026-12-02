"""Spawn-child targets for core crash-injection tests (research R10).

A parent's monkeypatch does not reach a spawned child, so each target installs its own fault: the
store's ``fault`` hook is called with a point name before and after each commit, and the hook
below ends the process there with ``os._exit`` as a power cut would.
"""

import os

CRASH_EXIT_CODE = 77


def _die_at(point):
    def fault(name):
        if name == point:
            os._exit(CRASH_EXIT_CODE)

    return fault


def seal_then_crash_at(store_root, order_id, point):
    """Run ``OrderCore.seal_order`` and die at the store fault ``point`` (e.g. ``commit:before``)."""
    from software_factory.core import OrderCore

    class _Runner:
        def launch(self, order_id, launch_description):
            return "stub-handle"

        def lookup(self, order_id):
            return None

    core = OrderCore(store_root, {"stub": _Runner()}, store_options={"fault": _die_at(point)})
    core.seal_order("operator", order_id)
