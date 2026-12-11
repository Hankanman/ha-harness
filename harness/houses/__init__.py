"""The houses that ship with the harness, and who lives in them."""

from __future__ import annotations

from ..catalogue import Profile
from . import couple, family
from .couple import COUPLE
from .family import FAMILY

__all__ = ["COUPLE", "FAMILY", "PROFILES"]

PROFILES: dict[str, Profile] = {**family.PROFILES, **couple.PROFILES}
