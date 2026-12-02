"""Spawn-child targets for core crash-injection tests (research R10).

A parent's monkeypatch does not reach a spawned child, so each target installs its own fault: the
store's ``fault`` hook is called with a point name before and after each commit, and the hook
below ends the process there with ``os._exit`` as a power cut would.
"""

import os

CRASH_EXIT_CODE = 77


def commit_then_crash(store_root, order_id, record, last_commit, point):
    """File-store target (removed with the file store in PR 5): die around ``os.replace``."""
    import software_factory.store as store_module

    real_replace = os.replace

    def crashing_replace(*args, **kwargs):
        if point == "before_replace":
            os._exit(CRASH_EXIT_CODE)
        result = real_replace(*args, **kwargs)
        os._exit(CRASH_EXIT_CODE)
        return result  # pragma: no cover

    store_module.os.replace = crashing_replace
    store = store_module.Store(store_root)
    store.commit(order_id, record, last_commit)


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
