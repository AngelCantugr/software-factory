"""The Runner interface: how the core asks an external runner to start and find work."""

from typing import Protocol


class Runner(Protocol):
    """Interface declaration only; implementations live outside the core."""

    def launch(self, order_id: str, launch_description: dict) -> str:
        """Start the order and return a handle.

        The core treats any Exception raised here as an unknown outcome.
        """
        ...

    def lookup(self, order_id: str) -> str | None:
        """Return the handle for an already-launched order, or None if none is found.

        The core treats any Exception raised here as an inconclusive lookup.
        """
        ...
