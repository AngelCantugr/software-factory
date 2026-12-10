"""Turning off the hooks git's configuration defines, shared by every adapter that runs git."""

import os
import re

# The names that define a hook in configuration; group 1 is the hook's name.
_HOOK_KEY = re.compile(r"hook\.(.*)\.(?:command|event)", re.DOTALL)


def disable_configured_hooks(config_names: bytes) -> list[str] | None:
    """``-c`` arguments that disable every hook the NUL-separated configuration names define.

    Neither core.hooksPath nor --no-verify reaches a hook defined in configuration.
    None means a hook cannot be disabled this way, so the caller must not run git.
    """
    hooks = set()
    # fsdecode round-trips any bytes back into argv, so no name is altered on the way.
    for key in os.fsdecode(config_names).split("\0"):
        if match := _HOOK_KEY.fullmatch(key):
            if "=" in match[1]:
                return None  # -c would end the key there and disable nothing
            hooks.add(match[1])
    return [
        argument
        for hook in sorted(hooks)
        for argument in ("-c", f"hook.{hook}.enabled=false")
    ]
