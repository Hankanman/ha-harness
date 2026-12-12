"""Throwaway Home Assistant instances for integration developers.

The harness builds a disposable HA config directory, seeds it with a config
entry, matching HA areas, mock sensor entities and synthetic learned history,
then starts a real Home Assistant against it. Everything it writes lives under
one directory that can be deleted afterwards.

See https://haharness.dev/ for the documentation, or run
``harness --help``.
"""

from __future__ import annotations

__all__ = ["__doc__"]
