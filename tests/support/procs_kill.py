"""Kill targets for the crash-and-recover journeys (spec FR-003, research R2). Stub scaffold: no logic yet."""


def run_to_kill(root, log, operation, point, nth, args):
    """Victim target (spawn child); stub."""


def kill_and_join(root, log, operation, point, nth, args, survivor=None):
    """Spawn the victim, join it, require exit code 77, then call ``survivor``; stub."""
