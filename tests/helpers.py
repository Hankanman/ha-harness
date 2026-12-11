"""What the history tests share."""

from __future__ import annotations

from datetime import datetime, timedelta

from harness import history
from harness.profiles import PROFILES

Span = tuple[datetime, datetime]


def generate(
    start: datetime, profile: str, days: int, seed: int = 7
) -> dict[str, history.AreaHistory]:
    """A profile's history over ``days`` from ``start``, by area."""
    return history.generate(
        PROFILES[profile],
        days=days,
        time_zone="UTC",
        seed=seed,
        start=start,
        end=start + timedelta(days=days),
    )


def hours(spans: list[Span]) -> float:
    """How long spans last in all."""
    return sum((b - a).total_seconds() for a, b in spans) / 3600


def overlap(first: list[Span], second: list[Span]) -> list[Span]:
    """Where any of ``first`` meets any of ``second``."""
    return [
        (max(a, c), min(b, d))
        for a, b in first
        for c, d in second
        if min(b, d) > max(a, c)
    ]


def on(sensor: history.SensorHistory) -> list[Span]:
    """When a sensor read on."""
    return [(r.start, r.end) for r in sensor.runs if r.active]
