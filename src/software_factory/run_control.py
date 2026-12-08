"""Controlling a dispatched run (005): a mixin of ``OrderCore`` that never imports its host."""

from datetime import UTC, datetime

from software_factory.errors import FactoryError, ReasonCode
from software_factory.events import _event
from software_factory.lifecycle import check_actor, transition
from software_factory.runner import Poll

# Statuses an order has before a launch is known to exist: there is no run to observe.
_NO_RUN_YET = frozenset({"draft", "sealed", "launching"})
# A tuple, so that testing an unhashable runner value against it is False rather than an error.
_POLL_STATES = ("running", "finished", "failed", "unknown")
# An order sealed before the limit existed has none in its request (005 data-model).
_UNSEALED_TIME_LIMIT_SECONDS = 6 * 60 * 60


def _observation(status, run=None, last_activity=None):
    return {"status": status, "run": run, "last_activity": last_activity}


def _poll_once(runner, order_id, handle):
    """Poll and return ``(run, last_activity)``, taking nothing from the runner on trust."""
    try:
        poll = runner.poll(order_id, handle)
    except Exception:  # noqa: BLE001 - any poll failure is unreadable; its text goes nowhere
        return "unreadable", None
    if not isinstance(poll, Poll) or poll.state not in _POLL_STATES:
        return "unreadable", None
    seen = poll.last_activity
    if not isinstance(seen, datetime) or seen.utcoffset() is None:
        return poll.state, None
    try:
        return poll.state, seen.astimezone(UTC).isoformat()
    except OverflowError:  # at either end of the calendar, the offset leaves no UTC equivalent
        return poll.state, None


class RunControl:
    """Run operations; the host supplies ``_store``, ``_runners``, ``_clock`` and ``_hash_of``."""

    def observe_order(self, actor, order_id):
        """Observe one order's run once, refusing by actor, existence, then status (005 FR-009).

        No lock or transaction is held across a runner call, and every write is version-checked, so
        it cannot overwrite a change made meanwhile: the run's first write carries the version read
        before the poll, and ``released`` the version the failure commit returned.
        """
        check_actor("observe_order", actor)
        order = self._store.read_order(order_id)
        status = order["status"]
        if status in _NO_RUN_YET:
            raise FactoryError(ReasonCode.INVALID_TRANSITION)
        if status != "running":
            return _observation(status)
        if any(event["type"] == "run_finished" for event in self._store.read_events(order_id)):
            return _observation(status, "finished")
        request = self._store.read_request(order_id)
        runner_id = request.get("runner_id")
        if not isinstance(runner_id, str) or runner_id not in self._runners:
            raise FactoryError(ReasonCode.UNKNOWN_RUNNER, field="runner_id")
        runner = self._runners[runner_id]
        run, last_activity = _poll_once(runner, order_id, order["response"]["handle"])
        # A finished run never reaches the time limit, even when it cannot be recorded yet:
        # timing it out would discard the checkout that holds its work.
        if run == "finished":
            self._record_finished(runner, order)
        elif run == "failed":
            status = self._commit_failed(order, ReasonCode.RUN_FAILED)["status"]
        elif run in ("running", "unknown") and self._limit_reached(order, request):
            failed = self._commit_failed(order, ReasonCode.RUN_TIMED_OUT)
            self._teardown(runner, failed)
            status = failed["status"]
        return _observation(status, run, last_activity)

    def _record_finished(self, runner, order):
        """Record ``run_finished`` once ``collect`` succeeds; otherwise a later call retries."""
        order_id = order["order_id"]
        request = self._verified_request(order_id)
        try:
            runner.collect(order_id, order["response"]["handle"], request["launch_description"])
        except Exception:  # noqa: BLE001 - the runner's exception is never stored or chained
            return
        self._commit_run_event(order, "run_finished")

    def _limit_reached(self, order, request):
        """True once the time since dispatch is at least the sealed limit (005 FR-010)."""
        limit = request["launch_description"].get(
            "time_limit_seconds", _UNSEALED_TIME_LIMIT_SECONDS
        )
        dispatched_at = datetime.fromisoformat(order["approval"]["at"])
        return (self._clock() - dispatched_at).total_seconds() >= limit

    def _teardown(self, runner, order):
        """Stop the run, then release what it holds, then record that both happened."""
        order_id = order["order_id"]
        handle = order["response"]["handle"]
        runner.cancel(order_id, handle)
        # Checked after `cancel`, which takes nothing from the request: a bad one still gets stopped.
        request = self._verified_request(order_id)
        runner.release(order_id, handle, request["launch_description"])
        self._commit_run_event(order, "released")

    def _verified_request(self, order_id):
        """The sealed request, only if it still matches its hash: runners must not get altered text."""
        request = self._store.read_request(order_id)
        if self._hash_of(request) != request.get("request_hash"):
            raise FactoryError(ReasonCode.HASH_MISMATCH)
        return request

    def _commit_failed(self, order, reason):
        """Commit ``running -> failed`` and return the written order."""
        status = transition(order["status"], "failed")
        now = self._clock().isoformat()
        event = _event("failed", "core", order["status"], status, now, reason=reason.value)
        record = {**order, "status": status, "reason": reason.value, "updated_at": now}
        return self._store.commit(order["order_id"], record, event, order["version"])

    def _commit_run_event(self, order, type_):
        """Commit an event about the run that leaves the order's status as it is."""
        now = self._clock().isoformat()
        event = _event(type_, "core", order["status"], order["status"], now)
        record = {**order, "updated_at": now}
        self._store.commit(order["order_id"], record, event, order["version"])
