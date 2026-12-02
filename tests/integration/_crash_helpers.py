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
