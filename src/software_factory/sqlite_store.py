"""The SQLite order store: one ``factory.db`` per store root (specs/002-factory-database).

Opening checks the path and the file header before it connects (research R3), every write is one
``BEGIN IMMEDIATE`` transaction that is durable when it returns (FR-002), and the rules the core
used to check (one approval, one attempt, an append-only history, a sealed request) are
constraints and triggers of the schema, so they hold even if a core check is skipped (FR-004 to
FR-006).
"""

import errno
import json
import math
import os
import re
import sqlite3
import stat
import struct
import sys
import threading
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from urllib.parse import quote

from software_factory.errors import FactoryError, IdCollision, ReasonCode, StoreConflict
from software_factory.lifecycle import TRANSITIONS
from software_factory.safe_paths import open_root

DB_NAME = "factory.db"
SIDE_FILES = ("-journal", "-wal", "-shm")
APPLICATION_ID = 0x53464F52  # "SFOR": marks the file as the factory's store
SCHEMA_VERSION = 4
MIN_SQLITE = (3, 38, 0)
DEFAULT_WAIT_SECONDS = 5

_ID_RE = re.compile(r"ord_[0-9a-f]{16}")
_MAGIC = b"SQLite format 3\x00"
_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
_STATES = ", ".join(f"'{state}'" for state in TRANSITIONS)
_ID_GLOB = "ord_" + "[0-9a-f]" * 16
# The closed sets of verification results (specs/006-verification-results/data-model.md).
_VERDICTS = "'delivered', 'partial'"
# Each older version's kinds are frozen apart from the live set, so widening it cannot change that
# version's statements.
_CHECK_KINDS_V2 = "'branch', 'commits', 'verify', 'task', 'report', 'pr'"
_CHECK_KINDS_V3 = f"{_CHECK_KINDS_V2}, 'settings'"
_CHECK_KINDS = f"{_CHECK_KINDS_V3}, 'scope'"
_CHECK_OUTCOMES = "'pass', 'fail', 'skipped', 'not_evaluated'"
_UNMET_OUTCOMES = "'fail', 'not_evaluated'"
# The request hash of the row joined as ``r``; NULL, never an error, for a body that is no object.
_SEALED_HASH = (
    "CASE WHEN json_valid(r.body) AND json_type(r.body) = 'object'"
    " THEN json_extract(r.body, '$.request_hash') END"
)

# Tokens a trigger or an insert guard puts in its error message, mapped to the reason codes.
_TOKENS = {
    "STORE_IMMUTABLE": ReasonCode.STORE_IMMUTABLE,
    "ALREADY_DISPATCHED": ReasonCode.ALREADY_DISPATCHED,
}


def _abort(token: str) -> str:
    return f"SELECT RAISE(ABORT, '{token}');"


def _v1_statements() -> list[str]:
    """The statements that create schema version 1's tables, indexes and triggers."""
    immutable = _abort("STORE_IMMUTABLE")
    not_draft = "(SELECT status FROM orders WHERE order_id = {row}.order_id) != 'draft'"
    statements = [
        f"""CREATE TABLE orders (
            order_id TEXT PRIMARY KEY CHECK (order_id GLOB '{_ID_GLOB}'),
            repo TEXT,
            status TEXT NOT NULL CHECK (status IN ({_STATES})),
            version INTEGER NOT NULL CHECK (version >= 1),
            created_at TEXT NOT NULL,
            created_ts INTEGER NOT NULL,
            updated_at TEXT NOT NULL,
            draft TEXT,
            reason TEXT
        )""",
        """CREATE TABLE requests (
            order_id TEXT PRIMARY KEY REFERENCES orders (order_id),
            body TEXT NOT NULL
        )""",
        """CREATE TABLE approvals (
            order_id TEXT PRIMARY KEY REFERENCES orders (order_id),
            source TEXT NOT NULL,
            request_hash TEXT NOT NULL,
            at TEXT NOT NULL
        )""",
        """CREATE TABLE attempts (
            order_id TEXT PRIMARY KEY REFERENCES orders (order_id),
            consumed_at TEXT NOT NULL,
            marker TEXT
        )""",
        """CREATE TABLE responses (
            order_id TEXT PRIMARY KEY REFERENCES orders (order_id),
            handle,
            launched_at TEXT NOT NULL
        )""",
        """CREATE TABLE events (
            order_id TEXT NOT NULL REFERENCES orders (order_id),
            seq INTEGER NOT NULL,
            version INTEGER NOT NULL,
            type TEXT NOT NULL,
            actor TEXT NOT NULL,
            reason TEXT,
            from_status TEXT,
            to_status TEXT,
            at TEXT NOT NULL,
            request_hash TEXT,
            approval_source TEXT,
            extra TEXT,
            PRIMARY KEY (order_id, seq)
        )""",
        "CREATE INDEX orders_repo_status ON orders (repo, status)",
        "CREATE INDEX orders_created_ts ON orders (created_ts)",
        "CREATE INDEX events_type_order ON events (type, order_id)",
    ]
    triggers = [
        # Append-only history: no change to an event, and no REPLACE over one.
        ("events_no_update", "BEFORE UPDATE ON events", None, immutable),
        ("events_no_delete", "BEFORE DELETE ON events", None, immutable),
        (
            "events_no_replace",
            "BEFORE INSERT ON events",
            "EXISTS (SELECT 1 FROM events WHERE order_id = NEW.order_id AND seq = NEW.seq)",
            immutable,
        ),
        # A sealed request is write-once; a draft's may be overwritten.
        ("requests_no_delete", "BEFORE DELETE ON requests", None, immutable),
        (
            "requests_sealed_no_update",
            "BEFORE UPDATE ON requests",
            not_draft.format(row="OLD"),
            immutable,
        ),
        (
            "requests_sealed_no_insert",
            "BEFORE INSERT ON requests",
            not_draft.format(row="NEW"),
            immutable,
        ),
        # One approval and one attempt per order, and no REPLACE over either.
        ("approvals_no_update", "BEFORE UPDATE ON approvals", None, immutable),
        ("approvals_no_delete", "BEFORE DELETE ON approvals", None, immutable),
        (
            "approvals_one_per_order",
            "BEFORE INSERT ON approvals",
            "EXISTS (SELECT 1 FROM approvals WHERE order_id = NEW.order_id)",
            _abort("ALREADY_DISPATCHED"),
        ),
        ("attempts_no_delete", "BEFORE DELETE ON attempts", None, immutable),
        (
            "attempts_one_per_order",
            "BEFORE INSERT ON attempts",
            "EXISTS (SELECT 1 FROM attempts WHERE order_id = NEW.order_id)",
            _abort("ALREADY_DISPATCHED"),
        ),
        ("responses_no_delete", "BEFORE DELETE ON responses", None, immutable),
        (
            "responses_no_replace",
            "BEFORE INSERT ON responses",
            "EXISTS (SELECT 1 FROM responses WHERE order_id = NEW.order_id)",
            immutable,
        ),
        # Orders are never deleted, never replaced, and move one version at a time.
        ("orders_no_delete", "BEFORE DELETE ON orders", None, immutable),
        (
            "orders_no_replace",
            "BEFORE INSERT ON orders",
            "EXISTS (SELECT 1 FROM orders WHERE order_id = NEW.order_id)",
            immutable,
        ),
        (
            "orders_no_unseal",
            "BEFORE UPDATE ON orders",
            "NEW.status = 'draft' AND OLD.status != 'draft'",
            immutable,
        ),
        (
            "orders_version_steps",
            "BEFORE UPDATE ON orders",
            "NEW.version != OLD.version + 1 OR NEW.order_id != OLD.order_id",
            immutable,
        ),
    ]
    for name, event, when, body in triggers:
        clause = f"WHEN {when} " if when else ""
        statements.append(f"CREATE TRIGGER {name} {event} {clause}BEGIN {body} END")
    return statements


def _verification_checks_table(name: str, kinds: str) -> str:
    return f"""CREATE TABLE {name} (
            order_id TEXT NOT NULL REFERENCES verifications (order_id),
            seq INTEGER NOT NULL,
            kind TEXT NOT NULL CHECK (kind IN ({kinds})),
            ref TEXT,
            outcome TEXT NOT NULL CHECK (outcome IN ({_CHECK_OUTCOMES})),
            reason TEXT,
            exit_code INTEGER,
            duration_ms INTEGER,
            found INTEGER,
            needed INTEGER,
            PRIMARY KEY (order_id, seq),
            CHECK ((reason IS NULL) = (outcome = 'pass'))
        )"""


def _verification_checks_triggers() -> list[str]:
    """The index and the write-once and running-only triggers of ``verification_checks``."""
    immutable = _abort("STORE_IMMUTABLE")
    triggers = [
        ("verification_checks_no_update", "BEFORE UPDATE ON verification_checks", None),
        ("verification_checks_no_delete", "BEFORE DELETE ON verification_checks", None),
        (
            "verification_checks_no_replace",
            "BEFORE INSERT ON verification_checks",
            "EXISTS (SELECT 1 FROM verification_checks"
            " WHERE order_id = NEW.order_id AND seq = NEW.seq)",
        ),
        (
            "checks_only_while_running",
            "BEFORE INSERT ON verification_checks",
            "(SELECT status FROM orders WHERE order_id = NEW.order_id) IS NOT 'running'",
        ),
    ]
    statements = ["CREATE INDEX verification_checks_kind_reason ON verification_checks (kind, reason)"]
    for name, event, when in triggers:
        clause = f"WHEN {when} " if when else ""
        statements.append(f"CREATE TRIGGER {name} {event} {clause}BEGIN {immutable} END")
    return statements


def _verification_checks_rebuild(kinds: str) -> list[str]:
    """Admit a new set of kinds: SQLite cannot alter a CHECK, so the table is rebuilt.

    Rows are copied first, with no triggers to abort it, and the index and triggers are recreated
    last (007 research R8). Safe with foreign keys on because nothing references the table.
    """
    return [
        _verification_checks_table("verification_checks_new", kinds),
        "INSERT INTO verification_checks_new SELECT order_id, seq, kind, ref, outcome, reason,"
        " exit_code, duration_ms, found, needed FROM verification_checks",
        "DROP TABLE verification_checks",
        "ALTER TABLE verification_checks_new RENAME TO verification_checks",
        *_verification_checks_triggers(),
    ]


def _v2_statements() -> list[str]:
    """The statements schema version 2 adds: verification results and the verify claim."""
    immutable = _abort("STORE_IMMUTABLE")
    statements = [
        f"""CREATE TABLE verifications (
            order_id TEXT PRIMARY KEY REFERENCES orders (order_id),
            request_hash TEXT NOT NULL,
            head_sha TEXT,
            outcome TEXT NOT NULL CHECK (outcome IN ({_VERDICTS})),
            started_at TEXT NOT NULL,
            finished_at TEXT NOT NULL
        )""",
        _verification_checks_table("verification_checks", _CHECK_KINDS_V2),
        # The only mutable table. The start times are untyped: ticks or text, as the host gives.
        """CREATE TABLE verify_claims (
            order_id TEXT PRIMARY KEY REFERENCES orders (order_id),
            token TEXT NOT NULL,
            holder_pid INTEGER NOT NULL,
            holder_started_at,
            claimed_at TEXT NOT NULL,
            command_pgid INTEGER,
            command_started_at
        )""",
        "CREATE INDEX verifications_outcome ON verifications (outcome)",
    ]
    triggers = [
        # Results are write-once: no change, no removal, and no REPLACE over one.
        ("verifications_no_update", "BEFORE UPDATE ON verifications", None),
        ("verifications_no_delete", "BEFORE DELETE ON verifications", None),
        (
            "verifications_no_replace",
            "BEFORE INSERT ON verifications",
            "EXISTS (SELECT 1 FROM verifications WHERE order_id = NEW.order_id)",
        ),
        # An order reaches a verdict only on the strength of a stored verification that says so.
        (
            "orders_verdict_needs_verification",
            "BEFORE UPDATE ON orders",
            f"NEW.status IN ({_VERDICTS}) AND NOT EXISTS (SELECT 1 FROM verifications"
            " WHERE order_id = NEW.order_id AND outcome = NEW.status)",
        ),
    ]
    for name, event, when in triggers:
        clause = f"WHEN {when} " if when else ""
        statements.append(f"CREATE TRIGGER {name} {event} {clause}BEGIN {immutable} END")
    return [*statements, *_verification_checks_triggers()]


def _v3_statements() -> list[str]:
    """The statements schema version 3 adds: transcript artefacts and the ``settings`` check kind."""
    immutable = _abort("STORE_IMMUTABLE")
    statements = [
        *_verification_checks_rebuild(_CHECK_KINDS_V3),
        """CREATE TABLE artefacts (
            order_id TEXT NOT NULL REFERENCES orders (order_id),
            seq INTEGER NOT NULL,
            kind TEXT NOT NULL CHECK (kind IN ('transcript')),
            rel_path TEXT NOT NULL CHECK (
                rel_path NOT GLOB '/*'
                AND '/' || rel_path || '/' NOT LIKE '%/../%'
                AND length(CAST(rel_path AS BLOB)) <= 200
            ),
            sha256 TEXT NOT NULL CHECK (length(sha256) = 64 AND sha256 NOT GLOB '*[^0-9a-f]*'),
            bytes INTEGER NOT NULL CHECK (bytes >= 0),
            saved_at TEXT NOT NULL,
            PRIMARY KEY (order_id, seq),
            UNIQUE (order_id, kind, rel_path)
        )""",
        "CREATE INDEX artefacts_kind ON artefacts (kind)",
    ]
    triggers = [
        # Write-once: no change, no removal, and no REPLACE over a (order_id, seq). A repeat of the
        # same file (same kind and path, new seq) is ignored by the insert's own ON CONFLICT.
        ("artefacts_no_update", "BEFORE UPDATE ON artefacts", None),
        ("artefacts_no_delete", "BEFORE DELETE ON artefacts", None),
        (
            "artefacts_no_replace",
            "BEFORE INSERT ON artefacts",
            "EXISTS (SELECT 1 FROM artefacts WHERE order_id = NEW.order_id AND seq = NEW.seq)",
        ),
    ]
    for name, event, when in triggers:
        clause = f"WHEN {when} " if when else ""
        statements.append(f"CREATE TRIGGER {name} {event} {clause}BEGIN {immutable} END")
    return statements


def _v4_statements() -> list[str]:
    """The statements schema version 4 adds: the ``scope`` check kind."""
    return _verification_checks_rebuild(_CHECK_KINDS)


# Versions 1 to 3 are frozen: later schema changes go in a new list, never into these.
_SCHEMA_V1 = tuple(_v1_statements())
_SCHEMA_V2 = tuple(_v2_statements())
_SCHEMA_V3 = tuple(_v3_statements())
_SCHEMA_V4 = tuple(_v4_statements())
# What an in-place upgrade applies, keyed by the version the file is at.
_MIGRATIONS = {
    1: (*_SCHEMA_V2, *_SCHEMA_V3, *_SCHEMA_V4),
    2: (*_SCHEMA_V3, *_SCHEMA_V4),
    3: _SCHEMA_V4,
}


def _dumps_handle(handle):
    """A runner's handle is opaque (a string, or a mapping); keep it as JSON so it round-trips."""
    return json.dumps(handle, sort_keys=True)


def _loads(text):
    """Decode a stored JSON column; a body that is not JSON means the file was tampered with."""
    if text is None:
        return None
    try:
        return json.loads(text)
    except ValueError as exc:
        raise FactoryError(ReasonCode.STORE_CORRUPT) from exc


def _refused(code: ReasonCode, **kwargs) -> FactoryError:
    return FactoryError(code, **kwargs)


def _not_found() -> FactoryError:
    return FactoryError(ReasonCode.ORDER_NOT_FOUND)


def _unsafe() -> FactoryError:
    return FactoryError(ReasonCode.UNSAFE_STORE_PATH)


def _micros(moment: datetime) -> int:
    """Integer microseconds since the epoch, exact (no float)."""
    return (moment - _EPOCH) // timedelta(microseconds=1)


def _map_error(exc: sqlite3.Error) -> FactoryError:
    """Turn a SQLite error into a reason code; never carries SQLite's own text."""
    message = str(exc)
    if isinstance(exc, sqlite3.IntegrityError):
        for token, code in _TOKENS.items():
            if message.startswith(token):
                return FactoryError(code)
        return FactoryError(ReasonCode.STORE_WRITE_FAILED)
    lowered = message.lower()
    if isinstance(exc, sqlite3.OperationalError):
        if "locked" in lowered or "busy" in lowered:
            return FactoryError(ReasonCode.STORE_BUSY)
        return FactoryError(ReasonCode.STORE_WRITE_FAILED)
    if isinstance(exc, sqlite3.DatabaseError) and (
        "not a database" in lowered or "malformed" in lowered
    ):
        return FactoryError(ReasonCode.STORE_CORRUPT)
    return FactoryError(ReasonCode.STORE_WRITE_FAILED)


class SqliteStore:
    """Orders, requests, approvals, attempts, responses and events in one SQLite file."""

    def __init__(self, store_root, *, ids=None, clock=None, wait_seconds=DEFAULT_WAIT_SECONDS, fault=None):
        if (
            isinstance(wait_seconds, bool)
            or not isinstance(wait_seconds, int | float)
            or not math.isfinite(wait_seconds)
            or wait_seconds <= 0
        ):
            raise FactoryError(ReasonCode.INVALID_FIELD, field="wait_seconds")
        self._wait_seconds = wait_seconds
        self._fault = fault
        self._ids = ids  # accepted for symmetry with the file store; the core draws ids
        self._clock = clock
        self._local = threading.local()
        self._root_path = os.path.abspath(os.fspath(store_root))
        self._root_fd = open_root(os.fspath(store_root))
        self._db_path = os.path.join(self._root_path, DB_NAME)
        try:
            self._identity = self._prepare_file()
            self._ensure_ready()
        except BaseException:
            self._release()
            raise

    # -- opening ---------------------------------------------------------------------------

    def _release(self) -> None:
        conn = getattr(self._local, "conn", None)
        if conn is not None:
            try:
                conn.close()
            except sqlite3.Error:
                pass
            self._local.conn = None
        fd, self._root_fd = getattr(self, "_root_fd", None), None
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass

    def __del__(self):
        fd = getattr(self, "_root_fd", None)
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass

    def _vet_names(self) -> None:
        """Refuse a symlink or a broad mode on the store file or any side file (R3 step 2)."""
        for suffix in ("",) + SIDE_FILES:
            try:
                st = os.lstat(DB_NAME + suffix, dir_fd=self._root_fd)
            except FileNotFoundError:
                continue
            if not stat.S_ISREG(st.st_mode) or stat.S_IMODE(st.st_mode) & 0o077:
                raise _unsafe()

    def _prepare_file(self):
        """Vet the path and header without connecting; returns the file's (st_dev, st_ino)."""
        if sqlite3.sqlite_version_info < MIN_SQLITE:
            raise _refused(ReasonCode.STORE_SCHEMA_UNSUPPORTED)
        self._vet_names()
        try:
            fd = os.open(
                DB_NAME,
                os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC,
                0o600,
                dir_fd=self._root_fd,
            )
            os.fchmod(fd, 0o600)  # independent of umask
            os.fsync(self._root_fd)  # make the new directory entry durable
        except FileExistsError:
            fd = self._open_existing()
        except OSError as exc:
            if exc.errno == errno.ELOOP:
                raise _unsafe() from exc
            raise
        try:
            st = os.fstat(fd)
            # A non-empty journal may be hot: SQLite rolls it back on connect, and until then the
            # header can be unwritten. The decision is made after connecting (R3 step 4).
            if st.st_size > 0 and not self._journal_pending():
                self._check_header(os.pread(fd, 105, 0))
            return (st.st_dev, st.st_ino)
        finally:
            os.close(fd)

    def _journal_pending(self) -> bool:
        try:
            return os.lstat(DB_NAME + "-journal", dir_fd=self._root_fd).st_size > 0
        except FileNotFoundError:
            return False

    def _open_existing(self) -> int:
        try:
            return os.open(
                DB_NAME, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=self._root_fd
            )
        except OSError as exc:
            if exc.errno in (errno.ELOOP, errno.ENOENT):
                raise _unsafe() from exc
            raise

    @staticmethod
    def _check_header(header: bytes) -> None:
        if len(header) < 105 or header[:16] != _MAGIC:
            raise _refused(ReasonCode.STORE_CORRUPT)
        user_version = struct.unpack(">I", header[60:64])[0]
        application_id = struct.unpack(">I", header[68:72])[0]
        if application_id == 0 and user_version == 0:
            # Empty only if page 1 holds no schema (zero cells); any other file with no ids is
            # foreign and must be refused before SQLite touches it (SC-008).
            if struct.unpack(">H", header[103:105])[0] != 0:
                raise _refused(ReasonCode.STORE_CORRUPT)
            return
        if application_id != APPLICATION_ID:
            raise _refused(ReasonCode.STORE_CORRUPT)
        if user_version > SCHEMA_VERSION:
            raise _refused(ReasonCode.STORE_SCHEMA_UNSUPPORTED)

    # -- connections -----------------------------------------------------------------------

    def _connect(self) -> sqlite3.Connection:
        uri = f"file:{quote(self._db_path)}?mode=rw"
        try:
            conn = sqlite3.connect(
                uri,
                uri=True,
                isolation_level=None,
                timeout=self._wait_seconds,
                check_same_thread=True,
            )
        except sqlite3.Error as exc:
            raise _map_error(exc) from exc
        try:
            self._check_identity()
            for pragma in self._pragmas():
                conn.execute(pragma)
        except BaseException:
            conn.close()
            raise
        return conn

    def _pragmas(self) -> list[str]:
        pragmas = [
            f"PRAGMA busy_timeout = {int(self._wait_seconds * 1000)}",
            "PRAGMA synchronous = FULL",
            "PRAGMA foreign_keys = ON",
            "PRAGMA trusted_schema = OFF",
        ]
        if sys.platform == "darwin":
            pragmas += ["PRAGMA fullfsync = ON", "PRAGMA checkpoint_fullfsync = ON"]
        return pragmas

    def _check_identity(self) -> None:
        """The path must still name the file that was vetted (R3 step 4)."""
        try:
            st = os.lstat(DB_NAME, dir_fd=self._root_fd)
        except OSError as exc:
            raise _unsafe() from exc
        if stat.S_ISLNK(st.st_mode) or (st.st_dev, st.st_ino) != self._identity:
            raise _unsafe()
        # SQLite connects by path, so the path itself must still lead to the vetted file: a root
        # or ancestor renamed or swapped for a symlink leaves the directory fd pointing elsewhere.
        try:
            by_path = os.lstat(self._db_path)
        except OSError as exc:
            raise _unsafe() from exc
        if stat.S_ISLNK(by_path.st_mode) or (by_path.st_dev, by_path.st_ino) != self._identity:
            raise _unsafe()

    def _conn(self) -> sqlite3.Connection:
        """This thread's connection; one per thread, never inherited across fork."""
        held = getattr(self._local, "conn", None)
        if held is not None and self._local.pid == os.getpid():
            return held
        conn = self._connect()
        self._local.conn = conn
        self._local.pid = os.getpid()
        self._secure_side_files()
        return conn

    def _secure_side_files(self) -> None:
        """Make -wal and -shm owner-only whatever the umask was (fchmod fallback, spike T-perm).

        Never opens the files: closing any descriptor of a file drops the POSIX locks SQLite holds
        on it in this process, which corrupts a concurrent transaction. Path-based chmod only.
        """
        for suffix in ("-wal", "-shm"):
            try:
                st = os.lstat(DB_NAME + suffix, dir_fd=self._root_fd)
            except OSError:
                continue
            if stat.S_ISREG(st.st_mode) and stat.S_IMODE(st.st_mode) & 0o077:
                os.chmod(DB_NAME + suffix, 0o600, dir_fd=self._root_fd)

    def _point(self, name: str) -> None:
        if self._fault is not None:
            self._fault(name)

    def _ensure_ready(self) -> None:
        """Initialise an empty store, migrate an older one, or confirm a ready one (R4).

        One connection, no events.
        """
        held = getattr(self._local, "conn", None)
        if held is None:
            held = self._connect()
            self._local.conn = held
            self._local.pid = os.getpid()
        conn = held
        self._backup_before_upgrade(conn)
        try:
            conn.execute("BEGIN EXCLUSIVE")
        except sqlite3.Error as exc:
            raise _map_error(exc) from exc
        finished = False
        try:
            tables = conn.execute("SELECT count(*) FROM sqlite_master").fetchone()[0]
            application_id = conn.execute("PRAGMA application_id").fetchone()[0]
            user_version = conn.execute("PRAGMA user_version").fetchone()[0]
            if tables == 0 and application_id == 0 and user_version == 0:
                self._point("init:before")
                for statement in (*_SCHEMA_V1, *_SCHEMA_V2, *_SCHEMA_V3, *_SCHEMA_V4):
                    conn.execute(statement)
                conn.execute(f"PRAGMA application_id = {APPLICATION_ID}")
                conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
                conn.execute("COMMIT")
                finished = True
                conn.execute("PRAGMA journal_mode = WAL")
                self._point("init:after")
            else:
                if application_id == APPLICATION_ID and tables and user_version in _MIGRATIONS:
                    # Inside the exclusive transaction: all of the new version or none of it, and
                    # a concurrent opener waits, then finds it (006 research R1).
                    for statement in _MIGRATIONS[user_version]:
                        conn.execute(statement)
                    self._check_migrated(conn)
                    conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
                    self._point("migrate:before")
                    conn.execute("COMMIT")
                    finished = True
                    self._point("migrate:after")
                    user_version = SCHEMA_VERSION
                else:
                    conn.execute("ROLLBACK")
                    finished = True
                if application_id != APPLICATION_ID or tables == 0:
                    raise _refused(ReasonCode.STORE_CORRUPT)
                if user_version > SCHEMA_VERSION:
                    raise _refused(ReasonCode.STORE_SCHEMA_UNSUPPORTED)
                if user_version < SCHEMA_VERSION:
                    raise _refused(ReasonCode.STORE_CORRUPT)
                mode = conn.execute("PRAGMA journal_mode = WAL").fetchone()[0]
                if str(mode).lower() != "wal":
                    raise _refused(ReasonCode.STORE_CORRUPT)
        except sqlite3.Error as exc:
            raise _map_error(exc) from exc
        finally:
            if not finished:
                try:
                    conn.execute("ROLLBACK")
                except sqlite3.Error:
                    pass
        self._secure_side_files()

    def _backup_before_upgrade(self, conn) -> None:
        """Copy an old store to `factory.db.v<old>.bak` (0600) before it is migrated (007 research R8).

        Newer schemas are refused and nothing downgrades, so this copy is the only rollback. Runs
        in a read transaction ahead of the exclusive one: the backup API cannot copy a connection
        that holds a write lock. A fresh store and a current one have nothing to copy.
        """
        try:
            conn.execute("BEGIN")
            try:
                application_id = conn.execute("PRAGMA application_id").fetchone()[0]
                old_version = conn.execute("PRAGMA user_version").fetchone()[0]
                tables = conn.execute("SELECT count(*) FROM sqlite_master").fetchone()[0]
                if application_id != APPLICATION_ID or not tables or old_version not in _MIGRATIONS:
                    return
                self._write_backup(conn, f"{DB_NAME}.v{old_version}.bak")
            finally:
                conn.execute("ROLLBACK")
        except sqlite3.Error as exc:
            raise _map_error(exc) from exc

    def _write_backup(self, conn, name: str) -> None:
        """Back up to a private temporary file, then rename: a concurrent opener never sees half."""
        partial = f".{name}.{os.getpid()}.{threading.get_ident()}.tmp"
        fd = os.open(
            partial,
            os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC,
            0o600,
            dir_fd=self._root_fd,
        )
        try:
            try:
                os.fchmod(fd, 0o600)  # independent of umask
            finally:
                os.close(fd)
            target = sqlite3.connect(os.path.join(self._root_path, partial))
            try:
                conn.backup(target)
            finally:
                target.close()
            os.rename(partial, name, src_dir_fd=self._root_fd, dst_dir_fd=self._root_fd)
        except BaseException:
            try:
                os.unlink(partial, dir_fd=self._root_fd)
            except OSError:
                pass
            raise

    @staticmethod
    def _check_migrated(conn) -> None:
        """Refuse to commit a migration that left a dangling reference or a damaged file (R8)."""
        if conn.execute("PRAGMA foreign_key_check").fetchall():
            raise _refused(ReasonCode.STORE_CORRUPT)
        if conn.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise _refused(ReasonCode.STORE_CORRUPT)

    def close(self) -> None:
        """Checkpoint the WAL and close this thread's connection."""
        conn = getattr(self._local, "conn", None)
        if conn is not None:
            try:
                conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            except sqlite3.Error:
                pass
            conn.close()
            self._local.conn = None

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        self.close()
        return False

    # -- transactions ----------------------------------------------------------------------

    @contextmanager
    def _write(self, operation: str):
        """One ``BEGIN IMMEDIATE`` transaction; a refusal or crash leaves no row changed."""
        conn = self._conn()
        try:
            conn.execute("BEGIN IMMEDIATE")
        except sqlite3.Error as exc:
            raise _map_error(exc) from exc
        try:
            yield conn
            self._point(f"{operation}:before")
            conn.execute("COMMIT")
        except sqlite3.Error as exc:
            self._rollback(conn)
            raise _map_error(exc) from exc
        except BaseException:
            self._rollback(conn)
            raise
        self._point(f"{operation}:after")

    @staticmethod
    def _rollback(conn) -> None:
        try:
            conn.execute("ROLLBACK")
        except sqlite3.Error:
            pass

    @contextmanager
    def _read(self):
        """One deferred read transaction, so a multi-table read cannot tear."""
        conn = self._conn()
        try:
            conn.execute("BEGIN DEFERRED")
        except sqlite3.Error as exc:
            raise _map_error(exc) from exc
        try:
            yield conn
        except sqlite3.Error as exc:
            raise _map_error(exc) from exc
        finally:
            self._rollback(conn)

    # -- reads -----------------------------------------------------------------------------

    @staticmethod
    def _check_id(order_id) -> None:
        if not isinstance(order_id, str) or _ID_RE.fullmatch(order_id) is None:
            raise _not_found()

    @staticmethod
    def _load_order(conn, order_id: str) -> dict:
        row = conn.execute(
            "SELECT order_id, repo, status, version, created_at, updated_at, draft, reason"
            " FROM orders WHERE order_id = ?",
            (order_id,),
        ).fetchone()
        if row is None:
            raise _not_found()
        approval = conn.execute(
            "SELECT source, request_hash, at FROM approvals WHERE order_id = ?", (order_id,)
        ).fetchone()
        attempt = conn.execute(
            "SELECT marker FROM attempts WHERE order_id = ?", (order_id,)
        ).fetchone()
        response = conn.execute(
            "SELECT handle, launched_at FROM responses WHERE order_id = ?", (order_id,)
        ).fetchone()
        draft = _loads(row[6])
        repo = row[1]
        if repo is None and isinstance(draft, dict):
            repo = draft.get("repo")  # a draft whose repo is not a string (refused at seal)
        return {
            "order_id": row[0],
            "repo": repo,
            "status": row[2],
            "version": row[3],
            "created_at": row[4],
            "updated_at": row[5],
            "draft": draft,
            "approval": (
                {"source": approval[0], "request_hash": approval[1], "at": approval[2]}
                if approval
                else None
            ),
            "launch_attempt": _loads(attempt[0]) if attempt else None,
            "response": (
                {"handle": _loads(response[0]), "launched_at": response[1]} if response else None
            ),
            "reason": row[7],
        }

    def read_order(self, order_id):
        self._check_id(order_id)
        with self._read() as conn:
            return self._load_order(conn, order_id)

    def list_order_ids(self):
        with self._read() as conn:
            return [row[0] for row in conn.execute("SELECT order_id FROM orders ORDER BY order_id")]

    @staticmethod
    def _event_dict(row) -> dict:
        event = {
            "order_id": row[0],
            "seq": row[1],
            "version": row[2],
            "type": row[3],
            "actor": row[4],
            "reason": row[5],
            "from_status": row[6],
            "to_status": row[7],
            "at": row[8],
        }
        if row[9] is not None:
            event["request_hash"] = row[9]
        if row[10] is not None:
            event["approval_source"] = row[10]
        return event

    _EVENT_COLUMNS = (
        "order_id, seq, version, type, actor, reason, from_status, to_status, at,"
        " request_hash, approval_source"
    )

    def read_events(self, order_id):
        self._check_id(order_id)
        with self._read() as conn:
            self._load_version(conn, order_id)
            rows = conn.execute(
                f"SELECT {self._EVENT_COLUMNS} FROM events WHERE order_id = ? ORDER BY seq",
                (order_id,),
            ).fetchall()
        return [self._event_dict(row) for row in rows]

    def read_request(self, order_id):
        self._check_id(order_id)
        with self._read() as conn:
            self._load_version(conn, order_id)
            row = conn.execute(
                "SELECT body FROM requests WHERE order_id = ?", (order_id,)
            ).fetchone()
        if row is None:
            raise FactoryError(ReasonCode.HASH_MISMATCH)
        try:
            request = json.loads(row[0])
        except (TypeError, ValueError) as exc:
            raise FactoryError(ReasonCode.HASH_MISMATCH) from exc
        if not isinstance(request, dict):
            raise FactoryError(ReasonCode.HASH_MISMATCH)
        return request

    def read_artefacts(self, order_id):
        """The order's artefacts as (seq, kind, sha256, bytes, saved_at) tuples in seq order."""
        self._check_id(order_id)
        with self._read() as conn:
            self._load_version(conn, order_id)
            rows = conn.execute(
                "SELECT seq, kind, sha256, bytes, saved_at FROM artefacts"
                " WHERE order_id = ? ORDER BY seq",
                (order_id,),
            ).fetchall()
        return tuple(tuple(row) for row in rows)

    @staticmethod
    def _load_version(conn, order_id: str) -> int:
        row = conn.execute("SELECT version FROM orders WHERE order_id = ?", (order_id,)).fetchone()
        if row is None:
            raise _not_found()
        return row[0]

    # -- writes ----------------------------------------------------------------------------

    @staticmethod
    def _insert_event(conn, order_id: str, version: int, event: dict, extra=None) -> dict:
        seq = conn.execute(
            "SELECT COALESCE(MAX(seq), 0) + 1 FROM events WHERE order_id = ?", (order_id,)
        ).fetchone()[0]
        row = (
            order_id,
            seq,
            version,
            event["type"],
            event["actor"],
            event.get("reason"),
            event.get("from_status"),
            event.get("to_status"),
            event["at"],
            event.get("request_hash"),
            event.get("approval_source"),
            json.dumps(extra, sort_keys=True) if extra else None,
        )
        conn.execute(
            "INSERT INTO events (order_id, seq, version, type, actor, reason, from_status,"
            " to_status, at, request_hash, approval_source, extra)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            row,
        )
        return SqliteStore._event_dict(row)

    def create_order(self, record, event):
        order_id = record.get("order_id")
        self._check_id(order_id)
        created_at = record.get("created_at") or event["at"]
        try:
            created = datetime.fromisoformat(created_at)
        except (TypeError, ValueError) as exc:
            raise FactoryError(ReasonCode.INVALID_FIELD, field="created_at") from exc
        if created.tzinfo is None:
            raise FactoryError(ReasonCode.INVALID_FIELD, field="created_at")
        with self._write("create_order") as conn:
            if conn.execute("SELECT 1 FROM orders WHERE order_id = ?", (order_id,)).fetchone():
                raise IdCollision
            conn.execute(
                "INSERT INTO orders (order_id, repo, status, version, created_at, created_ts,"
                " updated_at, draft, reason) VALUES (?, ?, ?, 1, ?, ?, ?, ?, ?)",
                (
                    order_id,
                    self._repo_column(record),
                    record["status"],
                    created_at,
                    _micros(created),
                    record.get("updated_at") or created_at,
                    self._json_or_none(record.get("draft")),
                    record.get("reason"),
                ),
            )
            self._insert_event(conn, order_id, 1, event)
        return order_id

    @staticmethod
    def _repo_column(record):
        """A string repo is a column; a draft's non-string repo lives only in its draft JSON."""
        repo = record.get("repo")
        return repo if isinstance(repo, str) else None

    @staticmethod
    def _json_or_none(value):
        return None if value is None else json.dumps(value, sort_keys=True)

    def commit(self, order_id, record, event, expected_version, request=None, *, verification=None):
        """Write one new order version and its event in a single transaction.

        ``verification`` is the one way to a verdict: its rows are stored and the verify claim it
        names is removed in that same transaction.
        """
        self._check_id(order_id)
        with self._write("commit") as conn:
            stored = self._load_order(conn, order_id)
            if stored["version"] != expected_version:
                raise StoreConflict
            if verification is not None:
                # Ahead of the status update: the triggers want the results stored first, and
                # take check rows only while the order is still running.
                self._write_verification(conn, order_id, stored, record, event, verification)
            if request is not None:
                conn.execute(
                    "INSERT INTO requests (order_id, body) VALUES (?, ?)"
                    " ON CONFLICT (order_id) DO UPDATE SET body = excluded.body",
                    (order_id, json.dumps(request, sort_keys=True)),
                )
            version = expected_version + 1
            updated = conn.execute(
                "UPDATE orders SET repo = ?, status = ?, version = ?, updated_at = ?, draft = ?,"
                " reason = ? WHERE order_id = ? AND version = ?",
                (
                    self._repo_column(record),
                    record["status"],
                    version,
                    record.get("updated_at") or stored["updated_at"],
                    self._json_or_none(record.get("draft")),
                    record.get("reason"),
                    order_id,
                    expected_version,
                ),
            )
            if updated.rowcount != 1:
                raise StoreConflict
            self._write_side_tables(conn, order_id, stored, record, event)
            self._insert_event(
                conn, order_id, version, event, self._event_extra(stored, record, event)
            )
            written = self._load_order(conn, order_id)
        return written

    @staticmethod
    def _write_verification(conn, order_id, stored, record, event, verification) -> None:
        """Spend the claim on its results; refuses anything but a running order's verdict."""
        verdicts = ("delivered", "partial")
        if (
            event["type"] not in verdicts
            or stored["status"] != "running"
            or record["status"] not in verdicts
        ):
            raise FactoryError(ReasonCode.STORE_IMMUTABLE)
        # The token fences out a verify whose claim was taken over or released.
        released = conn.execute(
            "DELETE FROM verify_claims WHERE order_id = ? AND token = ?",
            (order_id, verification["token"]),
        )
        if released.rowcount != 1:
            raise StoreConflict
        if conn.execute("SELECT 1 FROM verifications WHERE order_id = ?", (order_id,)).fetchone():
            raise StoreConflict
        conn.execute(
            "INSERT INTO verifications"
            " (order_id, request_hash, head_sha, outcome, started_at, finished_at)"
            " VALUES (:order_id, :request_hash, :head_sha, :outcome, :started_at, :finished_at)",
            {**verification, "order_id": order_id},
        )
        conn.executemany(
            "INSERT INTO verification_checks (order_id, seq, kind, ref, outcome, reason,"
            " exit_code, duration_ms, found, needed)"
            " VALUES (:order_id, :seq, :kind, :ref, :outcome, :reason,"
            " :exit_code, :duration_ms, :found, :needed)",
            [{**check, "order_id": order_id} for check in verification["checks"]],
        )

    @staticmethod
    def _event_extra(stored, record, event):
        """A replaced handle is kept in its late_handle event's extra (R7)."""
        previous = stored.get("response")
        if event["type"] == "late_handle" and previous is not None:
            return {"earlier_handle": previous["handle"]}
        return None

    @staticmethod
    def _write_side_tables(conn, order_id, stored, record, event) -> None:
        has_attempt = conn.execute("SELECT 1 FROM attempts WHERE order_id = ?", (order_id,)).fetchone()
        if event["type"] == "dispatched":
            # A dispatch consumes the approval and the attempt in this very commit, once.
            if stored["approval"] is not None or has_attempt:
                raise FactoryError(ReasonCode.ALREADY_DISPATCHED)
            if record.get("approval") is None or record.get("launch_attempt") is None:
                raise FactoryError(ReasonCode.STORE_IMMUTABLE)
        approval = record.get("approval")
        if approval is not None:
            current = stored["approval"]
            if current is None:
                conn.execute(
                    "INSERT INTO approvals (order_id, source, request_hash, at) VALUES (?, ?, ?, ?)",
                    (order_id, approval["source"], approval["request_hash"], approval["at"]),
                )
            elif current != approval:
                raise FactoryError(ReasonCode.ALREADY_DISPATCHED)
        marker = record.get("launch_attempt")
        has_row = conn.execute(
            "SELECT 1 FROM attempts WHERE order_id = ?", (order_id,)
        ).fetchone()
        if marker is not None:
            if not has_row:
                if event["type"] != "dispatched":
                    raise FactoryError(ReasonCode.STORE_IMMUTABLE)
                conn.execute(
                    "INSERT INTO attempts (order_id, consumed_at, marker) VALUES (?, ?, ?)",
                    (order_id, event["at"], json.dumps(marker, sort_keys=True)),
                )
            elif stored["launch_attempt"] != marker:
                raise FactoryError(
                    ReasonCode.ALREADY_DISPATCHED
                    if event["type"] == "dispatched"
                    else ReasonCode.STORE_IMMUTABLE
                )
        elif has_row and stored["launch_attempt"] is not None:
            conn.execute("UPDATE attempts SET marker = NULL WHERE order_id = ?", (order_id,))
        response = record.get("response")
        if response is not None:
            current = stored["response"]
            if current is None:
                conn.execute(
                    "INSERT INTO responses (order_id, handle, launched_at) VALUES (?, ?, ?)",
                    (order_id, _dumps_handle(response["handle"]), response["launched_at"]),
                )
            elif current != response:
                if event["type"] != "late_handle":
                    raise FactoryError(ReasonCode.STORE_IMMUTABLE)
                conn.execute(
                    "UPDATE responses SET handle = ?, launched_at = ? WHERE order_id = ?",
                    (_dumps_handle(response["handle"]), response["launched_at"], order_id),
                )

    def append_event(self, order_id, event, expected_version=None):
        self._check_id(order_id)
        if event.get("type") == "dispatched":
            raise FactoryError(ReasonCode.STORE_IMMUTABLE)  # only a dispatch commit may log one
        with self._write("append_event") as conn:
            version = self._load_version(conn, order_id)
            if expected_version is not None and version != expected_version:
                raise StoreConflict
            stored = self._insert_event(conn, order_id, version, event)
        return stored

    def clear_marker(self, order_id, expected_version):
        self._check_id(order_id)
        with self._write("clear_marker") as conn:
            if self._load_version(conn, order_id) != expected_version:
                raise StoreConflict
            conn.execute("UPDATE attempts SET marker = NULL WHERE order_id = ?", (order_id,))

    def commit_artefacts(self, order_id, files, problems, version):
        """Record saved transcript files and unrecorded problems in one transaction.

        Each file gets one write-once artefact row (``seq`` allocated here) and a
        ``transcript_saved`` event; each problem not yet recorded for (order, reason, index) gets
        a ``usage_missing`` event whose ``extra.ref`` is ``path-<n>``, never a path. The order's
        status and version do not change. A file whose ``rel_path`` is already saved with another
        ``sha256`` refuses with ``TRANSCRIPT_NOT_SAVED`` and writes nothing.
        """
        self._check_id(order_id)
        with self._write("commit_artefacts") as conn:
            if self._load_version(conn, order_id) != version:
                raise StoreConflict
            status = self._load_order(conn, order_id)["status"]
            at = (self._clock() if self._clock is not None else datetime.now(UTC)).isoformat()
            for saved in files:
                self._save_artefact(conn, order_id, version, saved, at, status)
            self._record_problems(conn, order_id, version, problems, at, status)

    def _save_artefact(self, conn, order_id, version, saved, at, status) -> None:
        seq = conn.execute(
            "SELECT COALESCE(MAX(seq), 0) + 1 FROM artefacts WHERE order_id = ?", (order_id,)
        ).fetchone()[0]
        inserted = conn.execute(
            "INSERT INTO artefacts (order_id, seq, kind, rel_path, sha256, bytes, saved_at)"
            " VALUES (?, ?, 'transcript', ?, ?, ?, ?)"
            " ON CONFLICT (order_id, kind, rel_path) DO NOTHING",
            (order_id, seq, saved.rel_path, saved.sha256, saved.bytes, at),
        ).rowcount
        if not inserted:
            # The path is already saved: the same hash is a repeat, another hash is refused.
            (existing,) = conn.execute(
                "SELECT sha256 FROM artefacts WHERE order_id = ? AND kind = 'transcript'"
                " AND rel_path = ?",
                (order_id, saved.rel_path),
            ).fetchone()
            if existing != saved.sha256:
                raise FactoryError(ReasonCode.TRANSCRIPT_NOT_SAVED)
            return
        event = {
            "type": "transcript_saved",
            "actor": "core",
            "from_status": status,
            "to_status": status,
            "at": at,
        }
        extra = {"seq": seq, "sha256": saved.sha256, "bytes": saved.bytes}
        self._insert_event(conn, order_id, version, event, extra)

    def _record_problems(self, conn, order_id, version, problems, at, status) -> None:
        seen: dict[str, int] = {}
        for reason in problems:
            seen[reason] = index = seen.get(reason, 0) + 1
            ref = f"path-{index}"
            recorded = conn.execute(
                "SELECT 1 FROM events WHERE order_id = ? AND type = 'usage_missing'"
                " AND reason = ? AND COALESCE(json_extract(extra, '$.ref'), '') = ?",
                (order_id, reason, "" if reason == "TRANSCRIPT_ABSENT" else ref),
            ).fetchone()
            if recorded:
                continue
            event = {
                "type": "usage_missing",
                "actor": "core",
                "reason": reason,
                "from_status": status,
                "to_status": status,
                "at": at,
            }
            extra = None if reason == "TRANSCRIPT_ABSENT" else {"ref": ref}
            self._insert_event(conn, order_id, version, event, extra)

    # -- verify claim ----------------------------------------------------------------------

    _CLAIM_COLUMNS = (
        "order_id",
        "token",
        "holder_pid",
        "holder_started_at",
        "claimed_at",
        "command_pgid",
        "command_started_at",
    )

    def claim_verification(self, order_id, holder, now, dead, dead_token=None):
        """Give ``holder`` the order's verify claim, replacing only a claim it found dead.

        ``dead`` was decided before this transaction for the row whose token is ``dead_token``,
        so it counts only while that same row is still stored.
        """
        self._check_id(order_id)
        with self._write("claim_verification") as conn:
            status = self._load_order(conn, order_id)["status"]
            finished = conn.execute(
                "SELECT 1 FROM events WHERE type = 'run_finished' AND order_id = ?", (order_id,)
            ).fetchone()
            verified = conn.execute(
                "SELECT 1 FROM verifications WHERE order_id = ?", (order_id,)
            ).fetchone()
            if status != "running" or not finished or verified:
                raise _refused(ReasonCode.INVALID_TRANSITION)
            held = conn.execute(
                "SELECT token FROM verify_claims WHERE order_id = ?", (order_id,)
            ).fetchone()
            if held and not (dead and held[0] == dead_token):
                raise _refused(ReasonCode.VERIFY_IN_PROGRESS)
            # REPLACE rewrites the whole row, so a takeover starts with no command group.
            conn.execute(
                "INSERT OR REPLACE INTO verify_claims"
                " (order_id, token, holder_pid, holder_started_at, claimed_at)"
                " VALUES (?, ?, ?, ?, ?)",
                (order_id, holder["token"], holder["pid"], holder["started_at"], now.isoformat()),
            )

    def read_claim(self, order_id):
        """The order's claim row keyed by column name, or ``None``."""
        with self._read() as conn:
            row = conn.execute(
                f"SELECT {', '.join(self._CLAIM_COLUMNS)} FROM verify_claims WHERE order_id = ?",
                (order_id,),
            ).fetchone()
        return dict(zip(self._CLAIM_COLUMNS, row, strict=True)) if row else None

    def record_command_group(self, order_id, token, pgid, started_at):
        """Record the process group of the claim's command; no-op if ``token`` lost the claim."""
        with self._write("record_command_group") as conn:
            conn.execute(
                "UPDATE verify_claims SET command_pgid = ?, command_started_at = ?"
                " WHERE order_id = ? AND token = ?",
                (pgid, started_at, order_id, token),
            )

    def release_claim(self, order_id, token):
        """Drop the claim held by ``token``; no-op if it no longer holds it."""
        with self._write("release_claim") as conn:
            conn.execute(
                "DELETE FROM verify_claims WHERE order_id = ? AND token = ?", (order_id, token)
            )

    # -- verification results --------------------------------------------------------------

    _VERIFICATION_COLUMNS = ("request_hash", "head_sha", "outcome", "started_at", "finished_at")
    _CHECK_COLUMNS = (
        "seq",
        "kind",
        "ref",
        "outcome",
        "reason",
        "exit_code",
        "duration_ms",
        "found",
        "needed",
    )

    def read_verification(self, order_id):
        """The order's verification with its checks in ``seq`` order, or ``None``."""
        self._check_id(order_id)
        with self._read() as conn:
            self._load_version(conn, order_id)
            row = conn.execute(
                f"SELECT {', '.join(self._VERIFICATION_COLUMNS)} FROM verifications"
                " WHERE order_id = ?",
                (order_id,),
            ).fetchone()
            if row is None:
                return None
            checks = conn.execute(
                f"SELECT {', '.join(self._CHECK_COLUMNS)} FROM verification_checks"
                " WHERE order_id = ? ORDER BY seq",
                (order_id,),
            ).fetchall()
        return {
            **dict(zip(self._VERIFICATION_COLUMNS, row, strict=True)),
            "checks": [dict(zip(self._CHECK_COLUMNS, check, strict=True)) for check in checks],
        }

    # -- questions (FR-012) ----------------------------------------------------------------

    @staticmethod
    def _bound(value) -> int:
        """An ISO 8601 bound with an explicit UTC offset, as UTC microseconds."""
        if not isinstance(value, str):
            raise FactoryError(ReasonCode.INVALID_FILTER)
        try:
            moment = datetime.fromisoformat(value)
        except ValueError as exc:
            raise FactoryError(ReasonCode.INVALID_FILTER) from exc
        if moment.tzinfo is None or moment.utcoffset() is None:
            raise FactoryError(ReasonCode.INVALID_FILTER)
        return _micros(moment)

    def count_created(self, start, end, repo=None):
        """Orders created in the half-open UTC range ``[start, end)``, optionally for one repo."""
        low, high = self._bound(start), self._bound(end)
        if high < low or (repo is not None and (not isinstance(repo, str) or repo == "")):
            raise FactoryError(ReasonCode.INVALID_FILTER)
        sql = "SELECT count(*) FROM orders WHERE created_ts >= ? AND created_ts < ?"
        params = [low, high]
        if repo is not None:
            sql += " AND repo = ?"
            params.append(repo)
        with self._read() as conn:
            return conn.execute(sql, params).fetchone()[0]

    def count_by_status(self):
        """Orders per lifecycle state, every state listed."""
        counts = dict.fromkeys(TRANSITIONS, 0)
        with self._read() as conn:
            for status, total in conn.execute("SELECT status, count(*) FROM orders GROUP BY status"):
                counts[status] = total
        return counts

    def unapproved_dispatches(self):
        """Order ids with a ``dispatched`` event that lacks a matching approval.

        Matching means exactly one approval whose hash equals both the sealed request's hash and
        the event's hash. A request body that is not a JSON object matches nothing and never raises.
        """
        with self._read() as conn:
            rows = conn.execute(
                f"""
                SELECT DISTINCT e.order_id FROM events e
                WHERE e.type = 'dispatched' AND NOT (
                    (SELECT count(*) FROM approvals a WHERE a.order_id = e.order_id) = 1
                    AND EXISTS (
                        SELECT 1 FROM approvals a JOIN requests r ON r.order_id = a.order_id
                        WHERE a.order_id = e.order_id
                          AND a.request_hash = e.request_hash
                          AND a.request_hash = {_SEALED_HASH}
                    )
                )
                ORDER BY e.order_id
                """
            ).fetchall()
        return [row[0] for row in rows]

    def repeated_dispatches(self):
        """Order ids with more than one ``dispatched`` event."""
        with self._read() as conn:
            rows = conn.execute(
                "SELECT order_id FROM events WHERE type = 'dispatched'"
                " GROUP BY order_id HAVING count(*) > 1 ORDER BY order_id"
            ).fetchall()
        return [row[0] for row in rows]

    def count_by_verification_outcome(self):
        """Verified orders per outcome, both outcomes listed."""
        counts = {"delivered": 0, "partial": 0}
        with self._read() as conn:
            for outcome, total in conn.execute(
                "SELECT outcome, count(*) FROM verifications GROUP BY outcome"
            ):
                counts[outcome] = total
        return counts

    def failed_checks_by_kind_reason(self):
        """Counts of the ``fail`` and ``not_evaluated`` checks, sorted by kind then reason."""
        with self._read() as conn:
            rows = conn.execute(
                "SELECT kind, reason, count(*) FROM verification_checks"
                f" WHERE outcome IN ({_UNMET_OUTCOMES})"
                " GROUP BY kind, reason ORDER BY kind, reason"
            ).fetchall()
        return [{"kind": kind, "reason": reason, "count": count} for kind, reason, count in rows]

    def delivered_without_clean_verification(self):
        """``delivered`` order ids with no verification, or with an unmet check."""
        with self._read() as conn:
            rows = conn.execute(
                "SELECT order_id FROM orders o WHERE status = 'delivered' AND ("
                " NOT EXISTS (SELECT 1 FROM verifications v WHERE v.order_id = o.order_id)"
                " OR EXISTS (SELECT 1 FROM verification_checks c WHERE c.order_id = o.order_id"
                f" AND c.outcome IN ({_UNMET_OUTCOMES}))"
                ") ORDER BY order_id"
            ).fetchall()
        return [row[0] for row in rows]

    def verification_hash_mismatches(self):
        """Order ids whose verification carries a hash other than the sealed request's."""
        with self._read() as conn:
            rows = conn.execute(
                "SELECT v.order_id FROM verifications v"
                " LEFT JOIN requests r ON r.order_id = v.order_id"
                f" WHERE v.request_hash IS NOT {_SEALED_HASH}"
                " ORDER BY v.order_id"
            ).fetchall()
        return [row[0] for row in rows]

    def export_events(self, stream, order_id=None):
        """Write one order's events, or all orders', as JSON lines in (order id, seq) order."""
        with self._read() as conn:
            if order_id is not None:
                self._check_id(order_id)
                self._load_version(conn, order_id)
                where, params = " WHERE order_id = ?", (order_id,)
            else:
                where, params = "", ()
            rows = conn.execute(
                f"SELECT {self._EVENT_COLUMNS} FROM events{where} ORDER BY order_id, seq", params
            ).fetchall()
        for row in rows:
            stream.write(json.dumps(self._event_dict(row)) + "\n")
