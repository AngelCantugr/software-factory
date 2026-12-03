"""Swarm, lock-holder and observer targets (spec FR-004, FR-005, FR-008a; research R6).

Stub-only scaffold: the bodies are written by the GREEN tasks T100, T102, T104 and T106.
"""


def swarm_dispatch(root, log, targets, results_path):
    """Spawn-child target: attempt dispatch on every (order_id, request_hash) target."""


def swarm_mixed(root, log, script, results_path):
    """Spawn-child target: run the per-process operation script for its rounds."""


def hold_lock(root, seconds, ready_path):
    """Spawn-child target: BEGIN IMMEDIATE, write ready_path, sleep, ROLLBACK."""


def observe(root, stop_path, results_path):
    """Spawn-child target: read-only snapshots until stop_path appears."""
