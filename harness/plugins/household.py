"""The people who live in the house, over its rooms and devices.

Asking for a profile (``new --profile``), or for anything that needs a
lived-in house, installs this and the mock devices it moves.
"""

from __future__ import annotations

from . import Plugin


class Household(Plugin):
    """A house lived in as its profile describes."""

    name = "household"
    title = "Household"
    part = True
    requires = ("devices",)


plugin = Household()
