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
from datetime import datetime, timezone
from contextlib import contextmanager

from software_factory.errors import FactoryError, ReasonCode

_ID_RE = re.compile(r"ord_[0-9a-f]{16}")
_DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
ORDER_FILE = "order.json"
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

    def create_order(self, record):
        data = json.dumps(record, sort_keys=True).encode()
        for _ in range(_MAX_CREATE_ATTEMPTS):
            order_id = f"ord_{self._ids()}"
            self._check_id(order_id)
            tmp_name = f".tmp-{secrets.token_hex(8)}"
            os.mkdir(tmp_name, 0o700, dir_fd=self._root_fd)
            try:
                tmp_fd = os.open(tmp_name, _DIR_FLAGS, dir_fd=self._root_fd)
                try:
                    os.fchmod(tmp_fd, 0o700)
                    self._write_new_file(tmp_fd, ORDER_FILE, data)
                    os.fsync(tmp_fd)
                finally:
                    os.close(tmp_fd)
                # Claim the final name exclusively (mkdir fails if anything exists there), then
                # rename over the empty placeholder: never merges into an existing order.
                try:
                    os.mkdir(order_id, 0o700, dir_fd=self._root_fd)
                except FileExistsError:
                    self._remove_tmp(tmp_name)
                    continue
                try:
                    os.rename(
                        tmp_name, order_id, src_dir_fd=self._root_fd, dst_dir_fd=self._root_fd
                    )
                except BaseException:
                    os.rmdir(order_id, dir_fd=self._root_fd)
                    raise
                os.fsync(self._root_fd)
                return order_id
            except BaseException:
                self._remove_tmp(tmp_name)
                raise
        raise FactoryError(ReasonCode.UNSAFE_STORE_PATH)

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

    def commit(self, order_id, record, last_commit):
        """Atomically replace order.json with version+1 and ``last_commit`` in one replace."""
        with self.lock(order_id), self._order_dir(order_id) as dir_fd:
            try:
                fd = self._open_in(dir_fd, ORDER_FILE, os.O_RDONLY)
            except FileNotFoundError as exc:
                raise _not_found() from exc
            with os.fdopen(fd, "rb") as fh:
                stored = json.loads(fh.read())
            written = {**record, "version": stored["version"] + 1, "last_commit": last_commit}
            data = json.dumps(written, sort_keys=True).encode()
            tmp_name = f".tmp-{secrets.token_hex(8)}"
            try:
                self._write_new_file(dir_fd, tmp_name, data)
                os.replace(tmp_name, ORDER_FILE, src_dir_fd=dir_fd, dst_dir_fd=dir_fd)
            except BaseException:
                try:
                    os.unlink(tmp_name, dir_fd=dir_fd)
                except OSError:
                    pass
                raise
            os.fsync(dir_fd)
            return written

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

    def append_event(self, order_id, event):
        with self.lock(order_id), self._order_dir(order_id) as dir_fd:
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
