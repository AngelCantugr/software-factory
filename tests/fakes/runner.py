"""Fake runner with a durable JSONL call log (research R6).

Every call is appended to the log as one JSON line and fsynced before the call does anything else,
so counts survive a crashed child process and a fresh instance on the same log sees them.
"""

import json
import os
import threading


class FakeRunner:
    def __init__(self, log_path) -> None:
        self.log_path = log_path
        self._raise_on_launch: Exception | None = None
        self._gate: threading.Event | None = None
        self._exit_code: int | None = None
        self._lookup_handle = None
        self._raise_on_lookup: Exception | None = None
        self._launch_handle = None
        self.hook = None

    def launch(self, order_id, launch_description):
        self._record(order_id, "launch")
        if self.hook is not None:
            self.hook()
        if self._exit_code is not None:
            os._exit(self._exit_code)
        if self._raise_on_launch is not None:
            raise self._raise_on_launch
        if self._gate is not None:
            self._gate.wait()
        if self._launch_handle is not None:
            return self._launch_handle
        return {"order_id": order_id}

    def lookup(self, order_id):
        self._record(order_id, "lookup")
        if self._raise_on_lookup is not None:
            raise self._raise_on_lookup
        return self._lookup_handle

    def launch_count(self, order_id) -> int:
        return self._count(order_id, "launch")

    def lookup_count(self, order_id) -> int:
        return self._count(order_id, "lookup")

    def raise_on_launch(self, exc) -> None:
        self._raise_on_launch = exc

    def launch_returns(self, handle) -> None:
        self._launch_handle = handle

    def lookup_returns(self, handle) -> None:
        self._lookup_handle = handle

    def raise_on_lookup(self, exc) -> None:
        self._raise_on_lookup = exc

    def block_launch(self) -> None:
        self._gate = threading.Event()

    def release(self) -> None:
        if self._gate is not None:
            self._gate.set()

    def exit_after_launch(self, code) -> None:
        self._exit_code = code

    def _record(self, order_id, method) -> None:
        line = json.dumps({"order_id": order_id, "method": method}) + "\n"
        with open(self.log_path, "a", encoding="utf-8") as log:
            log.write(line)
            log.flush()
            os.fsync(log.fileno())

    def _count(self, order_id, method) -> int:
        try:
            with open(self.log_path, encoding="utf-8") as log:
                records = [json.loads(line) for line in log if line.strip()]
        except FileNotFoundError:
            return 0
        return sum(1 for r in records if r["order_id"] == order_id and r["method"] == method)
