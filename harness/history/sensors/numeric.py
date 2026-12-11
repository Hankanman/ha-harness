"""Power draw and the phones on an access point."""

from __future__ import annotations

from datetime import datetime, timedelta
import random

from ...profiles import ChannelSpec
from ...timeline import phone_counts
from ..model import AreaHistory
from ..signals import _presence_at, _walk

#: How often a plug reports while its load is on, and while on standby.
_POWER_ON_EVERY = timedelta(minutes=5)
_POWER_STANDBY_EVERY = timedelta(hours=1)


def _power_samples(
    spec: ChannelSpec, history: AreaHistory, rng: random.Random
) -> list[tuple[datetime, float]]:
    """A smart plug's readings: a PC on while someone is at it, standby otherwise.

    Reported when the load switches and every few minutes while it runs,
    as a plug reports, rather than on a fixed clock.
    """
    model = spec.numeric
    assert model is not None
    head_count = _presence_at(history.presence)

    def in_use(moment: datetime) -> float:
        return spec.p_active(*head_count(moment))

    samples: list[tuple[datetime, float]] = []
    for run in _walk(history.start, history.end, in_use, spec.mean_active_minutes, rng):
        moment = run.start
        while moment < run.end:
            if run.active:
                value = max(model.empty_mean, rng.gauss(model.occupied_mean, model.sd))
            else:
                value = max(0.0, rng.gauss(model.empty_mean, 0.3))
            samples.append((moment, round(value, model.decimals)))
            moment += _POWER_ON_EVERY if run.active else _POWER_STANDBY_EVERY
    return samples


def _wifi_samples(history: AreaHistory) -> list[tuple[datetime, float]]:
    """An access point's client count: the phones within its reach."""
    if history.residents is None:
        # No people to carry phones: one client while occupied.
        # One sample per moment: a room occupied from the start opens on
        # 1.0, never 0.0 then 1.0 (the seed's samples are unique per time).
        samples = {history.start: 0.0}
        for run in history.occupied:
            samples[run.start] = 1.0
            samples.setdefault(run.end, 0.0)
        return sorted((at, value) for at, value in samples.items() if at < history.end)
    places = history.area.wifi_covers or (history.area.slug,)
    return [
        (at, float(count))
        for at, count in phone_counts(history.residents, history.people, places)
    ]
