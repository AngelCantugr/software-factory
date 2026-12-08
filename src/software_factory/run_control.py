"""Controlling a dispatched run (005): a mixin of ``OrderCore`` that never imports its host."""

from software_factory.errors import FactoryError, ReasonCode
from software_factory.lifecycle import check_actor

# Statuses an order has before a launch is known to exist: there is no run to observe.
_NO_RUN_YET = frozenset({"draft", "sealed", "launching"})


class RunControl:
    """Run operations; the host supplies ``_store``."""

    def observe_order(self, actor, order_id):
        """Observe one order's run once, refusing by actor, existence, then status (005 FR-009)."""
        check_actor("observe_order", actor)
        order = self._store.read_order(order_id)
        if order["status"] in _NO_RUN_YET:
            raise FactoryError(ReasonCode.INVALID_TRANSITION)
