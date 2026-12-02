"""The order core: draft creation and update (FR-001, FR-004, FR-009, FR-012, FR-020)."""

import json
import os
import secrets
import threading
from datetime import UTC, datetime

from software_factory.errors import FactoryError, ReasonCode
from software_factory.hashing import check_sealed_values, request_hash
from software_factory.lifecycle import TRANSITIONS, check_actor, transition
from software_factory.secrets_scan import scan_secrets
from software_factory.store import Store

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


def _check_valid(draft: dict) -> None:
    _check_types(draft)
    base_sha = draft["base_sha"]
    if not (isinstance(base_sha, str) and len(base_sha) == 40 and _HEX.issuperset(base_sha)):
        raise FactoryError(ReasonCode.INVALID_FIELD, field="base_sha")
    check_sealed_values(draft)


def _scan_draft(draft: dict) -> None:
    scanned = {name: draft[name] for name in _SCANNED_FIELDS if name in draft}
    predicate = draft["deliverable_predicate"]
    if isinstance(predicate, dict) and "verify" in predicate:
        scanned["deliverable_predicate"] = {"verify": predicate["verify"]}
    scan_secrets(scanned)


def _pid_start(pid: int) -> int | None:
    """Start time of `pid` in clock ticks (/proc/<pid>/stat field 22); None where unavailable."""
    try:
        with open(f"/proc/{pid}/stat") as fh:
            stat = fh.read()
        return int(stat[stat.rindex(")") + 2 :].split()[19])
    except (OSError, ValueError, IndexError):
        return None


_MAX_ID_ATTEMPTS = 8

# The fixed fields reads return (FR-015); nothing approval-, hash- or runner-derived.
_SUMMARY_FIELDS = ("order_id", "repo", "status", "created_at", "updated_at", "reason")
_LIST_FIELDS = ("order_id", "repo", "status", "updated_at")

# Tokens of launches in flight in this process; a marker's token must be here to count as live.
_LIVE_TOKENS: set[str] = set()


class _IdCollision(Exception):
    """The store wanted a second id for one create: the offered one is already taken."""


class OrderCore:
    def __init__(self, store_root, runners, *, clock=None, ids=None, launch_grace=60):
        self._clock = clock if clock is not None else _utc_now
        self._runners = runners
        self._launch_grace = launch_grace
        self._ids = ids if ids is not None else (lambda: secrets.token_hex(8))
        self._offered = threading.local()
        self._offered.ids = []
        self._store = Store(store_root, ids=self._offered_id, clock=self._clock)

    def _offered_id(self):
        pending = getattr(self._offered, "ids", [])
        if not pending:
            raise _IdCollision
        return pending.pop()

    def create_order(self, actor, fields):
        check_actor("create_order", actor)
        _check_fields(fields)
        now = self._clock().isoformat()
        last_commit = {
            "type": "created",
            "actor": actor,
            "reason": None,
            "from_status": None,
            "to_status": "draft",
        }
        # Draw the id here so the very first write already carries `order_id` and `last_commit`
        # (version 0; the commit below makes it version 1 and the one `created` event follows):
        # a crash right after it leaves an order Store.reconcile can finish (research R3/R4).
        # The store is handed exactly that id; if it collides with an existing order the store
        # asks for another, which aborts this attempt so the record is rebuilt with a fresh id.
        for _ in range(_MAX_ID_ATTEMPTS):
            raw_id = self._ids()
            self._offered.ids = [raw_id]
            try:
                order_id = self._store.create_order(
                    {
                        "order_id": f"ord_{raw_id}",
                        "status": "draft",
                        "repo": fields.get("repo"),
                        "version": 0,
                        "created_at": now,
                        "updated_at": now,
                        "draft": dict(fields),
                        "approval": None,
                        "launch_attempt": None,
                        "response": None,
                        "reason": None,
                        "last_commit": last_commit,
                    }
                )
                break
            except _IdCollision:
                continue
            finally:
                self._offered.ids = []
        else:
            raise FactoryError(ReasonCode.UNSAFE_STORE_PATH)
        record = self._store.read_order(order_id)
        written = self._store.commit(order_id, record, last_commit)
        self._store.append_event(
            order_id, {**last_commit, "version": written["version"], "at": now}
        )
        return order_id

    def update_draft(self, actor, order_id, fields):
        check_actor("update_draft", actor)
        with self._store.lock(order_id):
            order = self._store.read_order(order_id)
            if order["status"] != "draft":
                raise FactoryError(ReasonCode.ORDER_SEALED)
            _check_fields(fields)
            if order.get("last_commit") is not None:
                # Recover a committed-but-unlogged event first, so versions stay contiguous;
                # only once this update will proceed, so a refusal writes nothing.
                self._store.reconcile(order_id)
                order = self._store.read_order(order_id)
            now = self._clock().isoformat()
            last_commit = {
                "type": "draft_updated",
                "actor": actor,
                "reason": None,
                "from_status": "draft",
                "to_status": "draft",
            }
            record = {
                **order,
                "draft": {**order["draft"], **fields},
                "updated_at": now,
            }
            if "repo" in fields:
                record["repo"] = fields["repo"]
            written = self._store.commit(order_id, record, last_commit)
            self._store.append_event(
                order_id, {**last_commit, "version": written["version"], "at": now}
            )

    def seal_order(self, actor, order_id):
        check_actor("seal_order", actor)
        with self._store.lock(order_id):
            self._store.reconcile(order_id)
            order = self._store.read_order(order_id)
            transition(order["status"], "sealed")
            draft = order["draft"]
            _check_required(draft)
            _check_valid(draft)
            if not isinstance(draft["runner_id"], str) or draft["runner_id"] not in self._runners:
                raise FactoryError(ReasonCode.UNKNOWN_RUNNER, field="runner_id")
            _scan_draft(draft)
            now = self._clock().isoformat()
            request = {
                **order["draft"],
                "order_id": order_id,
                "target_branch": f"factory/{order_id}",
            }
            request["request_hash"] = request_hash(request)
            self._write_request(order_id, request)
            last_commit = {
                "type": "sealed",
                "actor": actor,
                "reason": None,
                "from_status": "draft",
                "to_status": "sealed",
            }
            record = {**order, "status": "sealed", "draft": None, "updated_at": now}
            written = self._store.commit(order_id, record, last_commit)
            self._store.append_event(
                order_id, {**last_commit, "version": written["version"], "at": now}
            )
            return request["request_hash"]

    def dispatch(self, actor, order_id, approval):
        try:
            self._store.read_order(order_id)
        except FactoryError:
            # An unknown id writes nothing; the actor is still checked first (FR-020, FR-019).
            check_actor("dispatch", actor)
            raise
        with self._store.lock(order_id):
            self._store.reconcile(order_id)
            order = self._store.read_order(order_id)
            try:
                check_actor("dispatch", actor)
                request = self._check_dispatchable(order_id, order, approval)
            except FactoryError as refusal:
                self._audit_refusal(order_id, order, refusal.code)
                raise
            runner = self._runners[request["runner_id"]]
            token = self._commit_launching(order_id, order, request["request_hash"], actor)
        # No lock is held across the runner call (research R5): other dispatches are refused
        # ALREADY_DISPATCHED meanwhile, and the in-flight marker tells resolve a launch is live.
        # The token was registered in `_commit_launching`, before the lock was released, and stays
        # live until the second lock phase has cleared the marker (so resolve never sees a gap).
        handle, unknown = None, False
        try:
            try:
                handle = runner.launch(order_id, request["launch_description"])
            except Exception:  # noqa: BLE001 - any runner failure is an unknown outcome (R6)
                # Record only that it happened; the runner's exception is never stored or chained.
                unknown = True
            with self._store.lock(order_id):
                if unknown:
                    status = self._record_unknown_outcome(order_id)
                else:
                    status = self._store_handle(order_id, handle, actor)
        finally:
            _LIVE_TOKENS.discard(token)
        if unknown:
            # Raised outside the except block, so the runner's exception is neither
            # __cause__ nor __context__ (research R6).
            raise FactoryError(ReasonCode.LAUNCH_OUTCOME_UNKNOWN)
        return status

    def resolve(self, actor, order_id):
        """Settle a `launching` order by runner lookup only; never launches (FR-010, FR-021)."""
        check_actor("resolve", actor)
        self._store.read_order(order_id)  # an unknown id is ORDER_NOT_FOUND, after the actor check
        with self._store.lock(order_id):
            self._store.reconcile(order_id)
            order = self._store.read_order(order_id)
            if order["status"] != "launching":
                raise FactoryError(ReasonCode.INVALID_TRANSITION)
            if self._launch_in_flight(order.get("launch_attempt")):
                return self._record_inconclusive(order_id, order)
            request = self._read_request(order_id)
            if self._hash_of(request) != request.get("request_hash"):
                raise FactoryError(ReasonCode.HASH_MISMATCH)
            runner = self._runners[request["runner_id"]]
        # No lock is held across the runner call (research R5).
        handle, failed = None, False
        try:
            handle = runner.lookup(order_id)
        except Exception:  # noqa: BLE001 - any lookup failure is inconclusive (R6)
            # Record only that it happened; the runner's exception is never stored or chained.
            failed = True
        with self._store.lock(order_id):
            order = self._store.read_order(order_id)
            if order["status"] != "launching":
                return order["status"]  # settled meanwhile (e.g. dispatch stored its handle)
            if failed:
                return self._record_inconclusive(order_id, order)
            if handle is None:
                return self._commit_resolution(order_id, order, "failed", None)
            return self._commit_resolution(order_id, order, "running", handle)

    def cancel_order(self, actor, order_id):
        """Cancel a sealed or running order; any other state is refused with no event (FR-017)."""
        check_actor("cancel_order", actor)
        self._store.read_order(order_id)  # an unknown id is ORDER_NOT_FOUND, after the actor check
        with self._store.lock(order_id):
            order = self._store.read_order(order_id)
            # Validate against the on-disk status first (reconcile only appends a missing event
            # and never changes status), so a refusal writes nothing, not even a recovered event.
            transition(order["status"], "cancelled")
            self._store.reconcile(order_id)
            order = self._store.read_order(order_id)
            status = transition(order["status"], "cancelled")
            now = self._clock().isoformat()
            last_commit = {
                "type": "cancelled",
                "actor": actor,
                "reason": None,
                "from_status": order["status"],
                "to_status": status,
            }
            record = {**order, "status": status, "updated_at": now}
            written = self._store.commit(order_id, record, last_commit)
            self._store.append_event(
                order_id, {**last_commit, "version": written["version"], "at": now}
            )
            return status

    def get_order(self, actor, order_id):
        """The fixed-field summary of one order; read-only, never reconciles (FR-015, FR-013)."""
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
        current = _pid_start(pid)
        # A live pid that started at another time is a reused pid, not the launcher.
        return recorded is None or current is None or recorded == current

    def _record_inconclusive(self, order_id, order):
        """Append the one event-only `resolution_inconclusive` event; order.json is not touched."""
        self._store.append_event(
            order_id,
            {
                "type": "resolution_inconclusive",
                "actor": "core",
                "reason": None,
                "from_status": "launching",
                "to_status": "launching",
                "version": order["version"],
                "at": self._clock().isoformat(),
            },
        )
        return "launching"

    def _commit_resolution(self, order_id, order, target, handle):
        """Commit launching -> running (handle found) or failed (LAUNCH_NOT_FOUND)."""
        now = self._clock().isoformat()
        found = target == "running"
        last_commit = {
            "type": "launched" if found else "failed",
            "actor": "core",
            "reason": None if found else ReasonCode.LAUNCH_NOT_FOUND.value,
            "from_status": "launching",
            "to_status": transition("launching", target),
        }
        record = {
            **order,
            "status": target,
            "response": {"handle": handle, "launched_at": now} if found else None,
            "reason": last_commit["reason"],
            "launch_attempt": None,
            "updated_at": now,
        }
        written = self._store.commit(order_id, record, last_commit)
        self._store.append_event(order_id, {**last_commit, "version": written["version"], "at": now})
        return target

    def _commit_launching(self, order_id, order, sealed_hash, actor):
        """Commit sealed -> launching: approval recorded, attempt consumed, marker set."""
        now = self._clock().isoformat()
        token = secrets.token_hex(8)
        last_commit = {
            "type": "dispatched",
            "actor": actor,
            "reason": None,
            "from_status": "sealed",
            "to_status": "launching",
        }
        record = {
            **order,
            "status": "launching",
            "approval": {"source": "operator_signal", "request_hash": sealed_hash, "at": now},
            "launch_attempt": {
                "pid": os.getpid(),
                "process_token": token,
                "started_at": now,
                "pid_start": _pid_start(os.getpid()),
            },
            "updated_at": now,
        }
        # Registered before the commit becomes visible, so a same-process resolve never sees
        # a marker whose token is missing; dispatch discards it once the launch is settled.
        _LIVE_TOKENS.add(token)
        try:
            written = self._store.commit(order_id, record, last_commit)
            self._store.append_event(
                order_id,
                {
                    **last_commit,
                    "version": written["version"],
                    "request_hash": sealed_hash,
                    "approval_source": "operator_signal",
                    "at": now,
                },
            )
        except BaseException:
            _LIVE_TOKENS.discard(token)
            raise
        return token

    def _store_handle(self, order_id, handle, actor):
        """Second lock phase after a launch that returned `handle`; returns the final status."""
        order = self._store.read_order(order_id)
        status = order["status"]
        stored = order.get("response")
        now = self._clock().isoformat()
        if status == "running" and isinstance(stored, dict) and stored.get("handle") == handle:
            # The same handle is already stored: only the marker is left to clear, no event.
            self._clear_marker(order_id, order)
            return status
        response = {"handle": handle, "launched_at": now}
        if status == "launching":
            last_commit = {
                "type": "launched",
                "actor": actor,
                "reason": None,
                "from_status": "launching",
                "to_status": "running",
            }
            new_status = transition("launching", "running")
        else:
            # The order moved on while the runner call was in flight: keep the handle, no transition.
            last_commit = {
                "type": "late_handle",
                "actor": "core",
                "reason": None,
                "from_status": status,
                "to_status": status,
            }
            new_status = status
        record = {
            **order,
            "status": new_status,
            "response": response,
            "launch_attempt": None,
            "updated_at": now,
        }
        written = self._store.commit(order_id, record, last_commit)
        self._store.append_event(order_id, {**last_commit, "version": written["version"], "at": now})
        return new_status

    def _record_unknown_outcome(self, order_id):
        """Second lock phase after a launch that raised: the order stays launching."""
        order = self._store.read_order(order_id)
        if order["status"] != "launching":
            self._clear_marker(order_id, order)
            return order["status"]
        now = self._clock().isoformat()
        last_commit = {
            "type": "launch_outcome_unknown",
            "actor": "core",
            "reason": ReasonCode.LAUNCH_OUTCOME_UNKNOWN.value,
            "from_status": "launching",
            "to_status": "launching",
        }
        record = {**order, "launch_attempt": None, "updated_at": now}
        written = self._store.commit(order_id, record, last_commit)
        self._store.append_event(order_id, {**last_commit, "version": written["version"], "at": now})
        return "launching"

    def _clear_marker(self, order_id, order):
        """Clear the in-flight marker without a commit: no version bump, so no event is owed."""
        if order.get("launch_attempt") is not None:
            self._replace_file(order_id, "order.json", {**order, "launch_attempt": None})

    def _check_dispatchable(self, order_id, order, approval):
        """Refuse in the FR-019 order (the actor was checked first); read-only."""
        status = order["status"]
        if status == "cancelled":
            raise FactoryError(ReasonCode.ORDER_CANCELLED)
        if status == "draft":
            raise FactoryError(ReasonCode.NOT_SEALED)
        if status != "sealed":
            raise FactoryError(ReasonCode.ALREADY_DISPATCHED)
        request = self._read_request(order_id)
        # Re-checked before any commit, so a refusal consumes no approval (contract: dispatch).
        runner_id = request.get("runner_id")
        if not isinstance(runner_id, str) or runner_id not in self._runners:
            raise FactoryError(ReasonCode.UNKNOWN_RUNNER, field="runner_id")
        sealed_hash = request.get("request_hash")
        if self._hash_of(request) != sealed_hash:
            raise FactoryError(ReasonCode.HASH_MISMATCH)
        if not (isinstance(approval, dict) and approval.get("request_hash") == sealed_hash):
            raise FactoryError(ReasonCode.APPROVAL_REQUIRED)
        return request

    @staticmethod
    def _hash_of(request):
        try:
            return request_hash(request)
        except (ValueError, TypeError) as exc:  # e.g. a NaN/Infinity a tamperer wrote in
            raise FactoryError(ReasonCode.HASH_MISMATCH) from exc

    def _audit_refusal(self, order_id, order, code):
        """Append the one event-only `dispatch_refused` event; order.json is not touched."""
        self._store.append_event(
            order_id,
            {
                "type": "dispatch_refused",
                "actor": "core",
                "reason": code.value,
                "from_status": order["status"],
                "to_status": order["status"],
                "version": order["version"],
                "at": self._clock().isoformat(),
            },
        )

    def _read_request(self, order_id):
        """Read the stored request.json; an unreadable or non-object file is a tampered request."""
        store = self._store
        with store._order_dir(order_id) as dir_fd:
            try:
                fd = store._open_in(dir_fd, "request.json", os.O_RDONLY)
                with os.fdopen(fd, "rb") as fh:
                    request = json.loads(fh.read())
            except (OSError, ValueError) as exc:
                raise FactoryError(ReasonCode.HASH_MISMATCH) from exc
        if not isinstance(request, dict):
            raise FactoryError(ReasonCode.HASH_MISMATCH)
        return request

    def _write_request(self, order_id, request):
        self._replace_file(order_id, "request.json", request)

    def _replace_file(self, order_id, name, content):
        """Write `name` by atomic replace, through the order directory descriptor."""
        store = self._store
        data = json.dumps(content, sort_keys=True).encode()
        tmp_name = f".tmp-{secrets.token_hex(8)}"
        with store._order_dir(order_id) as dir_fd:
            try:
                store._write_new_file(dir_fd, tmp_name, data)
                os.replace(tmp_name, name, src_dir_fd=dir_fd, dst_dir_fd=dir_fd)
            except BaseException:
                try:
                    os.unlink(tmp_name, dir_fd=dir_fd)
                except OSError:
                    pass
                raise
            os.fsync(dir_fd)
