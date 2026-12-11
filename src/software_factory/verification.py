"""Verify operations: the ``Verification`` mixin of ``OrderCore`` (006 FR-001)."""

from software_factory.errors import FactoryError, ReasonCode
from software_factory.lifecycle import check_actor


class Verification:
    """Verification operations; the host supplies ``_store``, ``_verifier`` and ``_event_types``."""

    def verify_order(self, actor, order_id):
        """Verify a finished run's work, refusing by actor, existence, status, then outputs.

        A refusal stores nothing and makes no runner call.
        """
        check_actor("verify_order", actor)
        order = self._store.read_order(order_id)
        if order["status"] != "running" or "run_finished" not in self._event_types(
            order_id
        ):
            raise FactoryError(ReasonCode.INVALID_TRANSITION)
        if self._verifier is None:
            raise FactoryError(ReasonCode.OUTPUTS_UNAVAILABLE)
        # Fails closed: an order that passes every check must not look verified.
        raise NotImplementedError("the verdict is not implemented yet")
