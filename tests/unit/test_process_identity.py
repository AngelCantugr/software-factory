"""Start time of a process, the half of a claim holder's identity beside its pid (FR-009)."""

import builtins
import io
import os
import subprocess
import sys

from software_factory import core, process_identity

TICKS = 8675309


def _stat_line(pid):
    """A /proc/<pid>/stat line whose field 22 is TICKS and every other number differs from it."""
    # The command name holds spaces and a ")" so that counting fields from the left goes wrong.
    fields = {number: str(1000 + number) for number in range(4, 53)}
    fields[22] = str(TICKS)
    return f"{pid} (a b) c) S " + " ".join(fields[n] for n in sorted(fields)) + "\n"


def _replace_proc(monkeypatch, stat_by_path):
    """Serve /proc from `stat_by_path` alone; an empty dict is a machine without /proc."""

    def replacing(real_open):
        def fake_open(file, *args, **kwargs):
            path = str(file)
            if not path.startswith("/proc"):
                return real_open(file, *args, **kwargs)
            if path not in stat_by_path:
                raise FileNotFoundError(path)
            content = stat_by_path[path]
            binary = "b" in (args[0] if args else kwargs.get("mode", "r"))
            return io.BytesIO(content.encode()) if binary else io.StringIO(content)

        return fake_open

    monkeypatch.setattr(builtins, "open", replacing(builtins.open))
    monkeypatch.setattr(io, "open", replacing(io.open))


def _ps_lstart(pid):
    """The text the requirement names, read here independently of the code under test."""
    return subprocess.run(
        ["ps", "-o", "lstart=", "-p", str(pid)],
        env={**os.environ, "LC_ALL": "C", "TZ": "UTC"},
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()


def _dead_pid():
    child = subprocess.Popen([sys.executable, "-c", "pass"])
    child.wait()
    return child.pid


def test_start_time_reads(monkeypatch):
    pid = os.getpid()
    dead = _dead_pid()

    with monkeypatch.context() as patch:
        _replace_proc(patch, {f"/proc/{pid}/stat": _stat_line(pid)})
        from_proc = process_identity.start_time(pid)
    assert from_proc == TICKS, (
        f"with /proc available, start_time must be the integer start ticks (stat field 22) "
        f"{TICKS}, got {from_proc!r}"
    )

    # A caller's own time zone and locale must not change the text, or two readers of one process
    # would disagree about its identity.
    expected = _ps_lstart(pid)
    monkeypatch.setenv("TZ", "America/Los_Angeles")
    monkeypatch.setenv("LC_ALL", "fr_FR.UTF-8")
    with monkeypatch.context() as patch:
        _replace_proc(patch, {})
        from_ps = process_identity.start_time(pid)
        from_ps_dead = process_identity.start_time(dead)
    assert isinstance(from_ps, str) and from_ps.strip() == expected, (
        f"without /proc, start_time must be the `ps -o lstart=` text read with LC_ALL=C and "
        f"TZ=UTC ({expected!r}), got {from_ps!r}"
    )
    assert from_ps_dead is None, (
        f"without /proc, start_time of a dead pid must be None, got {from_ps_dead!r}"
    )

    on_this_machine = process_identity.start_time(dead)
    assert on_this_machine is None, (
        f"start_time of a dead pid must be None, got {on_this_machine!r}"
    )

    assert not hasattr(core, "_pid_start"), (
        "core._pid_start must be gone: the start-time read lives in process_identity"
    )
