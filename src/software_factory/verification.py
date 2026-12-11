"""Verify operations: the ``Verification`` mixin of ``OrderCore`` (006 FR-001)."""

import os
import secrets
from types import SimpleNamespace

from software_factory import process_identity
from software_factory.errors import FactoryError, ReasonCode
from software_factory.events import _event
from software_factory.lifecycle import check_actor, transition
from software_factory.verification_checks import evaluate
from software_factory.verifier import VerifyLimits

# The request hash stays in the store: a result carries no hash-derived field.
_RESULT_FIELDS = ("outcome", "head_sha", "started_at", "finished_at", "checks")


class Verification:
    """Verification operations; the host supplies ``_store``, ``_verifier``, ``_verify_limits``,
    ``_clock``, ``_retrying`` and the ``RunControl`` helpers.
    """

    def verify_order(self, actor, order_id):
        """Judge a finished run's work and move the order to ``delivered`` or ``partial``.

        An order already verified returns its stored result and runs nothing. Otherwise refusals
        come by actor, existence, status, then outputs, and store nothing. No lock or transaction
        is held across a runner or verifier call.
        """
        check_actor("verify_order", actor)
        order = self._store.read_order(order_id)
        if self._store.read_verification(order_id) is not None:
            return self._verification_result(order_id)
        if order["status"] != "running" or "run_finished" not in self._event_types(
            order_id
        ):
            raise FactoryError(ReasonCode.INVALID_TRANSITION)
        if self._verifier is None:
            raise FactoryError(ReasonCode.OUTPUTS_UNAVAILABLE)

        token = secrets.token_hex(16)
        pid = os.getpid()
        holder = {
            "token": token,
            "pid": pid,
            "started_at": process_identity.start_time(pid),
        }
        started = self._clock()
        try:
            self._store.claim_verification(order_id, holder, started, dead=False)
        except FactoryError as refusal:
            # Another caller may have committed its verdict since the read above.
            if (
                refusal.code is ReasonCode.INVALID_TRANSITION
                and self._store.read_verification(order_id) is not None
            ):
                return self._verification_result(order_id)
            raise
        try:
            request = self._verified_request(order_id)
            verdict = self._judge(order, request, token)
            verification = {
                **verdict,
                "token": token,
                "request_hash": request["request_hash"],
                "started_at": started.isoformat(),
            }
            self._retrying(lambda: self._commit_verdict(actor, order_id, verification))
        finally:
            # A commit already spent the claim; every other way out must give it back.
            self._store.release_claim(order_id, token)
        return self._verification_result(order_id)

    def _judge(self, order, request, token):
        """Collect the run's work and evaluate it, or refuse with ``OUTPUTS_UNAVAILABLE``."""
        order_id = order["order_id"]
        runner = self._runner_for(request)
        limits = self._verify_limits or VerifyLimits()
        budget = SimpleNamespace(
            order_id=order_id,
            token=token,
            limits=limits,
            seconds_left=limits.total_seconds,
            on_group=lambda pgid, started_at: self._store.record_command_group(
                order_id, token, pgid, started_at
            ),
        )
        try:
            outputs = runner.collect(
                order_id, order["response"]["handle"], request["launch_description"]
            )
            if outputs.checkout is not None:
                return evaluate(
                    request["deliverable_predicate"],
                    outputs.branch,
                    request["repo"],
                    request["base_sha"],
                    self._verifier,
                    budget,
                )
        except Exception:  # noqa: BLE001 - the port's exception is never stored or chained
            pass
        # Raised outside the `except` block: inside it the port's exception would be chained.
        raise FactoryError(ReasonCode.OUTPUTS_UNAVAILABLE)

    def _commit_verdict(self, actor, order_id, verification):
        """One ``_retrying`` attempt; writes nothing if the order moved on or has a verdict."""
        order = self._store.read_order(order_id)
        if (
            order["status"] != "running"
            or self._store.read_verification(order_id) is not None
        ):
            return
        status = transition(order["status"], verification["outcome"])
        now = self._clock().isoformat()
        event = _event(verification["outcome"], actor, order["status"], status, now)
        record = {**order, "status": status, "updated_at": now}
        self._store.commit(
            order_id,
            record,
            event,
            order["version"],
            verification={**verification, "finished_at": now},
        )

    def _verification_result(self, order_id):
        """The order's status and its stored verification, if any, as fixed fields only."""
        status = self._store.read_order(order_id)["status"]
        stored = self._store.read_verification(order_id)
        if stored is not None:
            stored = {field: stored[field] for field in _RESULT_FIELDS}
        return {"order_id": order_id, "status": status, "verification": stored}
