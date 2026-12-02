"""Per-order store: path safety, creation, enumeration.

Every filesystem operation after the root is opened goes through directory descriptors
(``dir_fd``) opened with ``O_NOFOLLOW``, so there is no check-then-use window and any symlink is
refused as ``UNSAFE_STORE_PATH`` (research R3).
"""

import errno
import fcntl
import json
import os
import re
import secrets
import stat
import threading
from contextlib import contextmanager
from datetime import datetime, timezone

from software_factory.errors import FactoryError, IdCollision, ReasonCode, StoreConflict

_ID_RE = re.compile(r"ord_[0-9a-f]{16}")
_DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
ORDER_FILE = "order.json"
REQUEST_FILE = "request.json"
EVENTS_FILE = "events.jsonl"
LOCK_FILE = "order.lock"
_MAX_CREATE_ATTEMPTS = 100
# Locks held by the current thread, keyed by (store root, order id) -> re-entrancy depth.
_held = threading.local()


def _default_ids() -> str:
    return secrets.token_hex(8)


def _utc_now() -> datetime:
    """The module's only wall-clock read; injectable via ``Store(clock=...)``."""
    return datetime.now(timezone.utc)


def _missing(field: str) -> FactoryError:
    return FactoryError(ReasonCode.MISSING_FIELD, field=field)


def _unsafe() -> FactoryError:
    return FactoryError(ReasonCode.UNSAFE_STORE_PATH)


def _not_found() -> FactoryError:
    return FactoryError(ReasonCode.ORDER_NOT_FOUND)


def _is_symlink_error(exc: OSError) -> bool:
    # Linux reports ELOOP for O_NOFOLLOW on a symlink; with O_DIRECTORY some kernels say ENOTDIR.
    return exc.errno in (errno.ELOOP, errno.ENOTDIR)


def _last_commit_of(event: dict) -> dict:
    """The ``last_commit`` marker an event implies: what reconcile needs to rebuild it."""
    return {
        "type": event["type"],
        "actor": event["actor"],
        "reason": event.get("reason"),
        "from_status": event["from_status"],
        "to_status": event["to_status"],
    }


class Store:
    def __init__(self, store_root, *, ids=None, clock=None):
        self._ids = ids if ids is not None else _default_ids
        self._clock = clock if clock is not None else _utc_now
        self._root_path = os.fspath(store_root)
        self._root_fd = self._open_root(self._root_path)

    def __del__(self):
        fd = getattr(self, "_root_fd", None)
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass

    # -- helpers reusable by later layers -------------------------------------------------

    @staticmethod
    def _open_root(path: str) -> int:
        """Open (creating as needed) the store root, walking it one component at a time.

        Every component is opened with O_NOFOLLOW relative to its parent fd, so a symlink at any
        level is ``UNSAFE_STORE_PATH`` and nothing is created behind one. Empty components
        (trailing or doubled slashes) and ``.`` are dropped. ``..`` needs no special case: it is
        opened relative to an already-verified real directory fd and is never itself a symlink.
        """
        parts = [part for part in path.split("/") if part not in ("", ".")]
        fd = os.open("/" if path.startswith("/") else ".", _DIR_FLAGS)
        created = False
        try:
            for name in parts:
                created = False
                try:
                    child = os.open(name, _DIR_FLAGS, dir_fd=fd)
                except FileNotFoundError:
                    try:
                        os.mkdir(name, 0o700, dir_fd=fd)
                        created = True
                        os.fsync(fd)  # make the new directory entry durable
                    except FileExistsError:
                        pass  # lost a creation race; the NOFOLLOW open below still vets it
                    child = os.open(name, _DIR_FLAGS, dir_fd=fd)
                except OSError as exc:
                    if _is_symlink_error(exc):
                        raise _unsafe() from exc
                    raise
                os.close(fd)
                fd = child
            if created:
                os.fchmod(fd, 0o700)  # independent of umask
        except BaseException:
            os.close(fd)
            raise
        return fd

    @staticmethod
    def _check_id(order_id) -> None:
        if not isinstance(order_id, str) or _ID_RE.fullmatch(order_id) is None:
            raise _not_found()

    def _open_order_dir(self, order_id: str) -> int:
        """Validate the id, then open the order directory through the root descriptor."""
        self._check_id(order_id)
        try:
            return os.open(order_id, _DIR_FLAGS, dir_fd=self._root_fd)
        except FileNotFoundError as exc:
            raise _not_found() from exc
        except OSError as exc:
            if _is_symlink_error(exc):
                raise _unsafe() from exc
            raise

    @contextmanager
    def _order_dir(self, order_id: str):
        fd = self._open_order_dir(order_id)
        try:
            yield fd
        finally:
            os.close(fd)

    @staticmethod
    def _open_in(dir_fd: int, name: str, flags: int, mode: int = 0o600) -> int:
        """Open ``name`` inside ``dir_fd``, never following a symlink."""
        try:
            return os.open(name, flags | os.O_NOFOLLOW | os.O_CLOEXEC, mode, dir_fd=dir_fd)
        except OSError as exc:
            if exc.errno == errno.ELOOP:
                raise _unsafe() from exc
            raise

    def _write_new_file(self, dir_fd: int, name: str, data: bytes) -> None:
        fd = self._open_in(dir_fd, name, os.O_WRONLY | os.O_CREAT | os.O_EXCL)
        try:
            os.fchmod(fd, 0o600)  # independent of umask
            view = memoryview(data)
            while view:
                view = view[os.write(fd, view) :]
            os.fsync(fd)
        finally:
            os.close(fd)

    # -- public API ---------------------------------------------------------------------

    def create_order(self, record, event=None):
        """Create an order directory and return its id.

        With ``event`` (the seam shape the new store shares) the record carries its own
        ``order_id``; the order is written at version 1 together with its one ``created`` event
        (version 1, seq 1) in a single directory rename, and a taken id is ``IdCollision``. Without
        ``event`` (the 001 shape, kept until PR 5) the store draws the id and the caller commits.
        """
        if event is None:
            return self._create_drawn(record)
        order_id = record.get("order_id")
        self._check_id(order_id)
        written = {**record, "version": 1, "last_commit": _last_commit_of(event)}
        stored_event = {**event, "order_id": order_id, "seq": 1, "version": 1}
        files = {
            ORDER_FILE: json.dumps(written, sort_keys=True).encode(),
            EVENTS_FILE: json.dumps(stored_event, sort_keys=True).encode() + b"\n",
            LOCK_FILE: b"",
        }
        self._publish_dir(order_id, files)
        return order_id

    def _create_drawn(self, record):
        data = json.dumps(record, sort_keys=True).encode()
        for _ in range(_MAX_CREATE_ATTEMPTS):
            order_id = f"ord_{self._ids()}"
            self._check_id(order_id)
            try:
                self._publish_dir(order_id, {ORDER_FILE: data})
            except IdCollision:
                continue
            return order_id
        raise FactoryError(ReasonCode.UNSAFE_STORE_PATH)

    def _publish_dir(self, order_id: str, files: dict) -> None:
        """Write ``files`` into a temp directory, then claim ``order_id`` and rename over it."""
        tmp_name = f".tmp-{secrets.token_hex(8)}"
        os.mkdir(tmp_name, 0o700, dir_fd=self._root_fd)
        try:
            tmp_fd = os.open(tmp_name, _DIR_FLAGS, dir_fd=self._root_fd)
            try:
                os.fchmod(tmp_fd, 0o700)
                for name, data in files.items():
                    self._write_new_file(tmp_fd, name, data)
                os.fsync(tmp_fd)
            finally:
                os.close(tmp_fd)
            # Claim the final name exclusively (mkdir fails if anything exists there), then
            # rename over the empty placeholder: never merges into an existing order.
            try:
                os.mkdir(order_id, 0o700, dir_fd=self._root_fd)
            except FileExistsError:
                self._remove_tmp(tmp_name)
                raise IdCollision from None
            try:
                os.rename(tmp_name, order_id, src_dir_fd=self._root_fd, dst_dir_fd=self._root_fd)
            except BaseException:
                os.rmdir(order_id, dir_fd=self._root_fd)
                raise
            os.fsync(self._root_fd)
        except BaseException:
            self._remove_tmp(tmp_name)
            raise

    def _remove_tmp(self, tmp_name: str) -> None:
        try:
            fd = os.open(tmp_name, _DIR_FLAGS, dir_fd=self._root_fd)
        except OSError:
            return
        try:
            for name in os.listdir(fd):
                try:
                    os.unlink(name, dir_fd=fd)
                except OSError:
                    pass
        finally:
            os.close(fd)
        try:
            os.rmdir(tmp_name, dir_fd=self._root_fd)
        except OSError:
            pass

    def read_order(self, order_id):
        with self._order_dir(order_id) as dir_fd:
            try:
                fd = self._open_in(dir_fd, ORDER_FILE, os.O_RDONLY)
            except FileNotFoundError as exc:
                raise _not_found() from exc
            with os.fdopen(fd, "rb") as fh:
                return json.loads(fh.read())

    def list_order_ids(self):
        result = []
        for name in os.listdir(self._root_fd):
            if _ID_RE.fullmatch(name) is None:
                continue
            try:
                st = os.stat(name, dir_fd=self._root_fd, follow_symlinks=False)
            except OSError:
                continue
            if not stat.S_ISDIR(st.st_mode):
                continue
            try:
                dir_fd = os.open(name, _DIR_FLAGS, dir_fd=self._root_fd)
            except OSError:
                continue
            try:
                try:
                    fst = os.stat(ORDER_FILE, dir_fd=dir_fd, follow_symlinks=False)
                except OSError:
                    continue
                if stat.S_ISREG(fst.st_mode):
                    result.append(name)
            finally:
                os.close(dir_fd)
        return sorted(result)

    @contextmanager
    def lock(self, order_id):
        """Per-order exclusive lock (context manager).

        Each outermost acquisition opens a fresh descriptor on ``order.lock`` and takes
        ``flock(LOCK_EX)`` on it. A thread that already holds the lock re-enters without
        flocking again (a second fresh-descriptor flock in the same thread would deadlock).
        Held locks are keyed by the order directory's (st_dev, st_ino), so every spelling of
        the same store root maps to the same lock.
        """
        locks = _held.__dict__.setdefault("locks", {})
        with self._order_dir(order_id) as dir_fd:
            st = os.fstat(dir_fd)
            key = (st.st_dev, st.st_ino)
            if key in locks:
                locks[key] += 1
                try:
                    yield
                finally:
                    locks[key] -= 1
                    if locks[key] == 0:
                        del locks[key]
                return
            fd = self._open_in(dir_fd, LOCK_FILE, os.O_RDWR | os.O_CREAT)
            try:
                os.fchmod(fd, 0o600)  # independent of umask
                fcntl.flock(fd, fcntl.LOCK_EX)
                locks[key] = 1
                try:
                    yield
                finally:
                    del locks[key]
            finally:
                os.close(fd)  # closing releases the flock

    def commit(self, order_id, record, event, expected_version=None, request=None):
        """Replace order.json at version+1 and log the commit's one event.

        With ``expected_version`` this is the seam operation: a stale version is
        ``StoreConflict`` and writes nothing; ``last_commit`` is derived from ``event``; a missing
        event of an earlier crashed commit is recovered first; ``request`` (the sealed request)
        is written before the order. Without it (the 001 shape, kept until PR 5) the third
        argument is the ``last_commit`` and the caller appends the event itself.
        """
        if expected_version is None:
            return self._commit_legacy(order_id, record, event)
        with self.lock(order_id):
            self.reconcile(order_id)
            stored = self.read_order(order_id)
            if stored["version"] != expected_version:
                raise StoreConflict
            if request is not None:
                self.write_request(order_id, request)
            written = self._replace_order(
                order_id,
                {**record, "version": expected_version + 1, "last_commit": _last_commit_of(event)},
            )
            self.append_event(order_id, {**event, "version": written["version"]})
            return written

    def _commit_legacy(self, order_id, record, last_commit):
        with self.lock(order_id):
            stored = self.read_order(order_id)
            return self._replace_order(
                order_id, {**record, "version": stored["version"] + 1, "last_commit": last_commit}
            )

    def _replace_order(self, order_id, written):
        self._replace_file(order_id, ORDER_FILE, written)
        return written

    def clear_marker(self, order_id, expected_version):
        """Clear the in-flight launch marker: no event, no version change."""
        with self.lock(order_id):
            stored = self.read_order(order_id)
            if stored["version"] != expected_version:
                raise StoreConflict
            if stored.get("launch_attempt") is not None:
                self._replace_file(order_id, ORDER_FILE, {**stored, "launch_attempt": None})

    def read_request(self, order_id):
        """The stored request.json; unreadable or not an object is a tampered request."""
        with self._order_dir(order_id) as dir_fd:
            try:
                fd = self._open_in(dir_fd, REQUEST_FILE, os.O_RDONLY)
                with os.fdopen(fd, "rb") as fh:
                    request = json.loads(fh.read())
            except (OSError, ValueError) as exc:
                raise FactoryError(ReasonCode.HASH_MISMATCH) from exc
        if not isinstance(request, dict):
            raise FactoryError(ReasonCode.HASH_MISMATCH)
        return request

    def write_request(self, order_id, request):
        self._replace_file(order_id, REQUEST_FILE, request)

    def _replace_file(self, order_id, name, content):
        """Write ``name`` by atomic replace, through the order directory descriptor."""
        data = json.dumps(content, sort_keys=True).encode()
        tmp_name = f".tmp-{secrets.token_hex(8)}"
        with self._order_dir(order_id) as dir_fd:
            try:
                self._write_new_file(dir_fd, tmp_name, data)
                os.replace(tmp_name, name, src_dir_fd=dir_fd, dst_dir_fd=dir_fd)
            except BaseException:
                try:
                    os.unlink(tmp_name, dir_fd=dir_fd)
                except OSError:
                    pass
                raise
            os.fsync(dir_fd)

    @staticmethod
    def _read_all(fd: int) -> bytes:
        chunks = []
        while chunk := os.read(fd, 1 << 20):
            chunks.append(chunk)
        return b"".join(chunks)

    @staticmethod
    def _complete_events(raw: bytes) -> tuple[list[dict], int]:
        """Parse newline-terminated lines; return them and the length of the complete prefix."""
        end = raw.rfind(b"\n") + 1
        events = [json.loads(line) for line in raw[:end].split(b"\n") if line]
        return events, end

    def append_event(self, order_id, event, expected_version=None):
        """Append one event; with ``expected_version`` a stale version is ``StoreConflict``."""
        with self.lock(order_id):
            if expected_version is not None:
                self.reconcile(order_id)  # an earlier crashed commit's event goes first
                if self.read_order(order_id)["version"] != expected_version:
                    raise StoreConflict
            return self._append_event(order_id, event)

    def _append_event(self, order_id, event):
        with self._order_dir(order_id) as dir_fd:
            try:
                fd = self._open_in(dir_fd, EVENTS_FILE, os.O_RDWR | os.O_APPEND)
                created = False
            except FileNotFoundError:
                fd = self._open_in(dir_fd, EVENTS_FILE, os.O_RDWR | os.O_CREAT | os.O_APPEND)
                created = True
            try:
                # Exclusive on this open file description: a reader's shared flock waits, so
                # it can never straddle the torn-tail repair. Closing the fd releases it.
                fcntl.flock(fd, fcntl.LOCK_EX)
                os.fchmod(fd, 0o600)  # independent of umask
                events, end = self._complete_events(self._read_all_from_start(fd))
                size = os.fstat(fd).st_size
                if end < size:
                    os.ftruncate(fd, end)  # drop a torn final line: the only allowed repair
                seq = events[-1]["seq"] + 1 if events else 1
                stored = {**event, "order_id": order_id, "seq": seq}
                view = memoryview(json.dumps(stored, sort_keys=True).encode() + b"\n")
                while view:
                    view = view[os.write(fd, view) :]
                os.fsync(fd)
                if created:
                    os.fsync(dir_fd)  # make the new directory entry durable
                return stored
            finally:
                os.close(fd)

    def _read_all_from_start(self, fd: int) -> bytes:
        os.lseek(fd, 0, os.SEEK_SET)
        return self._read_all(fd)

    def read_events(self, order_id):
        with self._order_dir(order_id) as dir_fd:
            try:
                fd = self._open_in(dir_fd, EVENTS_FILE, os.O_RDONLY)
            except FileNotFoundError:
                return []
            try:
                fcntl.flock(fd, fcntl.LOCK_SH)  # never observe a half-finished repair/append
                return self._complete_events(self._read_all(fd))[0]
            finally:
                os.close(fd)

    def reconcile(self, order_id):
        """Append the one event a crash between commit and append left missing (research R4).

        Runs under the (re-entrant) order lock. If order.json's version is ahead of the last
        complete event's version, appends one event rebuilt from ``last_commit`` with
        ``recovered=True``; otherwise appends nothing. ``at`` is the record's ``updated_at``
        when present, else the injected clock (a datetime, formatted as ISO 8601). A missing
        ``last_commit`` (or ``approval`` on a dispatched event) is ``MISSING_FIELD``.
        """
        with self.lock(order_id):
            order = self.read_order(order_id)
            events = self.read_events(order_id)
            if events and events[-1]["version"] >= order["version"]:
                return
            last = order.get("last_commit")
            if not isinstance(last, dict):
                raise _missing("last_commit")
            at = order.get("updated_at") or self._clock().isoformat()
            event = {
                "type": last["type"],
                "actor": last["actor"],
                "reason": last["reason"],
                "from_status": last["from_status"],
                "to_status": last["to_status"],
                "version": order["version"],
                "recovered": True,
                "at": at,
            }
            if last["type"] == "dispatched":
                approval = order.get("approval")
                if not isinstance(approval, dict):
                    raise _missing("approval")
                event["request_hash"] = approval["request_hash"]
                event["approval_source"] = approval["source"]
            self.append_event(order_id, event)
