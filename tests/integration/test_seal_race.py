"""Two operators sealing the same draft at once: one wins, the other is told the order is no
longer a draft, never an immutability error (FR-002, FR-014)."""

import threading

from software_factory.core import OrderCore
from software_factory.errors import FactoryError, ReasonCode
from software_factory.sqlite_store import SqliteStore as Store
from tests.unit.test_core_store import FIELDS

ROUNDS = 15


class _Runner:
    def launch(self, order_id, launch_description):
        return "handle"

    def lookup(self, order_id):
        return None


def test_racing_seals_loser_gets_invalid_transition(store_root):
    cores = [OrderCore(store_root, {"stub": _Runner()}) for _ in range(2)]
    order_ids = [cores[0].create_order("model", dict(FIELDS)) for _ in range(ROUNDS)]

    for order_id in order_ids:
        barrier = threading.Barrier(2)
        outcomes = []

        def seal(core, order_id=order_id, barrier=barrier, outcomes=outcomes):
            barrier.wait()
            try:
                outcomes.append(("ok", core.seal_order("operator", order_id)))
            except FactoryError as err:
                outcomes.append(("refused", err.code))

        threads = [threading.Thread(target=seal, args=(core,)) for core in cores]
        for t in threads:
            t.start()
        for t in threads:
            t.join(30)

        kinds = sorted(kind for kind, _ in outcomes)
        assert kinds == ["ok", "refused"], f"exactly one seal wins, got {outcomes!r}"
        refused = next(code for kind, code in outcomes if kind == "refused")
        assert refused == ReasonCode.INVALID_TRANSITION, (
            f"the loser is told INVALID_TRANSITION, not {refused!r} (FR-014)"
        )

    store = Store(store_root)
    for order_id in order_ids:
        assert store.read_order(order_id)["status"] == "sealed"
        types = [e["type"] for e in store.read_events(order_id)]
        assert types == ["created", "sealed"], f"one sealed event per order, got {types!r}"
