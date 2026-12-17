"""The journey harness: one store, one fake runner log, and the helpers a journey test needs.

Names and behaviour follow specs/003-order-workflow-integration/contracts/harness-api.md. Used only
by tests; nothing here is reachable from a model session.
"""

import itertools
import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

from software_factory.core import OrderCore
from software_factory.errors import FactoryError
from tests.fakes.runner import FakeRunner

_FIXED_START = datetime(2026, 1, 1, 12, 0, 0, tzinfo=UTC)


def _fixed_clock():
    return _FIXED_START


def _strings(value):
    """Every string inside a decoded JSON value, keys included."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for key, item in value.items():
            yield str(key)
            yield from _strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from _strings(item)


class Journey:
    def __init__(self, tmp_path, *, real=False, runner_options=None):
        tmp_path = Path(tmp_path)
        self.root = tmp_path / "store"
        log_dir = tmp_path / "runner"  # a sibling of the store directory, never inside it (FR-006)
        log_dir.mkdir(parents=True, exist_ok=True)
        self.log = log_dir / "runner.jsonl"
        self.log.touch()  # an empty log, so a journey that never calls the runner audits clean (FR-007)
        self._real = real
        self._runner = FakeRunner(self.log)
        for name, argument in (runner_options or {}).items():
            method = getattr(self._runner, name)
            method() if argument is None else method(argument)
        self._id_counter = itertools.count(1)  # held here so ids keep counting across reopens
        self._core = None

    def core(self, clock=None):
        """Close the previous core's store and open a fresh OrderCore on ``self.root``."""
        if self._core is not None:
            self._core._store.close()
        kwargs = {}
        if not self._real:  # real=True passes no clock and no ids (FR-011)
            kwargs = {"clock": clock if clock is not None else _fixed_clock, "ids": self._next_id}
        self._core = OrderCore(self.root, {"stub": self._runner}, **kwargs)
        return self._core

    def _next_id(self):
        return f"{next(self._id_counter):016x}"

    def _current(self):
        return self._core if self._core is not None else self.core()

    def seal(self, order_fields):
        core = self._current()
        order_id = core.create_order("operator", order_fields)
        return order_id, core.seal_order("operator", order_id)

    def dispatch(self, order_id, request_hash):
        try:
            return self._current().dispatch("operator", order_id, {"request_hash": request_hash, "source": "operator_signal"})
        except FactoryError as refusal:
            return refusal

    def events_total(self):
        return self._current()._store._conn().execute("SELECT COUNT(*) FROM events").fetchone()[0]

    def launches(self, order_id):
        assert self.log.exists(), f"FR-007: the runner log {self.log} is missing; a missing log is never zero launches"
        return self._runner.launch_count(order_id)

    def close(self):
        if self._core is not None:
            self._core._store.close()
            self._core = None

    def store_connection(self):
        return self._current()._store._conn()

    def assert_no_marker(self, marker):
        """FR-012: the marker is in no events column (extra included) and not in the raw database text."""
        db = self.root / "factory.db"
        conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
        try:
            cursor = conn.execute("SELECT * FROM events")
            columns = [d[0] for d in cursor.description]
            for row in cursor.fetchall():
                for column, value in zip(columns, row, strict=True):
                    texts = [str(value)]
                    if column == "extra" and isinstance(value, str):
                        try:
                            texts += list(_strings(json.loads(value)))
                        except ValueError:
                            pass
                    assert not any(marker in t for t in texts), (
                        f"FR-012: marker found in events.{column} of {row[columns.index('order_id')]}"
                    )
        finally:
            conn.close()
        needle = marker.encode("utf-8")
        for name in ("factory.db", "factory.db-wal"):
            path = self.root / name
            if path.exists():
                assert needle not in path.read_bytes(), f"FR-012: marker found in the raw database text ({name})"
