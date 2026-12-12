"""Offer the tests' own houses (``variants``) by name, as the harness would."""

from __future__ import annotations

import variants

from harness.profiles import PROFILES

PROFILES.update(variants.ALL)
