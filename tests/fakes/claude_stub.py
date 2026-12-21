#!/usr/bin/env python3
"""Stand-in `claude` executable (spec FR-012, research R8).

Records every invocation and mimics the CLI shapes the runner uses (s4-findings.md rows 18, 21;
s7-findings.md Q1, Q4):

* ``claude --bg -n <name> ...`` prints ``backgrounded · <8 hex> · <name>``.
* ``claude agents --json --all --cwd <dir>`` prints a JSON array of the sessions started with that
  realpath cwd, each with ``pid, id, cwd, kind, startedAt, sessionId, name, status, state``.

Configuration (environment variables, set by a per-test wrapper because the runner clears the rest):

* ``STUB_MODE``: ``ok`` (default), ``fail``, ``hang``, ``canary``, ``dup``, ``badjson``, ``delay``.
* ``STUB_LOG``: path of a JSONL call log; one object per invocation with ``argv``, ``env`` (only the
  allowlisted ``PATH``, ``HOME``, ``USER``, never ``STUB_*``) and ``cwd``.
* ``STUB_CANARY``: string printed on stdout and stderr in mode ``canary``.
* ``STUB_DELAY``: N, the number of listing calls that list nothing in mode ``delay``.

``claude stop <id>`` drops that session's ``pid`` and ``status``, and marks it ``stopped`` if it was
``working`` or ``blocked``; ``claude rm <id>`` drops the session from the listing state. Both are
recorded and succeed.

``STUB_STOP_MODE``, ``STUB_RM_MODE`` and ``STUB_AGENTS_MODE`` replace ``STUB_MODE`` for that command
only (``fail``, ``hang`` or ``canary``), leaving the sessions as they were.

Tests call ``set_state`` to put a session in any ``state``, with or without its ``pid`` and ``status``.

State files live next to ``STUB_LOG`` so they survive across processes (each call is a new process):
``<STUB_LOG>.sessions`` (JSON list of started sessions) and ``<STUB_LOG>.listings`` (the durable count
of listing calls, used by mode ``delay``).
"""

import contextlib
import fcntl
import json
import os
import sys
import time
import uuid
from pathlib import Path

ALLOWLIST = ("PATH", "HOME", "USER")
PROCESS_KEYS = ("pid", "status")
COMMANDS_WITH_OWN_MODE = ("stop", "rm", "agents")


def _log_path():
    value = os.environ.get("STUB_LOG")
    return Path(value) if value else None


def _sibling(log, suffix):
    return log.with_name(log.name + suffix)


def _state_path(suffix):
    log = _log_path()
    return _sibling(log, suffix) if log else None


def _record(argv):
    log = _log_path()
    if log is None:
        return
    entry = {
        "argv": argv,
        "env": {k: os.environ[k] for k in ALLOWLIST if k in os.environ},
        "cwd": os.getcwd(),
    }
    with log.open("a") as handle:
        handle.write(json.dumps(entry) + "\n")


@contextlib.contextmanager
def _state_lock(log=None):
    """Hold an exclusive flock on ``<STUB_LOG>.lock`` so concurrent stub processes serialise."""
    log = log or _log_path()
    if log is None:
        yield
        return
    with _sibling(log, ".lock").open("a") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        yield


def _write_atomic(path, text):
    """Write via a temp file and ``os.replace`` so a reader never sees a half-written file."""
    temp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    temp.write_text(text)
    os.replace(temp, path)


def _load_sessions(path):
    if path is None or not path.exists():
        return []
    return json.loads(path.read_text())


def _save_sessions(path, sessions):
    if path is not None:
        _write_atomic(path, json.dumps(sessions))


def _entry(session_id, name, cwd):
    return {
        "pid": os.getpid(),
        "id": session_id,
        "cwd": cwd,
        "kind": "background",
        "startedAt": int(time.time() * 1000),
        "sessionId": str(uuid.uuid4()),
        "name": name,
        "status": "idle",
        "state": "done",
    }


def _start(argv):
    name = argv[argv.index("-n") + 1] if "-n" in argv else "unnamed"
    path = _state_path(".sessions")
    entry = _entry(uuid.uuid4().hex[:8], name, os.path.realpath(os.getcwd()))
    with _state_lock():
        _save_sessions(path, [*_load_sessions(path), entry])
    print(f"backgrounded · {entry['id']} · {name}")


def _drop(session_id):
    """`claude rm <id>`: remove the session from the listing state."""
    path = _state_path(".sessions")
    with _state_lock():
        _save_sessions(path, [s for s in _load_sessions(path) if s["id"] != session_id])


def _drop_process(session):
    for key in PROCESS_KEYS:
        session.pop(key, None)


def _stop(session_id):
    """`claude stop <id>`: a finished or failed session keeps its state (s7-findings.md Q1, Q4)."""
    path = _state_path(".sessions")
    with _state_lock():
        sessions = _load_sessions(path)
        for session in sessions:
            if session["id"] == session_id:
                if session["state"] in ("working", "blocked"):
                    session["state"] = "stopped"
                _drop_process(session)
        _save_sessions(path, sessions)


def set_state(log_path, session_id, state, *, keep_process):
    """Test control, not a CLI command: set one session's ``state`` without logging a call."""
    path = _sibling(Path(log_path), ".sessions")
    with _state_lock(Path(log_path)):
        sessions = _load_sessions(path)
        session = next(s for s in sessions if s["id"] == session_id)
        session["state"] = state
        if not keep_process:
            _drop_process(session)
        _save_sessions(path, sessions)


def _next_listing_count():
    """Increment and return the durable listing-call counter (1 on the first listing)."""
    path = _state_path(".listings")
    if path is None:
        return 1
    with _state_lock():
        count = (int(path.read_text()) if path.exists() else 0) + 1
        _write_atomic(path, str(count))
    return count


def _list(argv, mode):
    cwd = os.path.realpath(argv[argv.index("--cwd") + 1]) if "--cwd" in argv else None
    if mode == "badjson":
        print("this is not json {")
        return
    count = _next_listing_count()
    if mode == "delay" and count <= int(os.environ.get("STUB_DELAY", "0")):
        print("[]")
        return
    with _state_lock():
        sessions = _load_sessions(_state_path(".sessions"))
    entries = [s for s in sessions if cwd is None or s["cwd"] == cwd]
    if mode == "dup":
        entries = entries + [
            {**e, "id": uuid.uuid4().hex[:8], "sessionId": str(uuid.uuid4())}
            for e in entries
        ]
    print(json.dumps(entries))


def _mode_for(argv):
    command = argv[0] if argv else None
    own = (
        os.environ.get(f"STUB_{command.upper()}_MODE")
        if command in COMMANDS_WITH_OWN_MODE
        else None
    )
    return own or os.environ.get("STUB_MODE", "ok")


def main(argv):
    mode = _mode_for(argv)
    _record(argv)
    if mode == "hang":
        while True:
            time.sleep(60)
    if mode == "canary":
        canary = os.environ.get("STUB_CANARY", "CANARY")
        print(canary)
        print(canary, file=sys.stderr)
        return 1
    if mode == "fail":
        print("stub: simulated failure", file=sys.stderr)
        return 1
    if argv[:1] == ["agents"]:
        _list(argv, mode)
    elif argv[:1] == ["stop"] and len(argv) > 1:
        _stop(argv[1])
    elif argv[:1] == ["rm"] and len(argv) > 1:
        _drop(argv[1])
    elif "--bg" in argv:
        _start(argv)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
