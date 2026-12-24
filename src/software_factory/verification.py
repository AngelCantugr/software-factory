"""Verify operations: the ``Verification`` mixin of ``OrderCore`` (006 FR-001)."""

import os
import secrets
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from software_factory import process_identity
from software_factory.errors import FactoryError, ReasonCode
from software_factory.events import _event
from software_factory.lifecycle import check_actor, transition
from software_factory.verification_checks import evaluate
from software_factory.verifier import VerifyLimits

# The request hash stays in the store: a result carries no hash-derived field.
_RESULT_FIELDS = ("outcome", "head_sha", "started_at", "finished_at", "checks")

# Tokens of the claims this process is verifying under: its own pid cannot tell its threads apart.
_LIVE_CLAIMS: set[str] = set()

# The verifier cannot vouch for a run of the commands, and the caller is told which way (009).
_UNTRUSTED_RUNS = frozenset({ReasonCode.CONFINEMENT_UNAVAILABLE, ReasonCode.PROCESSES_LEFT})


@dataclass(frozen=True)
class _Budget:
    """What one verify may still spend, handed to the checks and on to the verifier."""

    order_id: str
    token: str
    limits: VerifyLimits
    started: datetime
    clock: Callable[[], datetime]
    on_group: Callable[[int, int | str | None], None]
    toolchain_dirs: tuple[str, ...] = ()

    @property
    def seconds_left(self) -> float:
        # Read when the commands start, so the sweep, `collect` and repository reads count too.
        return self.limits.total_seconds - (self.clock() - self.started).total_seconds()


class Verification:
    """Verification operations; the host supplies ``_store``, ``_verifier``, ``_verify_limits``,
    ``_clock``, ``_retrying``, ``_check_toolchain_dirs`` and the ``RunControl`` helpers.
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
        # Liveness and stopping are process work, so they are settled before the store transaction.
        held = self._store.read_claim(order_id)
        dead = held is not None and self._claim_is_dead(held, started)
        # Registered before the claim is visible, so another thread never takes it for dead.
        _LIVE_CLAIMS.add(token)
        try:
            self._claim_and_commit(actor, order, holder, started, dead, held and held["token"])
        finally:
            _LIVE_CLAIMS.discard(token)
        return self._verification_result(order_id)

    def get_verification(self, actor, order_id):
        """Return the order's status and stored verification, if any; read-only (006 FR-012)."""
        check_actor("get_verification", actor)
        return self._verification_result(order_id)

    def _claim_is_dead(self, claim, now):
        """Whether ``claim`` may be taken over; may stop its recorded command group."""
        pid = claim["holder_pid"]
        if pid == os.getpid():
            if claim["token"] not in _LIVE_CLAIMS:
                return True
        elif not self._verifier.holder_alive(pid, claim["holder_started_at"]):
            return True
        age = (now - datetime.fromisoformat(claim["claimed_at"])).total_seconds()
        limits = self._verify_limits or VerifyLimits()
        # Age alone never frees a live holder's claim: its recorded command group must be stopped.
        return (
            age > limits.claim_seconds
            and claim["command_pgid"] is not None
            and self._verifier.stop_group(claim["command_pgid"], claim["command_started_at"])
        )

    def _claim_and_commit(self, actor, order, holder, started, dead, dead_token):
        """Claim the order, judge it and store the verdict, unless another caller's is stored."""
        order_id, token = order["order_id"], holder["token"]
        try:
            self._store.claim_verification(order_id, holder, started, dead, dead_token)
        except FactoryError as refusal:
            # Another caller may have committed its verdict since the read above.
            if (
                refusal.code is ReasonCode.INVALID_TRANSITION
                and self._store.read_verification(order_id) is not None
            ):
                return
            raise
        try:
            request = self._verified_request(order_id)
            verdict = self._judge(order, request, token, started)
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

    def _judge(self, order, request, token, started):
        """Collect the run's work and evaluate it, or refuse.

        The refusal is ``OUTPUTS_UNAVAILABLE``, or the verifier's own when it cannot confine the
        commands or clear up after them.
        """
        order_id = order["order_id"]
        # A request sealed before 009 names none.
        toolchain_dirs = tuple(request.get("toolchain_dirs", ()))
        self._check_toolchain_dirs(toolchain_dirs)
        runner = self._runner_for(request)
        budget = _Budget(
            order_id=order_id,
            token=token,
            limits=self._verify_limits or VerifyLimits(),
            started=started,
            clock=self._clock,
            on_group=lambda pgid, started_at: self._store.record_command_group(
                order_id, token, pgid, started_at
            ),
            toolchain_dirs=toolchain_dirs,
        )
        refusal = ReasonCode.OUTPUTS_UNAVAILABLE
        try:
            # The claim is ours, so whatever an earlier verify of this order left is leftover.
            self._verifier.clean(order_id)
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
                    outputs,
                )
        except Exception as error:  # noqa: BLE001 - the port's exception is never stored or chained
            if isinstance(error, FactoryError) and error.code in _UNTRUSTED_RUNS:
                refusal = error.code
        # Raised outside the `except` block: inside it the port's exception would be chained.
        raise FactoryError(refusal)

    def _commit_verdict(self, actor, order_id, verification):
        """One ``_retrying`` attempt.

        Writes nothing if the order moved on, has a verdict, or the claim is no longer this call's.
        """
        order = self._store.read_order(order_id)
        claim = self._store.read_claim(order_id)
        # A claim lost after this read fails the store's token fence, and the retry ends here.
        if (
            order["status"] != "running"
            or self._store.read_verification(order_id) is not None
            or claim is None
            or claim["token"] != verification["token"]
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
            # A verdict may have committed between the two reads; it wrote the status with it.
            if status == "running":
                status = self._store.read_order(order_id)["status"]
            stored = {field: stored[field] for field in _RESULT_FIELDS}
        return {"order_id": order_id, "status": status, "verification": stored}
