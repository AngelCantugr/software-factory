"""Spawn-child targets for crash-injection tests (research R10).

A parent's monkeypatch does not reach a spawned child, so each target installs its own patch:
it replaces ``software_factory.store.os.replace`` (the replace call ``Store.commit`` must use for
order.json) with a wrapper that calls ``os._exit(CRASH_EXIT_CODE)`` at the chosen point.
"""

import os

CRASH_EXIT_CODE = 77


def commit_then_crash(store_root, order_id, record, last_commit, point):
    """Run ``Store.commit`` and die at ``point``: "before_replace" or "after_replace"."""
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


def seal_then_crash_at_order_commit(store_root, order_id):
    """Run ``OrderCore.seal_order`` and die at the ``os.replace`` that publishes order.json.

    ``software_factory.store.os`` is the global ``os`` module, so the wrapper only crashes when the
    destination is ``order.json``; the ``request.json`` replace in core.py passes through.
    """
    import software_factory.store as store_module
    from software_factory.core import OrderCore

    real_replace = os.replace

    def crashing_replace(*args, **kwargs):
        dst = args[1] if len(args) > 1 else kwargs.get("dst")
        if os.fspath(dst).rsplit("/", 1)[-1] == "order.json":
            os._exit(CRASH_EXIT_CODE)
        return real_replace(*args, **kwargs)

    class _Runner:
        def launch(self, order_id, launch_description):
            return "stub-handle"

        def lookup(self, order_id):
            return None

    store_module.os.replace = crashing_replace
    core = OrderCore(store_root, {"stub": _Runner()})
    core.seal_order("operator", order_id)
