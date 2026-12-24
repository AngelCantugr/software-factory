"""Table-driven fake of the `Verifier` port with a durable JSONL call log.

Every call is appended to the log as one JSON line and fsynced before the call does anything else,
so counts survive a crashed child process and a fresh instance on the same log sees them. It runs
no git and starts or signals no process.
"""

import json
import os
import threading

from software_factory import confinement

_UNSCRIPTED = object()


class FakeVerifier:
    def __init__(self, log_path) -> None:
        self.log_path = log_path
        self._answers: dict[tuple, object] = {}
        self._holders: dict = {}
        self._gate: threading.Event | None = None

    def answer(self, method, key, value) -> None:
        """Script what `method` does for `key`: return `value`, or raise it if it is an exception.

        The key is the call's identifying arguments: `(order_id,)` for `run_commands` and `clean`,
        `(pgid,)` for `stop_group`, `(pid,)` for `holder_alive`, otherwise all the arguments.
        """
        self._answers[method, key] = value

    def uses_git_filter(self, repo, base):
        return self._call("uses_git_filter", (repo, base), default=False)

    def head(self, repo, branch):
        return self._call("head", (repo, branch))

    def is_ancestor(self, repo, base, head):
        return self._call("is_ancestor", (repo, base, head))

    def count_commits(self, repo, base, head):
        return self._call("count_commits", (repo, base, head))

    def changes(self, repo, base, head):
        return self._call("changes", (repo, base, head), default=[])

    def tree_paths(self, repo, rev):
        return self._call("tree_paths", (repo, rev), default=[])

    def file_kind(self, repo, head, path):
        return self._call("file_kind", (repo, head, path))

    def file_size(self, repo, head, path):
        return self._call("file_size", (repo, head, path))

    def read_file(self, repo, head, path):
        return self._call("read_file", (repo, head, path))

    def run_commands(
        self, repo, head, order_id, token, argvs, limits, seconds_left, on_group, toolchain_dirs=()
    ):
        return self._call("run_commands", (order_id,), gate=self._gate, order_id=order_id)

    def holder_alive(self, pid, started_at):
        # No start time, recorded by the caller or the holder, cannot prove the holder is gone.
        alive = pid in self._holders and (
            started_at is None or self._holders[pid] in (None, started_at)
        )
        return self._call("holder_alive", (pid,), default=alive, pid=pid)

    def stop_group(self, pgid, started_at):
        return self._call("stop_group", (pgid,), pgid=pgid)

    def clean(self, order_id):
        self._call("clean", (order_id,), default=None, order_id=order_id)

    def add_holder(self, pid, started_at) -> None:
        self._holders[pid] = started_at

    def end_holder(self, pid) -> None:
        self._holders.pop(pid, None)

    def block_run_commands(self) -> None:
        self._gate = threading.Event()

    def open_run_commands_gate(self) -> None:
        if self._gate is not None:
            self._gate.set()

    def run_commands_count(self, order_id) -> int:
        return self._count("run_commands", "order_id", order_id)

    def stop_group_count(self, pgid) -> int:
        return self._count("stop_group", "pgid", pgid)

    def _call(self, method, key, default=_UNSCRIPTED, gate=None, **logged):
        """Log the call, wait for the gate if there is one, then raise or return the answer."""
        self._record({"method": method, **logged})
        if gate is not None:
            gate.wait()
        value = self._answers.get((method, key), default)
        if value is _UNSCRIPTED:
            raise LookupError(f"FakeVerifier has no answer for {method}{key}")
        if isinstance(value, BaseException):
            raise value
        return value

    def _record(self, record) -> None:
        with open(self.log_path, "a", encoding="utf-8") as log:
            log.write(json.dumps(record) + "\n")
            log.flush()
            os.fsync(log.fileno())

    def _count(self, method, field, value) -> int:
        try:
            with open(self.log_path, encoding="utf-8") as log:
                records = [json.loads(line) for line in log if line.strip()]
        except FileNotFoundError:
            return 0
        return sum(1 for r in records if r["method"] == method and r[field] == value)


class PassthroughConfinement:
    """Test-only stand-in that confines nothing, for platforms without ``sandbox-exec``.

    It lives under ``tests`` so that ``cli._core`` cannot construct it.
    """

    environment = staticmethod(confinement.environment)

    def self_test(self) -> None:
        pass

    def build_argv(self, argv, **_paths) -> list[str]:
        return list(argv)

    def sweep(self, marker) -> None:
        pass
