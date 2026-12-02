"""Reach into a test store's SQLite file the way an outsider with file access could.

Used to tamper with a sealed request, plant events, drop a trigger, and try ``REPLACE``, so the
tests can show what the store's own constraints stop and what only a hash check catches
(SC-003, SC-004, SC-007). Never used by product code.
"""

import json
import sqlite3
from contextlib import contextmanager


def db_path(store_root):
    return str(store_root / "factory.db")


@contextmanager
def raw(store_root):
    """A raw autocommit connection to the store file, closed on exit."""
    conn = sqlite3.connect(db_path(store_root), isolation_level=None)
    try:
        yield conn
    finally:
        conn.close()


def drop_trigger(conn, name):
    """Drop a trigger; returns its SQL so a test can put it back."""
    (sql,) = conn.execute("SELECT sql FROM sqlite_master WHERE type='trigger' AND name=?", (name,)).fetchone()
    conn.execute(f"DROP TRIGGER {name}")
    return sql


def edit_sealed_request(store_root, order_id, change):
    """Rewrite a sealed request body with ``change(dict) -> dict``, then restore the trigger."""
    with raw(store_root) as conn:
        sql = drop_trigger(conn, "requests_sealed_no_update")
        (body,) = conn.execute("SELECT body FROM requests WHERE order_id=?", (order_id,)).fetchone()
        conn.execute(
            "UPDATE requests SET body=? WHERE order_id=?", (json.dumps(change(json.loads(body))), order_id)
        )
        conn.execute(sql)


def set_request_body(store_root, order_id, body):
    """Replace a sealed request's body with arbitrary text (tamper, non-object, NaN)."""
    with raw(store_root) as conn:
        sql = drop_trigger(conn, "requests_sealed_no_update")
        conn.execute("UPDATE requests SET body=? WHERE order_id=?", (body, order_id))
        conn.execute(sql)


def plant_event(store_root, order_id, **fields):
    """Insert an event row as an outsider would, at the next ``seq``."""
    event = {
        "version": 1,
        "type": "dispatched",
        "actor": "operator",
        "reason": None,
        "from_status": "sealed",
        "to_status": "launching",
        "at": "2026-01-01T12:00:00+00:00",
        "request_hash": None,
        "approval_source": None,
        **fields,
    }
    with raw(store_root) as conn:
        (seq,) = conn.execute(
            "SELECT COALESCE(MAX(seq), 0) + 1 FROM events WHERE order_id=?", (order_id,)
        ).fetchone()
        conn.execute(
            "INSERT INTO events (order_id, seq, version, type, actor, reason, from_status,"
            " to_status, at, request_hash, approval_source) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (order_id, seq, event["version"], event["type"], event["actor"], event["reason"],
             event["from_status"], event["to_status"], event["at"], event["request_hash"],
             event["approval_source"]),
        )


def delete_approval(store_root, order_id):
    with raw(store_root) as conn:
        sql = drop_trigger(conn, "approvals_no_delete")
        conn.execute("DELETE FROM approvals WHERE order_id=?", (order_id,))
        conn.execute(sql)


def set_approval_hash(store_root, order_id, request_hash):
    with raw(store_root) as conn:
        sql = drop_trigger(conn, "approvals_no_update")
        conn.execute("UPDATE approvals SET request_hash=? WHERE order_id=?", (request_hash, order_id))
        conn.execute(sql)


def try_replace(conn, table, **values):
    """``INSERT OR REPLACE`` into ``table``; the store's own triggers must refuse it."""
    columns = ", ".join(values)
    marks = ", ".join("?" for _ in values)
    conn.execute(f"INSERT OR REPLACE INTO {table} ({columns}) VALUES ({marks})", tuple(values.values()))


TABLES = ("orders", "requests", "approvals", "attempts", "responses", "events")


def snapshot(store_root):
    """Every row of every table, as {table: rows}; {} before the store exists (SC-004 compares these)."""
    if not (store_root / "factory.db").exists():
        return {}
    with raw(store_root) as conn:
        return {t: conn.execute(f"SELECT * FROM {t} ORDER BY 1, 2").fetchall() for t in TABLES}


def order_rows(store_root, order_id):
    """The order's own rows across the tables, for a before/after equality check."""
    with raw(store_root) as conn:
        return {
            t: conn.execute(f"SELECT * FROM {t} WHERE order_id=? ORDER BY 1, 2", (order_id,)).fetchall()
            for t in TABLES
            if t != "requests"
        }


def request_body(store_root, order_id):
    """The stored request text (what request.json held), or None."""
    with raw(store_root) as conn:
        row = conn.execute("SELECT body FROM requests WHERE order_id=?", (order_id,)).fetchone()
    return None if row is None else row[0]


def database_text(store_root):
    """Every stored value joined into one string, to prove a piece of text was never stored."""
    with raw(store_root) as conn:
        return "".join(
            "".join(str(v) for row in conn.execute(f"SELECT * FROM {t}") for v in row) for t in TABLES
        )
