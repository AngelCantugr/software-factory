"""Controlling a dispatched run (005): a mixin of ``OrderCore`` that never imports its host."""

import re
from datetime import UTC, datetime

from software_factory.errors import FactoryError, ReasonCode
from software_factory.events import _event
from software_factory.lifecycle import check_actor, transition
from software_factory.runner import PROBLEM_CODES, Poll, Saved, SavedFile

# Statuses an order has before a launch is known to exist: there is no run to observe.
_NO_RUN_YET = frozenset({"draft", "sealed", "launching"})
# A tuple, so that testing an unhashable runner value against it is False rather than an error.
_POLL_STATES = ("running", "waiting", "finished", "failed", "unknown")
# An order sealed before the limit existed has none in its request (005 data-model).
_UNSEALED_TIME_LIMIT_SECONDS = 6 * 60 * 60
# What a runner may name a saved transcript (007 transcripts contract); no `..` is checked apart.
_TRANSCRIPT_PATH = re.compile(r"transcripts/[A-Za-z0-9._/-]{1,188}")
_SHA256 = re.compile(r"[0-9a-f]{64}")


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


def _valid_file(file):
    return (
        isinstance(file, SavedFile)
        and isinstance(file.rel_path, str)
        and _TRANSCRIPT_PATH.fullmatch(file.rel_path) is not None
        and ".." not in file.rel_path
        and isinstance(file.sha256, str)
        and _SHA256.fullmatch(file.sha256) is not None
        and type(file.bytes) is int
        and file.bytes >= 0
    )


def _valid_saved(saved):
    """True only for a ``Saved`` whose every part is well formed: the runner is not trusted."""
    return (
        isinstance(saved, Saved)
        and isinstance(saved.files, tuple)
        and isinstance(saved.problems, tuple)
        and all(_valid_file(file) for file in saved.files)
        and all(isinstance(p, str) and p in PROBLEM_CODES for p in saved.problems)
    )


class RunControl:
    """Run operations; the host supplies ``_store``, ``_runners``, ``_clock``, ``_hash_of`` and
    ``_retrying``.
    """

    def observe_order(self, actor, order_id):
        """Observe one order's run once, refusing by actor, existence, then status (005 FR-009).

        No lock or transaction is held across a runner call. Every write after one re-reads the
        order and its events, gives way to whatever committed first, and is retried on a version
        conflict without repeating the runner call.
        """
        check_actor("observe_order", actor)
        order = self._store.read_order(order_id)
        status = order["status"]
        if status in _NO_RUN_YET:
            raise FactoryError(ReasonCode.INVALID_TRANSITION)
        if status != "running":
            if self._owes_teardown(order):
                runner = self._runner_for(self._store.read_request(order_id))
                status, _ = self._teardown(runner, order)
            return _observation(status)
        if "run_finished" in self._event_types(order_id):
            return _observation(status, "finished")
        request = self._store.read_request(order_id)
        runner = self._runner_for(request)
        run, last_activity = _poll_once(runner, order_id, order["response"]["handle"])
        # A finished run never reaches the time limit, even when it cannot be recorded yet:
        # timing it out would discard the checkout that holds its work.
        if run == "finished":
            self._record_finished(runner, order)
        elif run == "failed":
            self._retrying(lambda: self._commit_failed(order_id, ReasonCode.RUN_FAILED))
        elif run in ("running", "waiting", "unknown") and self._limit_reached(order, request):
            self._retrying(lambda: self._commit_failed(order_id, ReasonCode.RUN_TIMED_OUT))
        else:
            return _observation(status, run, last_activity)
        # The order may now owe a teardown: this call timed it out, or another caller ended it.
        order = self._store.read_order(order_id)
        status = order["status"]
        if self._owes_teardown(order):
            status, _ = self._teardown(runner, order)
        return _observation(status, run, last_activity)

    def get_outputs(self, actor, order_id):
        """Return where a finished run's work is, writing nothing to the store (005 FR-011).

        Only a ``running`` order with its run recorded finished has outputs to hand over.
        """
        check_actor("get_outputs", actor)
        order = self._store.read_order(order_id)
        if order["status"] != "running" or "run_finished" not in self._event_types(order_id):
            raise FactoryError(ReasonCode.INVALID_TRANSITION)
        request = self._verified_request(order_id)
        runner = self._runner_for(request)
        try:
            outputs = runner.collect(
                order_id, order["response"]["handle"], request["launch_description"]
            )
            return {"branch": outputs.branch, "checkout": outputs.checkout}
        except Exception:  # noqa: BLE001 - the runner's exception is never stored or chained
            pass
        # Raised outside the `except` block: inside it the runner's exception would be chained.
        raise FactoryError(ReasonCode.OUTPUTS_UNAVAILABLE)

    def teardown_order(self, actor, order_id):
        """Release a verified or ended run on request and return the order's status (006 FR-014).

        An ended order's session is stopped before the release; a verified one's is not. A running
        order is refused even once its run finished. An order already released is left alone.
        """
        check_actor("teardown_order", actor)
        order = self._store.read_order(order_id)
        status = order["status"]
        verified = status in ("delivered", "partial")
        ended = status in ("failed", "cancelled")
        if not ((verified or ended) and order.get("response")):
            raise FactoryError(ReasonCode.INVALID_TRANSITION)
        if "released" in self._event_types(order_id):
            return status
        runner = self._runner_for(self._store.read_request(order_id))
        status, failure = self._teardown(runner, order, stop=ended)
        if failure is None:
            return status
        if failure is ReasonCode.TEARDOWN_INCOMPLETE:
            # Raises HASH_MISMATCH when an altered request is why the release was skipped.
            self._verified_request(order_id)
        raise FactoryError(failure)

    def _teardown_cancelled(self, order_id):
        """Stop and release a run just cancelled, raising how far it fell short (005 FR-012)."""
        order = self._store.read_order(order_id)
        runner = self._runner_for(self._store.read_request(order_id))
        _, failure = self._teardown(runner, order)
        if failure is not None:
            # Raised here, outside every `except` block, so no runner exception is chained to it.
            raise FactoryError(failure)

    def _runner_for(self, request):
        runner_id = request.get("runner_id")
        if not isinstance(runner_id, str) or runner_id not in self._runners:
            raise FactoryError(ReasonCode.UNKNOWN_RUNNER, field="runner_id")
        return self._runners[runner_id]

    def _event_types(self, order_id):
        return {event["type"] for event in self._store.read_events(order_id)}

    def _record_finished(self, runner, order):
        """Record ``run_finished`` once ``collect`` succeeds; otherwise a later call retries."""
        order_id = order["order_id"]
        request = self._verified_request(order_id)
        try:
            runner.collect(order_id, order["response"]["handle"], request["launch_description"])
        except Exception:  # noqa: BLE001 - the runner's exception is never stored or chained
            return
        self._retrying(lambda: self._commit_finished(order_id))

    def _limit_reached(self, order, request):
        """True once the time since dispatch is at least the sealed limit (005 FR-010)."""
        limit = request["launch_description"].get(
            "time_limit_seconds", _UNSEALED_TIME_LIMIT_SECONDS
        )
        dispatched_at = datetime.fromisoformat(order["approval"]["at"])
        return (self._clock() - dispatched_at).total_seconds() >= limit

    def _owes_teardown(self, order):
        """Derived from history, not status, so that a later ``closed`` still owes it (005 FR-013)."""
        if not order.get("response"):
            return False
        events = self._store.read_events(order["order_id"])
        if any(event["type"] == "released" for event in events):
            return False
        return any(
            event["type"] == "cancelled"
            or (event["type"] == "failed" and event["reason"] == ReasonCode.RUN_TIMED_OUT.value)
            # A handle that arrived after the order ended belongs to a session nothing has stopped.
            or (
                event["type"] == "late_handle"
                and event["from_status"] in ("failed", "cancelled", "closed")
            )
            for event in events
        )

    def _teardown(self, runner, order, *, stop=True):
        """Stop the run unless ``stop`` is false, release what it holds and record the outcome.

        Returns the order's status and the reason code of a teardown that did not finish, else
        ``None``. A runner failure is recorded rather than raised, so a later call can retry.
        """
        order_id = order["order_id"]
        type_, reason = self._stop_and_release(runner, order_id, order["response"]["handle"], stop)
        status = self._retrying(lambda: self._commit_teardown(order_id, type_, reason))
        return status, reason

    def _stop_and_release(self, runner, order_id, handle, stop):
        """Return the event type and reason that say how far the teardown got."""
        incomplete = ("teardown_incomplete", ReasonCode.TEARDOWN_INCOMPLETE)
        if stop:
            try:
                runner.cancel(order_id, handle)
            except Exception:  # noqa: BLE001 - the runner's exception is never stored or chained
                # `release` is never tried on a session whose stop is not confirmed.
                return "stop_unconfirmed", ReasonCode.STOP_UNCONFIRMED
        # Checked after `cancel`, which takes nothing from the request: a bad one still gets stopped.
        try:
            request = self._verified_request(order_id)
        except FactoryError as refusal:
            if refusal.code is not ReasonCode.HASH_MISMATCH:
                raise
            return incomplete
        if not self._save_transcripts(runner, order_id, handle, request["launch_description"]):
            return "teardown_incomplete", ReasonCode.TRANSCRIPT_NOT_SAVED
        try:
            runner.release(order_id, handle, request["launch_description"])
        except Exception:  # noqa: BLE001 - the runner's exception is never stored or chained
            return incomplete
        return "released", None

    def _save_transcripts(self, runner, order_id, handle, launch_description):
        """Save and record the session's transcripts; False when that did not succeed (007 FR-013).

        Problems the runner reports are recorded along with the files and do not make it fail.
        """
        try:
            saved = runner.save_transcripts(order_id, handle, launch_description)
        except Exception:  # noqa: BLE001 - the runner's exception is never stored or chained
            return False
        if not _valid_saved(saved):
            return False
        try:
            self._retrying(lambda: self._commit_artefacts(order_id, saved))
        except FactoryError as refusal:
            if refusal.code is not ReasonCode.TRANSCRIPT_NOT_SAVED:
                raise
            return False
        return True

    def _commit_artefacts(self, order_id, saved):
        version = self._store.read_order(order_id)["version"]
        self._store.commit_artefacts(order_id, saved.files, saved.problems, version)

    def _verified_request(self, order_id):
        """The sealed request, only if it still matches its hash: runners must not get altered text."""
        request = self._store.read_request(order_id)
        if self._hash_of(request) != request.get("request_hash"):
            raise FactoryError(ReasonCode.HASH_MISMATCH)
        return request

    # The ``_commit_*`` methods are each one ``_retrying`` attempt: they read the order before its
    # events, so anything committed after that read makes the commit conflict.

    def _commit_failed(self, order_id, reason):
        """Commit ``running -> failed``, unless a cancel, a finish or a failure committed first."""
        order = self._store.read_order(order_id)
        if order["status"] != "running" or "run_finished" in self._event_types(order_id):
            return
        status = transition(order["status"], "failed")
        now = self._clock().isoformat()
        event = _event("failed", "core", order["status"], status, now, reason=reason.value)
        record = {**order, "status": status, "reason": reason.value, "updated_at": now}
        self._store.commit(order_id, record, event, order["version"])

    def _commit_finished(self, order_id):
        """Record ``run_finished``, unless the order ended or another call recorded it first."""
        order = self._store.read_order(order_id)
        if order["status"] == "running" and "run_finished" not in self._event_types(order_id):
            self._commit_run_event(order, "run_finished")

    def _commit_teardown(self, order_id, type_, reason):
        """Record each teardown event once per type and reason, none after ``released`` (005 FR-015)."""
        order = self._store.read_order(order_id)
        code = None if reason is None else reason.value
        events = self._store.read_events(order_id)
        if not any(
            event["type"] == "released" or (event["type"] == type_ and event["reason"] == code)
            for event in events
        ):
            self._commit_run_event(order, type_, reason)
        return order["status"]

    def _commit_run_event(self, order, type_, reason=None):
        """Commit an event about the run that leaves the order's status as it is."""
        now = self._clock().isoformat()
        code = None if reason is None else reason.value
        event = _event(type_, "core", order["status"], order["status"], now, reason=code)
        record = {**order, "updated_at": now}
        self._store.commit(order["order_id"], record, event, order["version"])
