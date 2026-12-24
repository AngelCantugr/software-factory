"""The order core: draft creation and update (FR-001, FR-004, FR-009, FR-012, FR-020)."""

import os
import secrets
import threading
import time
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime

from software_factory import process_identity
from software_factory.config import pw_home
from software_factory.confinement import is_unsafe_toolchain_dir
from software_factory.errors import FactoryError, IdCollision, ReasonCode, StoreConflict
from software_factory.events import _event
from software_factory.hashing import check_sealed_values, request_hash
from software_factory.lifecycle import INITIAL_STATUS, TRANSITIONS, check_actor, transition
from software_factory.run_control import RunControl
from software_factory.runner import REFUSAL_CODES, RunnerRefused
from software_factory.scope import allow_paths_problem, escape
from software_factory.secrets_scan import scan_secrets
from software_factory.sqlite_store import DEFAULT_WAIT_SECONDS, SqliteStore
from software_factory.verification import Verification

# The closed set of approval sources a dispatch may name (FR-004).
APPROVAL_SOURCES = frozenset({"operator_prompt", "operator_terminal", "operator_signal"})

# The FR-001 draft field names; anything else (an approval, a hash, a status) is INVALID_FIELD.
DRAFT_FIELDS = frozenset(
    {
        "intent",
        "brief",
        "repo",
        "base_sha",
        "runner_id",
        "launch_description",
        "deliverable_predicate",
        "memories",
        "conventions",
    }
)


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _check_fields(fields) -> None:
    if not isinstance(fields, dict):
        raise FactoryError(ReasonCode.INVALID_FIELD)
    for name in fields:
        if name not in DRAFT_FIELDS:
            raise FactoryError(ReasonCode.INVALID_FIELD, field=str(name))
    for name, value in fields.items():
        _check_keys(value, name)


# Required at seal, in the data-model "Seal check order"; `launch_description.model` follows its parent.
_REQUIRED_AT_SEAL = (
    "intent",
    "brief",
    "repo",
    "base_sha",
    "runner_id",
    "launch_description",
    "launch_description.model",
    "deliverable_predicate",
)
_SCANNED_FIELDS = ("intent", "brief", "repo", "conventions", "memories", "launch_description")
_HEX = frozenset("0123456789abcdefABCDEF")
_DEFAULT_TIME_LIMIT_SECONDS = 6 * 60 * 60
_MAX_TIME_LIMIT_SECONDS = 24 * 60 * 60


def _is_empty(value) -> bool:
    return value is None or (isinstance(value, str | dict | list) and len(value) == 0)


def _check_required(draft: dict) -> None:
    for name in _REQUIRED_AT_SEAL:
        if name == "launch_description.model":
            launch = draft.get("launch_description")
            value = launch.get("model") if isinstance(launch, dict) else None
        else:
            value = draft.get(name)
        if _is_empty(value):
            raise FactoryError(ReasonCode.MISSING_FIELD, field=name)


# Required fields whose data-model type is not checked elsewhere (base_sha and runner_id are).
_TYPED_AT_SEAL = (
    ("intent", str),
    ("brief", str),
    ("repo", str),
    ("launch_description.model", str),
    ("deliverable_predicate", dict),
)


def _check_types(draft: dict) -> None:
    for name, expected in _TYPED_AT_SEAL:
        if name == "launch_description.model":
            launch = draft["launch_description"]
            if not isinstance(launch, dict):
                continue  # a non-object launch_description keeps its existing handling
            value = launch["model"]
        else:
            value = draft[name]
        if not isinstance(value, expected):
            raise FactoryError(ReasonCode.INVALID_FIELD, field=name)


def _check_keys(value, path: str = "") -> None:
    """Refuse a non-string key anywhere inside a draft value (JSON would silently stringify it)."""
    if isinstance(value, dict):
        for key, item in value.items():
            if not isinstance(key, str):
                raise FactoryError(ReasonCode.INVALID_FIELD, field=path or None)
            _check_keys(item, f"{path}.{key}" if path else key)
    elif isinstance(value, list | tuple):
        for index, item in enumerate(value):
            _check_keys(item, f"{path}[{index}]")


def _check_time_limit(launch_description: dict) -> None:
    """Refuse a named limit that is not a whole number of seconds in range (005 FR-008)."""
    if "time_limit_seconds" not in launch_description:
        return
    limit = launch_description["time_limit_seconds"]
    # bool is an int subclass, so `true` would otherwise seal as a one-second limit.
    is_whole = isinstance(limit, int) and not isinstance(limit, bool)
    if not (is_whole and 1 <= limit <= _MAX_TIME_LIMIT_SECONDS):
        raise FactoryError(ReasonCode.INVALID_FIELD, field="launch_description.time_limit_seconds")


def _check_allow_paths(predicate: dict) -> None:
    if "allow_paths" in predicate and allow_paths_problem(predicate["allow_paths"]):
        raise FactoryError(ReasonCode.INVALID_FIELD, field="allow_paths")


def _check_valid(draft: dict) -> None:
    _check_types(draft)
    _check_time_limit(draft["launch_description"])
    base_sha = draft["base_sha"]
    if not (isinstance(base_sha, str) and len(base_sha) == 40 and _HEX.issuperset(base_sha)):
        raise FactoryError(ReasonCode.INVALID_FIELD, field="base_sha")
    # Ahead of the float rule, which would name a sub-field, and of hashing, which crashes on a
    # non-UTF-8 entry.
    _check_allow_paths(draft["deliverable_predicate"])
    check_sealed_values(draft)


def _scan_draft(draft: dict) -> None:
    scanned = {name: draft[name] for name in _SCANNED_FIELDS if name in draft}
    predicate = draft["deliverable_predicate"]
    if isinstance(predicate, dict) and "verify" in predicate:
        scanned["deliverable_predicate"] = {"verify": predicate["verify"]}
    scan_secrets(scanned)


_MAX_ID_ATTEMPTS = 8
# A StoreConflict means the order moved since it was read: re-read and re-check, at most this many
# conflicts in one operation before giving up (FR-007).
_MAX_CONFLICTS = 5

# The fixed fields reads return (FR-015); nothing approval-, hash- or runner-derived.
_SUMMARY_FIELDS = ("order_id", "repo", "status", "created_at", "updated_at", "reason")
_LIST_FIELDS = ("order_id", "repo", "status", "updated_at")

# Tokens of launches in flight in this process; a marker's token must be here to count as live.
_LIVE_TOKENS: set[str] = set()


class OrderCore(RunControl, Verification):
    def __init__(
        self,
        store_root,
        runners,
        *,
        clock=None,
        ids=None,
        launch_grace=60,
        store_options=None,
        verifier=None,
        verify_limits=None,
        toolchain_dirs: Sequence[str] = (),
        protected_dirs: Sequence[str | os.PathLike[str]] = (),
    ):
        self._clock = clock if clock is not None else _utc_now
        self._runners = runners
        self._verifier = verifier
        self._verify_limits = verify_limits
        # From the operator's configuration only: no draft field can name one (009 FR-010).
        self._toolchain_dirs = tuple(toolchain_dirs)
        self._protected_dirs = (store_root, *protected_dirs)
        self._launch_grace = launch_grace
        self._ids = ids if ids is not None else (lambda: secrets.token_hex(8))
        options = dict(store_options or {})
        self._wait_seconds = options.get("wait_seconds", DEFAULT_WAIT_SECONDS)
        self._store = SqliteStore(store_root, clock=self._clock, **options)
        self._retry_lock = threading.Lock()
        self.conflict_retries = 0  # StoreConflicts retried so far; tests read it

    def _retrying(self, operation):
        """Run ``operation`` again, from its first read, each time the order moved under it.

        Gives up with STORE_BUSY after five conflicts or once ``wait_seconds`` has passed; nothing
        has been written by the attempts that lost (FR-007).
        """
        deadline = time.monotonic() + self._wait_seconds
        conflicts = 0
        while True:
            try:
                return operation()
            except StoreConflict:
                conflicts += 1
                if conflicts >= _MAX_CONFLICTS or time.monotonic() >= deadline:
                    raise FactoryError(ReasonCode.STORE_BUSY) from None
                with self._retry_lock:
                    self.conflict_retries += 1

    def _check_toolchain_dirs(self, toolchain_dirs):
        """Refuse an entry that would open a credential location, the factory's data or the home.

        Asked at seal and again before the commands run, as a path can come to lead elsewhere.
        """
        home = pw_home()
        if any(
            is_unsafe_toolchain_dir(entry, home=home, factory_dirs=self._protected_dirs)
            for entry in toolchain_dirs
        ):
            raise FactoryError(ReasonCode.INVALID_FIELD, field="toolchain_dirs")

    def _check_git_filters(self, repo, base_sha):
        """Refuse a repository that uses a git filter (009 FR-010)."""
        if self._verifier is None or not isinstance(repo, str):
            return
        try:
            found = self._verifier.uses_git_filter(repo, base_sha)
        except Exception:  # noqa: BLE001 - the port's exception is never stored or chained
            found = None
        # Raised outside the `except` block: inside it the port's exception would be chained.
        if found is None:
            raise FactoryError(ReasonCode.INVALID_FIELD, field="repo")
        if found:
            raise FactoryError(ReasonCode.GIT_FILTER_UNSUPPORTED, field="repo")

    def create_order(self, actor, fields):
        check_actor("create_order", actor)
        _check_fields(fields)
        self._check_git_filters(fields.get("repo"), fields.get("base_sha"))
        now = self._clock().isoformat()
        event = {
            "type": "created",
            "actor": actor,
            "reason": None,
            "from_status": None,
            "to_status": INITIAL_STATUS,
            "at": now,
        }
        # The id is drawn here; a store that already holds it raises IdCollision and the record
        # is rebuilt with a fresh one, so an existing order is never touched.
        for _ in range(_MAX_ID_ATTEMPTS):
            order_id = f"ord_{self._ids()}"
            try:
                return self._store.create_order(
                    {
                        "order_id": order_id,
                        "status": INITIAL_STATUS,
                        "repo": fields.get("repo"),
                        "created_at": now,
                        "updated_at": now,
                        "draft": dict(fields),
                        "approval": None,
                        "launch_attempt": None,
                        "response": None,
                        "reason": None,
                    },
                    event,
                )
            except IdCollision:
                continue
        raise FactoryError(ReasonCode.UNSAFE_STORE_PATH)

    def update_draft(self, actor, order_id, fields):
        check_actor("update_draft", actor)
        self._retrying(lambda: self._update_draft(actor, order_id, fields))

    def _update_draft(self, actor, order_id, fields):
        order = self._store.read_order(order_id)
        if order["status"] != "draft":
            raise FactoryError(ReasonCode.ORDER_SEALED)
        _check_fields(fields)
        now = self._clock().isoformat()
        record = {**order, "draft": {**order["draft"], **fields}, "updated_at": now}
        if "repo" in fields:
            record["repo"] = fields["repo"]
        event = _event("draft_updated", actor, "draft", "draft", now)
        self._store.commit(order_id, record, event, order["version"])

    def seal_order(self, actor, order_id):
        check_actor("seal_order", actor)
        return self._retrying(lambda: self._seal_order(actor, order_id))

    def _seal_order(self, actor, order_id):
        order = self._store.read_order(order_id)
        sealed = transition(order["status"], "sealed")
        draft = order["draft"]
        _check_required(draft)
        _check_valid(draft)
        if not isinstance(draft["runner_id"], str) or draft["runner_id"] not in self._runners:
            raise FactoryError(ReasonCode.UNKNOWN_RUNNER, field="runner_id")
        _scan_draft(draft)
        self._check_git_filters(draft["repo"], draft["base_sha"])
        self._check_toolchain_dirs(self._toolchain_dirs)
        now = self._clock().isoformat()
        # Defaulted here, not in the draft, so the request hash covers the limit (005 FR-008).
        launch_description = {
            "time_limit_seconds": _DEFAULT_TIME_LIMIT_SECONDS,
            **draft["launch_description"],
        }
        target_branch = f"factory/{order_id}"
        args = launch_description.get("args")
        if isinstance(args, Mapping) and "branch" not in args:  # list-valued or absent `args` seal as given
            launch_description["args"] = {**args, "branch": target_branch}
        request = {
            **draft,
            "launch_description": launch_description,
            # A new dict, so the stored draft is never mutated; the filled branch is hashed.
            "deliverable_predicate": {"branch": target_branch, **draft["deliverable_predicate"]},
            "order_id": order_id,
            "target_branch": target_branch,
            "toolchain_dirs": list(self._toolchain_dirs),
        }
        request["request_hash"] = request_hash(request)
        record = {**order, "status": sealed, "draft": None, "updated_at": now}
        event = _event("sealed", actor, "draft", "sealed", now)
        # The request is written inside the commit, before the order record (FR-014).
        self._store.commit(order_id, record, event, order["version"], request=request)
        return request["request_hash"]

    def dispatch(self, actor, order_id, approval):
        try:
            self._store.read_order(order_id)
        except FactoryError:
            # An unknown id writes nothing; the actor is still checked first (FR-020, FR-019).
            check_actor("dispatch", actor)
            raise
        runner, request, token = self._retrying(
            lambda: self._begin_dispatch(actor, order_id, approval)
        )
        # No lock is held across the runner call (research R5): other dispatches are refused
        # ALREADY_DISPATCHED meanwhile, and the in-flight marker tells resolve a launch is live.
        # The token was registered in `_commit_launching`, before the commit became visible, and
        # stays live until the second phase has cleared the marker (so resolve never sees a gap).
        handle, unknown, refusal = None, False, None
        try:
            try:
                handle = runner.launch(order_id, request["launch_description"])
            except RunnerRefused as refused:
                if refused.code in REFUSAL_CODES:
                    refusal = refused.code
                else:
                    unknown = True
            except Exception:  # noqa: BLE001 - any runner failure is an unknown outcome (R6)
                # Record only that it happened; the runner's exception is never stored or chained.
                unknown = True
            try:
                if refusal is not None:
                    status = self._retrying(lambda: self._record_refusal(order_id, refusal))
                elif unknown:
                    status = self._retrying(lambda: self._record_unknown_outcome(order_id))
                else:
                    status = self._retrying(lambda: self._store_handle(order_id, handle, actor))
            except FactoryError as busy:
                if busy.code != ReasonCode.STORE_BUSY:
                    raise
                # The launch happened but the store stayed busy: the order stays launching and
                # resolve finds the launch (FR-007, FR-008).
                unknown = True
                status = "launching"
                self._release_marker_best_effort(order_id)
        finally:
            _LIVE_TOKENS.discard(token)
        if unknown:
            # Raised outside the except block, so the runner's exception is neither
            # __cause__ nor __context__ (research R6).
            raise FactoryError(ReasonCode.LAUNCH_OUTCOME_UNKNOWN)
        return status

    def _begin_dispatch(self, actor, order_id, approval):
        """Phase one: check, refuse with an audit event, or commit ``launching`` and the marker."""
        order = self._store.read_order(order_id)
        try:
            check_actor("dispatch", actor)
            request = self._check_dispatchable(order_id, order, approval)
        except FactoryError as refusal:
            self._audit_refusal(order_id, order, refusal.code)
            raise
        runner = self._runners[request["runner_id"]]
        token = self._commit_launching(
            order_id, order, request["request_hash"], actor, approval["source"]
        )
        return runner, request, token

    def resolve(self, actor, order_id):
        """Settle a `launching` order by runner lookup only; never launches (FR-010, FR-021)."""
        check_actor("resolve", actor)
        self._store.read_order(order_id)  # an unknown id is ORDER_NOT_FOUND, after the actor check
        settled, runner = self._retrying(lambda: self._begin_resolve(order_id))
        if runner is None:
            return settled
        # No lock is held across the runner call (research R5).
        handle, failed = None, False
        try:
            handle = runner.lookup(order_id)
        except Exception:  # noqa: BLE001 - any lookup failure is inconclusive (R6)
            # Record only that it happened; the runner's exception is never stored or chained.
            failed = True
        return self._retrying(lambda: self._finish_resolve(order_id, handle, failed))

    def _begin_resolve(self, order_id):
        order = self._store.read_order(order_id)
        if order["status"] != "launching":
            raise FactoryError(ReasonCode.INVALID_TRANSITION)
        if self._launch_in_flight(order.get("launch_attempt")):
            return self._record_inconclusive(order_id, order), None
        request = self._store.read_request(order_id)
        if self._hash_of(request) != request.get("request_hash"):
            raise FactoryError(ReasonCode.HASH_MISMATCH)
        return None, self._runners[request["runner_id"]]

    def _finish_resolve(self, order_id, handle, failed):
        order = self._store.read_order(order_id)
        if order["status"] != "launching":
            return order["status"]  # settled meanwhile (e.g. dispatch stored its handle)
        if failed:
            return self._record_inconclusive(order_id, order)
        if handle is None:
            return self._commit_resolution(order_id, order, "failed", None)
        return self._commit_resolution(order_id, order, "running", handle)

    def cancel_order(self, actor, order_id):
        """Cancel a sealed or running order; any other state is refused with no event (FR-017).

        A running order's session is then stopped and released, after ``cancelled`` is committed;
        a teardown that does not finish raises, and the order stays ``cancelled`` (005 FR-012).
        """
        check_actor("cancel_order", actor)
        self._store.read_order(order_id)  # an unknown id is ORDER_NOT_FOUND, after the actor check
        previous, status = self._retrying(lambda: self._cancel_order(actor, order_id))
        if previous == "running":
            self._teardown_cancelled(order_id)
        return status

    def _cancel_order(self, actor, order_id):
        order = self._store.read_order(order_id)
        status = transition(order["status"], "cancelled")  # a refusal writes nothing
        now = self._clock().isoformat()
        event = _event("cancelled", actor, order["status"], status, now)
        record = {**order, "status": status, "updated_at": now}
        self._store.commit(order_id, record, event, order["version"])
        return order["status"], status

    def get_order(self, actor, order_id):
        """The fixed-field summary of one order; read-only, reads only (FR-015, FR-013)."""
        check_actor("get_order", actor)
        order = self._store.read_order(order_id)
        return {name: order.get(name) for name in _SUMMARY_FIELDS}

    def get_events(self, actor, order_id):
        """The order's events in seq order; read-only (FR-012)."""
        check_actor("get_events", actor)
        self._store.read_order(order_id)  # an unknown id is ORDER_NOT_FOUND, not an empty list
        return self._store.read_events(order_id)

    def list_orders(self, actor, repo=None, status=None):
        """List `{order_id, repo, status, updated_at}` for complete orders; read-only (FR-013)."""
        check_actor("list_orders", actor)
        if status is not None and (not isinstance(status, str) or status not in TRANSITIONS):
            raise FactoryError(ReasonCode.INVALID_FILTER, field="status")
        listed = []
        for order_id in self._store.list_order_ids():
            try:
                order = self._store.read_order(order_id)
            except FactoryError as refusal:
                if refusal.code != ReasonCode.ORDER_NOT_FOUND:
                    raise
                continue  # vanished between the listing and the read
            if repo is not None and order.get("repo") != repo:
                continue
            if status is not None and order.get("status") != status:
                continue
            listed.append({name: order.get(name) for name in _LIST_FIELDS})
        return listed

    def sealed_hash(self, actor, order_id):
        """The sealed request hash of a `sealed` order, else None; read-only (FR-002, FR-004)."""
        check_actor("sealed_hash", actor)
        if self._store.read_order(order_id)["status"] != "sealed":
            return None
        return self._store.read_request(order_id).get("request_hash")

    def get_allow_paths(self, actor, order_id):
        """The sealed allow list of one order, escaped; read-only (008 FR-010, FR-011).

        None for a draft, and for a sealed value that FR-009 refuses.
        """
        check_actor("get_allow_paths", actor)
        if self._store.read_order(order_id)["status"] == "draft":
            return None
        predicate = self._store.read_request(order_id)["deliverable_predicate"]
        allow_paths = predicate.get("allow_paths", [])
        if allow_paths_problem(allow_paths):
            return None
        # Actor `model` may read this, so no raw path leaves the core.
        return [escape(entry) for entry in allow_paths]

    def list_artefacts(self, actor, order_id):
        """The order's artefacts as (seq, kind, sha256, bytes, saved_at), no paths; read-only (FR-002)."""
        check_actor("list_artefacts", actor)
        return self._store.read_artefacts(order_id)

    def _launch_in_flight(self, marker):
        """True while a marker may belong to a launch that is still running or too young to doubt."""
        if marker is None:
            return False
        if self._marker_process_alive(marker):
            return True
        started = datetime.fromisoformat(marker["started_at"])
        return (self._clock() - started).total_seconds() < self._launch_grace

    @staticmethod
    def _marker_process_alive(marker):
        pid, token = marker["pid"], marker["process_token"]
        if pid == os.getpid():
            # The token lives only in the dispatching process's memory: a reused pid never matches.
            return token in _LIVE_TOKENS
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        except OSError:
            pass  # exists but is not ours to signal
        recorded = marker.get("pid_start")
        current = process_identity.proc_start_ticks(pid)
        # A live pid that started at another time is a reused pid, not the launcher.
        return recorded is None or current is None or recorded == current

    def _record_inconclusive(self, order_id, order):
        """Append the one event-only `resolution_inconclusive` event."""
        event = _event("resolution_inconclusive", "core", "launching", "launching", None)
        event["at"] = self._clock().isoformat()
        self._store.append_event(order_id, {**event, "version": order["version"]}, order["version"])
        return "launching"

    def _commit_resolution(self, order_id, order, target, handle):
        """Commit launching -> running (handle found) or failed (LAUNCH_NOT_FOUND)."""
        now = self._clock().isoformat()
        found = target == "running"
        new_status = transition("launching", target)
        event = _event(
            "launched" if found else "failed",
            "core",
            "launching",
            new_status,
            now,
            reason=None if found else ReasonCode.LAUNCH_NOT_FOUND.value,
        )
        record = {
            **order,
            "status": new_status,
            "response": {"handle": handle, "launched_at": now} if found else None,
            "reason": event["reason"],
            "launch_attempt": None,
            "updated_at": now,
        }
        self._store.commit(order_id, record, event, order["version"])
        return target

    def _commit_launching(self, order_id, order, sealed_hash, actor, source):
        """Commit sealed -> launching: approval recorded, attempt consumed, marker set."""
        now = self._clock().isoformat()
        token = secrets.token_hex(8)
        launching = transition("sealed", "launching")
        event = _event(
            "dispatched",
            actor,
            "sealed",
            launching,
            now,
            request_hash=sealed_hash,
            approval_source=source,
        )
        record = {
            **order,
            "status": launching,
            "approval": {"source": source, "request_hash": sealed_hash, "at": now},
            "launch_attempt": {
                "pid": os.getpid(),
                "process_token": token,
                "started_at": now,
                "pid_start": process_identity.proc_start_ticks(os.getpid()),
            },
            "updated_at": now,
        }
        # Registered before the commit becomes visible, so a same-process resolve never sees
        # a marker whose token is missing; dispatch discards it once the launch is settled.
        _LIVE_TOKENS.add(token)
        try:
            self._store.commit(order_id, record, event, order["version"])
        except BaseException:
            _LIVE_TOKENS.discard(token)
            raise
        return token

    def _store_handle(self, order_id, handle, actor):
        """Second phase after a launch that returned `handle`; returns the final status."""
        order = self._store.read_order(order_id)
        status = order["status"]
        stored = order.get("response")
        now = self._clock().isoformat()
        if status == "running" and isinstance(stored, dict) and stored.get("handle") == handle:
            # The same handle is already stored: only the marker is left to clear, no event.
            self._clear_marker(order_id, order)
            return status
        response = {"handle": handle, "launched_at": now}
        record = {**order, "response": response, "launch_attempt": None, "updated_at": now}
        if status == "launching":
            new_status = transition("launching", "running")
            event = _event("launched", actor, "launching", new_status, now)
            record["status"] = new_status
        else:
            # The order moved on while the runner call was in flight: keep the handle, no transition.
            event = _event("late_handle", "core", status, status, now)
        self._store.commit(order_id, record, event, order["version"])
        return record["status"]

    def _record_refusal(self, order_id, code):
        """Second phase after a refused launch: commit launching -> failed with the code."""
        order = self._store.read_order(order_id)
        if order["status"] != "launching":
            self._clear_marker(order_id, order)
            return order["status"]
        now = self._clock().isoformat()
        new_status = transition("launching", "failed")
        event = _event("failed", "core", "launching", new_status, now, reason=code)
        record = {
            **order,
            "status": new_status,
            "reason": code,
            "launch_attempt": None,
            "updated_at": now,
        }
        self._store.commit(order_id, record, event, order["version"])
        return new_status

    def _record_unknown_outcome(self, order_id):
        """Second phase after a launch that raised: the order stays launching."""
        order = self._store.read_order(order_id)
        if order["status"] != "launching":
            self._clear_marker(order_id, order)
            return order["status"]
        now = self._clock().isoformat()
        event = _event(
            "launch_outcome_unknown",
            "core",
            "launching",
            "launching",
            now,
            reason=ReasonCode.LAUNCH_OUTCOME_UNKNOWN.value,
        )
        record = {**order, "launch_attempt": None, "updated_at": now}
        self._store.commit(order_id, record, event, order["version"])
        return "launching"

    def _release_marker_best_effort(self, order_id):
        """After a busy second phase, try once more to clear the persisted marker.

        Another process's resolve treats a marker whose pid is alive as a live launch, so a marker
        left behind by a long-lived dispatcher would block recovery. A store that is still busy
        leaves it, and resolve recovers once this process exits or the store frees up.
        """
        try:
            self._retrying(lambda: self._clear_marker(order_id, self._store.read_order(order_id)))
        except FactoryError:
            pass

    def _clear_marker(self, order_id, order):
        """Clear the in-flight marker without a commit: no version bump, so no event is owed."""
        if order.get("launch_attempt") is not None:
            self._store.clear_marker(order_id, order["version"])

    def _check_dispatchable(self, order_id, order, approval):
        """Refuse in the FR-019 order (the actor was checked first); read-only."""
        status = order["status"]
        if status == "cancelled":
            raise FactoryError(ReasonCode.ORDER_CANCELLED)
        if status == "draft":
            raise FactoryError(ReasonCode.NOT_SEALED)
        if status != "sealed":
            raise FactoryError(ReasonCode.ALREADY_DISPATCHED)
        request = self._store.read_request(order_id)
        # Re-checked before any commit, so a refusal consumes no approval (contract: dispatch).
        runner_id = request.get("runner_id")
        if not isinstance(runner_id, str) or runner_id not in self._runners:
            raise FactoryError(ReasonCode.UNKNOWN_RUNNER, field="runner_id")
        sealed_hash = request.get("request_hash")
        if self._hash_of(request) != sealed_hash:
            raise FactoryError(ReasonCode.HASH_MISMATCH)
        if not (isinstance(approval, dict) and approval.get("request_hash") == sealed_hash):
            raise FactoryError(ReasonCode.APPROVAL_REQUIRED)
        # The source is explicit and closed (FR-004); a missing or unknown one consumes nothing.
        source = approval.get("source")
        if not isinstance(source, str) or source not in APPROVAL_SOURCES:
            raise FactoryError(ReasonCode.APPROVAL_REQUIRED)
        return request

    @staticmethod
    def _hash_of(request):
        try:
            return request_hash(request)
        except (ValueError, TypeError) as exc:  # e.g. a NaN/Infinity a tamperer wrote in
            raise FactoryError(ReasonCode.HASH_MISMATCH) from exc

    def _audit_refusal(self, order_id, order, code):
        """Append the one event-only `dispatch_refused` event."""
        event = _event(
            "dispatch_refused",
            "core",
            order["status"],
            order["status"],
            self._clock().isoformat(),
            reason=code.value,
        )
        self._store.append_event(order_id, {**event, "version": order["version"]}, order["version"])
