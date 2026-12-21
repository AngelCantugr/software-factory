"""Fake runner with a durable JSONL call log (research R6).

Every call is appended to the log as one JSON line and fsynced before the call does anything else,
so counts survive a crashed child process and a fresh instance on the same log sees them.
"""

import json
import os
import threading

from software_factory.runner import Saved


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
        self._observation_returns: dict = {}
        self._observation_errors: dict[str, Exception] = {}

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

    def poll(self, order_id, handle):
        return self._observe(order_id, "poll")

    def cancel(self, order_id, handle):
        return self._observe(order_id, "cancel")

    def collect(self, order_id, handle, launch_description):
        return self._observe(order_id, "collect")

    def release(self, order_id, handle, launch_description):
        return self._observe(order_id, "release")

    def save_transcripts(self, order_id, handle, launch_description):
        try:
            saved = self._observe(order_id, "save_transcripts")
        except Exception:
            # A scripted save failure fires once, so a later save (or another order's) succeeds.
            self._observation_errors.pop("save_transcripts", None)
            raise
        return Saved((), ("TRANSCRIPT_ABSENT",)) if saved is None else saved

    def launch_count(self, order_id) -> int:
        return self._count(order_id, "launch")

    def lookup_count(self, order_id) -> int:
        return self._count(order_id, "lookup")

    def poll_count(self, order_id) -> int:
        return self._count(order_id, "poll")

    def cancel_count(self, order_id) -> int:
        return self._count(order_id, "cancel")

    def collect_count(self, order_id) -> int:
        return self._count(order_id, "collect")

    def release_count(self, order_id) -> int:
        return self._count(order_id, "release")

    def save_transcripts_count(self, order_id) -> int:
        return self._count(order_id, "save_transcripts")

    def raise_on_launch(self, exc) -> None:
        self._raise_on_launch = exc

    def launch_returns(self, handle) -> None:
        self._launch_handle = handle

    def lookup_returns(self, handle) -> None:
        self._lookup_handle = handle

    def raise_on_lookup(self, exc) -> None:
        self._raise_on_lookup = exc

    def poll_returns(self, value) -> None:
        self._observation_returns["poll"] = value

    def cancel_returns(self, value) -> None:
        self._observation_returns["cancel"] = value

    def collect_returns(self, value) -> None:
        self._observation_returns["collect"] = value

    def release_returns(self, value) -> None:
        self._observation_returns["release"] = value

    def save_transcripts_returns(self, value) -> None:
        self._observation_returns["save_transcripts"] = value

    def raise_on_save_transcripts(self, exc) -> None:
        """Script one failure: the next save_transcripts call raises it, then it clears."""
        self._observation_errors["save_transcripts"] = exc

    def raise_on_poll(self, exc) -> None:
        self._observation_errors["poll"] = exc

    def raise_on_cancel(self, exc) -> None:
        self._observation_errors["cancel"] = exc

    def raise_on_collect(self, exc) -> None:
        self._observation_errors["collect"] = exc

    def raise_on_release(self, exc) -> None:
        self._observation_errors["release"] = exc

    def block_launch(self) -> None:
        self._gate = threading.Event()

    def open_launch_gate(self) -> None:
        if self._gate is not None:
            self._gate.set()

    def exit_after_launch(self, code) -> None:
        self._exit_code = code

    def _observe(self, order_id, method):
        """Log the call, then raise or return what was scripted (None when nothing was)."""
        self._record(order_id, method)
        if method in self._observation_errors:
            raise self._observation_errors[method]
        return self._observation_returns.get(method)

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
