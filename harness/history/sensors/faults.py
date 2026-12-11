"""Sensors that misbehave on purpose."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
import random
from zoneinfo import ZoneInfo

from ...profiles import TIMER_SPANS
from ...spans import complement, intersect
from ..model import AreaHistory, Run
from ..signals import _alternating, _episodes


def _timer_spans(history: AreaHistory) -> list[tuple[datetime, datetime]]:
    """Each day's ``TIMER_SPANS`` over the window, in local time, as UTC."""
    tz = ZoneInfo(history.time_zone)
    spans = []
    day = history.start.astimezone(tz).date() - timedelta(days=1)
    while day <= history.end.astimezone(tz).date():
        for on_h, on_m, off_h, off_m in TIMER_SPANS:
            on = datetime(day.year, day.month, day.day, on_h, on_m, tzinfo=tz)
            off = datetime(day.year, day.month, day.day, off_h, off_m, tzinfo=tz)
            spans.append((on.astimezone(UTC), off.astimezone(UTC)))
        day += timedelta(days=1)
    return spans


def _flapping(runs: list[Run], history: AreaHistory, rng: random.Random) -> list[Run]:
    """Bursts of rapid on/off, a couple a day, over whatever it was reporting."""
    bursts = _episodes(history, rng, per_day=2.0, minutes=(3.0, 15.0))
    active = [(r.start, r.end) for r in runs if r.active]
    kept = intersect(active, complement(bursts, history.start, history.end))
    for a, b in bursts:
        moment, on = a, True
        while moment < b:
            step = timedelta(seconds=rng.uniform(2, 10))
            if on:
                kept.append((moment, min(moment + step, b)))
            moment += step
            on = not on
    return _alternating(kept, history.start, history.end)


def _loses_presence(
    runs: list[Run], history: AreaHistory, rng: random.Random
) -> list[Run]:
    """Quiet spells of two to ten minutes inside occupied stretches.

    About one every other hour of occupied time, so a long evening in the
    room has a few and a quick visit usually none. Only what the sensor was
    reporting is removed: nothing is added, so it never comes on in an empty
    room.
    """
    rate = 0.5 / 3600.0
    quiet: list[tuple[datetime, datetime]] = []
    for occupied in history.occupied:
        moment = occupied.start + timedelta(seconds=rng.expovariate(rate))
        while moment < occupied.end:
            length = timedelta(minutes=rng.uniform(2.0, 10.0))
            quiet.append((moment, min(moment + length, occupied.end)))
            moment += length + timedelta(seconds=rng.expovariate(rate))
    active = [(r.start, r.end) for r in runs if r.active]
    kept = intersect(active, complement(quiet, history.start, history.end))
    return _alternating(kept, history.start, history.end)
