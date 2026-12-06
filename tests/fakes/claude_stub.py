#!/usr/bin/env python3
"""Stand-in `claude` executable (spec FR-012, research R8).

Records every invocation and mimics the two CLI shapes the runner uses (s4-findings.md rows 18, 21):

* ``claude --bg -n <name> ...`` prints ``backgrounded · <8 hex> · <name>``.
* ``claude agents --json --all --cwd <dir>`` prints a JSON array of the sessions started with that
  realpath cwd, each with ``pid, id, cwd, kind, startedAt, sessionId, name, status, state``.

Configuration (environment variables, set by a per-test wrapper because the runner clears the rest):

* ``STUB_MODE``: ``ok`` (default), ``fail``, ``hang``, ``canary``, ``dup``, ``badjson``, ``delay``.
* ``STUB_LOG``: path of a JSONL call log; one object per invocation with ``argv``, ``env`` (only the
  allowlisted ``PATH``, ``HOME``, ``USER``, never ``STUB_*``) and ``cwd``.
* ``STUB_CANARY``: string printed on stdout and stderr in mode ``canary``.
* ``STUB_DELAY``: N, the number of listing calls that list nothing in mode ``delay``.

``claude stop <id>`` is recorded and succeeds; ``claude rm <id>`` is recorded and drops that session
from the listing state.

State files live next to ``STUB_LOG`` so they survive across processes (each call is a new process):
``<STUB_LOG>.sessions`` (JSON list of started sessions) and ``<STUB_LOG>.listings`` (the durable count
of listing calls, used by mode ``delay``).
"""

import json
import os
import sys
import time
import uuid
from pathlib import Path

ALLOWLIST = ("PATH", "HOME", "USER")


def _log_path():
    value = os.environ.get("STUB_LOG")
    return Path(value) if value else None


def _state_path(suffix):
    log = _log_path()
    return log.with_name(log.name + suffix) if log else None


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


def _load_sessions():
    path = _state_path(".sessions")
    if path is None or not path.exists():
        return []
    return json.loads(path.read_text())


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
    sessions = _load_sessions()
    entry = _entry(uuid.uuid4().hex[:8], name, os.path.realpath(os.getcwd()))
    sessions.append(entry)
    path = _state_path(".sessions")
    if path is not None:
        path.write_text(json.dumps(sessions))
    print(f"backgrounded · {entry['id']} · {name}")


def _drop(session_id):
    """`claude rm <id>`: remove the session from the listing state."""
    path = _state_path(".sessions")
    if path is not None:
        kept = [s for s in _load_sessions() if s["id"] != session_id]
        path.write_text(json.dumps(kept))


def _next_listing_count():
    """Increment and return the durable listing-call counter (1 on the first listing)."""
    path = _state_path(".listings")
    if path is None:
        return 1
    count = (int(path.read_text()) if path.exists() else 0) + 1
    path.write_text(str(count))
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
    entries = [s for s in _load_sessions() if cwd is None or s["cwd"] == cwd]
    if mode == "dup":
        entries = entries + [
            {**e, "id": uuid.uuid4().hex[:8], "sessionId": str(uuid.uuid4())}
            for e in entries
        ]
    print(json.dumps(entries))


def main(argv):
    mode = os.environ.get("STUB_MODE", "ok")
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
    elif argv[:1] == ["rm"] and len(argv) > 1:
        _drop(argv[1])
    elif "--bg" in argv:
        _start(argv)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
