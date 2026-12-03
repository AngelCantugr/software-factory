"""SCAFFOLD ONLY (T001 RED round): stubs so tests/unit/test_journey_harness.py collects and runs.

No behaviour lives here; the GREEN tasks replace every body.
"""


class _Store:
    def close(self):
        return None

    def _conn(self):
        return object()


class _Core:
    def __init__(self):
        self._store = _Store()

    def get_order(self, actor, order_id):
        return {"status": None}

    def get_events(self, actor, order_id):
        return []


class Journey:
    def __init__(self, tmp_path, *, real=False, runner_options=None):
        self.root = tmp_path / "store"
        self.log = self.root / "runner.jsonl"

    def core(self, clock=None):
        return _Core()

    def seal(self, order_fields):
        return "", ""

    def dispatch(self, order_id, request_hash):
        return None

    def events_total(self):
        return 0

    def launches(self, order_id):
        return 0

    def close(self):
        return None

    def store_connection(self):
        return None

    def assert_no_marker(self, marker):
        return None
