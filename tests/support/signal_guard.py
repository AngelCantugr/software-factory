"""Guard for tests that run code which sends real signals (`ClaudeLocalRunner.cancel`).

``install(monkeypatch)`` replaces ``os.kill``, ``os.killpg`` and ``signal.pidfd_send_signal`` in
this interpreter. ``os.kill`` reaches only processes started through ``subprocess.Popen`` after the
install (or listed in ``killable``); the other two are always refused, since neither a process group
nor a pidfd is checked against that set. A refused signal is dropped and recorded in ``refused``.

Not covered:

* a spawned ``kill`` or ``pkill`` (or any other child that signals), which runs unguarded;
* a ``from os import kill`` (or ``killpg``) binding made before the install;
* direct libc calls, for instance through ``ctypes``.
"""

import os
import signal
import subprocess


class SignalGuard:
    """What was signalled through the guarded calls."""

    def __init__(self, killable=()):
        self.spawned = set(killable)  # pids that may be signalled
        self.sent = []  # (pid, signal) aimed at any process through os.kill
        self.refused = []  # the signals dropped because the target is not allowed
        self.swallow = set()  # allowed pids that must survive a kill

    def sent_to(self, pid):
        return [sig for target, sig in self.sent if target == pid]


def install(monkeypatch, killable=()):
    """Patch the signalling calls until ``monkeypatch`` is undone; return the ``SignalGuard``."""
    guard = SignalGuard(killable)
    real_kill = os.kill

    class TrackedPopen(subprocess.Popen):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            guard.spawned.add(self.pid)

    def guarded_kill(pid, sig):
        if sig == 0:
            return real_kill(pid, sig)
        guard.sent.append((pid, sig))
        if pid not in guard.spawned:
            guard.refused.append((pid, sig))
            return None
        if pid in guard.swallow:
            return None
        return real_kill(pid, sig)

    def refused_killpg(pgid, sig):
        guard.refused.append((-pgid, sig))

    def refused_pidfd_send_signal(pidfd, sig, *args):
        guard.refused.append((f"pidfd {pidfd}", sig))

    monkeypatch.setattr(subprocess, "Popen", TrackedPopen)
    monkeypatch.setattr(os, "kill", guarded_kill)
    monkeypatch.setattr(os, "killpg", refused_killpg)
    # macOS has no pidfd_send_signal, hence raising=False.
    monkeypatch.setattr(
        signal, "pidfd_send_signal", refused_pidfd_send_signal, raising=False
    )
    return guard
