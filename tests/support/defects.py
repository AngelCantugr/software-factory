"""Planted test-only defects (spec FR-010, research R3).

``apply_from_env`` reads ``SF_DEFECT``: unset means nothing is patched; a known letter applies that
defect once per process; an unknown letter raises, on every call. Each layer appends its own
``DEFECTS`` entries, one per line.
"""

import os
import threading
from typing import Callable, NamedTuple


class PlantedDefect(NamedTuple):
    letter: str
    patch: Callable[[], None]
    caught_by: str


DEFECTS: dict[str, PlantedDefect] = {}


def _plant_a() -> None:
    """SqliteStore.commit writes a cancel's order change but drops its event row."""
    from software_factory.sqlite_store import SqliteStore

    real_commit = SqliteStore.commit
    real_insert = SqliteStore._insert_event
    inside_commit = threading.local()

    def commit(self, order_id, record, event, expected_version, request=None):
        inside_commit.dropping = event["type"] == "cancelled"
        try:
            return real_commit(self, order_id, record, event, expected_version, request)
        finally:
            inside_commit.dropping = False

    def insert_event(conn, order_id, version, event, extra=None):
        if getattr(inside_commit, "dropping", False):
            return None  # commit ignores the returned row
        return real_insert(conn, order_id, version, event, extra)

    SqliteStore.commit = commit
    SqliteStore._insert_event = staticmethod(insert_event)


def _plant_b() -> None:
    """OrderCore._check_dispatchable no longer refuses a dispatch without a matching approval."""
    from software_factory.core import OrderCore
    from software_factory.errors import FactoryError, ReasonCode

    real = OrderCore._check_dispatchable

    def check_dispatchable(self, order_id, order, approval):
        try:
            return real(self, order_id, order, approval)
        except FactoryError as refusal:
            if refusal.code != ReasonCode.APPROVAL_REQUIRED:
                raise
            return self._store.read_request(order_id)

    OrderCore._check_dispatchable = check_dispatchable


def _plant_c() -> None:
    """OrderCore.dispatch calls runner.launch again on an ALREADY_DISPATCHED refusal."""
    from software_factory.core import OrderCore
    from software_factory.errors import FactoryError, ReasonCode

    real = OrderCore._begin_dispatch

    def begin_dispatch(self, actor, order_id, approval):
        try:
            return real(self, actor, order_id, approval)
        except FactoryError as refusal:
            if refusal.code == ReasonCode.ALREADY_DISPATCHED:
                request = self._store.read_request(order_id)
                self._runners[request["runner_id"]].launch(
                    order_id, request["launch_description"]
                )
            raise

    OrderCore._begin_dispatch = begin_dispatch


def _plant_d() -> None:
    """OrderCore.list_orders ignores its status filter."""
    from software_factory.core import OrderCore

    real = OrderCore.list_orders

    def list_orders(self, actor, repo=None, status=None):
        result = real(self, actor, repo=repo, status=status)
        if status is None:
            return result
        return real(self, actor, repo=repo)

    OrderCore.list_orders = list_orders


def _plant_e() -> None:
    """SqliteStore._event_extra drops the earlier handle from a late_handle event."""
    from software_factory.sqlite_store import SqliteStore

    SqliteStore._event_extra = staticmethod(lambda stored, record, event: None)


def _plant_f() -> None:
    """SqliteStore._ensure_ready appends an event to an existing order every time it opens."""
    from software_factory.sqlite_store import SqliteStore

    real = SqliteStore._ensure_ready

    def ensure_ready(self):
        real(self)
        for order_id in self.list_order_ids()[:1]:
            self.append_event(
                order_id,
                {
                    "type": "dispatch_refused",
                    "actor": "operator",
                    "at": "2000-01-01T00:00:00+00:00",
                },
            )

    SqliteStore._ensure_ready = ensure_ready


def _plant_g() -> None:
    """SqliteStore._connect leaves every connection with synchronous NORMAL instead of FULL."""
    from software_factory.sqlite_store import SqliteStore

    real = SqliteStore._connect

    def connect(self):
        conn = real(self)
        conn.execute("PRAGMA synchronous = NORMAL")
        return conn

    SqliteStore._connect = connect


DEFECTS["a"] = PlantedDefect(
    "a", _plant_a, "tests/journeys/test_book.py::test_six_order_book"
)
DEFECTS["b"] = PlantedDefect(
    "b", _plant_b, "tests/journeys/test_book.py::test_six_order_book"
)
DEFECTS["c"] = PlantedDefect(
    "c",
    _plant_c,
    "tests/journeys/test_swarm_dispatch.py::test_dispatch_swarm_one_launch_each",
)
DEFECTS["d"] = PlantedDefect(
    "d", _plant_d, "tests/journeys/test_book.py::test_six_order_book"
)
DEFECTS["e"] = PlantedDefect(
    "e",
    _plant_e,
    "tests/journeys/test_late_handle.py::test_late_handle_keeps_earlier_handle",
)
DEFECTS["f"] = PlantedDefect(
    "f", _plant_f, "tests/journeys/test_book.py::test_reopen_never_appends_an_event"
)
DEFECTS["g"] = PlantedDefect(
    "g",
    _plant_g,
    "tests/journeys/test_file_inspection.py::test_store_connection_settings",
)

_applied: set[str] = set()


def apply_from_env() -> None:
    letter = os.environ.get("SF_DEFECT")
    if not letter:
        return
    if letter not in DEFECTS:
        raise ValueError(f"unknown planted defect {letter!r}; known: {sorted(DEFECTS)}")
    if letter in _applied:
        return
    DEFECTS[letter].patch()
    _applied.add(letter)
