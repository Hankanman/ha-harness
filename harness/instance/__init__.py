"""Lifecycle of a throwaway Home Assistant instance.

An instance is one directory. Everything about it -- generated config, seeded
storage, the installed integrations, logs, and the harness's own notes about
how it was built -- lives inside, so ``destroy`` is a single recursive delete
and a forgotten instance costs nothing but disk.

The harness's notes (``harness.json``) record each installed integration
under its plugin's name: where its code came from (``harness.sources``),
the version that was installed, and whatever the plugin kept when it set
the integration up (its config entry id, say).
"""

from .base import (
    DEFAULT_PASSWORD,
    DEFAULT_USERNAME,
    HARNESS_ROOT,
    MARKER,
    InstanceError,
    child_environment,
    free_port,
)
from .instance import Instance

__all__ = [
    "DEFAULT_PASSWORD",
    "DEFAULT_USERNAME",
    "HARNESS_ROOT",
    "MARKER",
    "Instance",
    "InstanceError",
    "child_environment",
    "free_port",
]
