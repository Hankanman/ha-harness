"""Appliances and media players."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from itertools import pairwise
import random
from zoneinfo import ZoneInfo

from ...profiles import (
    APPLIANCE_DISHWASHER,
    APPLIANCE_DRYER,
    APPLIANCE_HOB,
    APPLIANCE_KETTLE,
    APPLIANCE_LAMP,
    APPLIANCE_OVEN,
    APPLIANCE_SCREEN,
    APPLIANCE_WASHER,
    ChannelSpec,
)
from ...spans import intersect, merge
from ...timeline import LOADING, TO_DRYER
from ..model import AreaHistory, Run
from ..signals import _alternating, _dark_spans, _labelled_spans, _presence_at, _walk


def _cooking_spells(history: AreaHistory) -> list[tuple[datetime, datetime]]:
    """Each dinner's cooking from the first minute to the last, steps out included.

    The cook's stays labelled ``cooking`` less any short step out between
    them (under fifteen minutes) joined into one spell: the hob is in use
    through all of it, in an empty kitchen for the steps out.
    """
    spells: list[tuple[datetime, datetime]] = []
    for a, b in _labelled_spans(history, "cooking"):
        if spells and a - spells[-1][1] < timedelta(minutes=15):
            spells[-1] = (spells[-1][0], b)
        else:
            spells.append((a, b))
    return spells


def _hob_runs(
    history: AreaHistory, rng: random.Random
) -> list[tuple[datetime, datetime]]:
    """A hob's element cycling through each cooking spell.

    It is on for twenty seconds to two minutes and off for ten to sixty,
    again and again, until the spell ends. The element switches itself on and
    off to hold its heat, so to a sensor that sees only that it flickers for
    as long as the cook is at it, near the hob or not.
    """
    on: list[tuple[datetime, datetime]] = []
    for a, b in _cooking_spells(history):
        moment = a + timedelta(seconds=rng.uniform(5, 40))
        while moment < b:
            burn = timedelta(seconds=rng.uniform(20, 120))
            on.append((moment, min(moment + burn, b)))
            moment += burn + timedelta(seconds=rng.uniform(10, 60))
    return on


def _laundry_runs(
    history: AreaHistory, kind: str, rng: random.Random
) -> list[tuple[datetime, datetime]]:
    """A washer or dryer's cycles, started when someone loads it.

    The washer runs for 55 to 85 minutes from a minute after the stay where
    it was loaded ends, the dryer for 70 to 100 minutes from a minute after
    the wash is moved. Each is clear of the next visit (the household leaves
    an hour and a half after a load before moving it and an hour and three
    quarters after that), so a machine is always done before it is emptied,
    with nobody in the room while it runs.
    """
    label, low, high = (
        (LOADING, 55.0, 85.0) if kind == APPLIANCE_WASHER else (TO_DRYER, 70.0, 100.0)
    )
    return [
        (
            b + timedelta(minutes=1),
            b + timedelta(minutes=1 + rng.uniform(low, high)),
        )
        for _, b in _labelled_spans(history, label)
    ]


def _appliance_runs(
    spec: ChannelSpec,
    history: AreaHistory,
    rng: random.Random,
    index: int,
    seed: int | str = 0,
) -> list[Run]:
    """An appliance doing what it does in a lived-in house.

    - a kettle boils for three minutes on most breakfast visits to the
      kitchen and on some others;
    - an oven is on for the forty minutes before family dinner;
    - a dishwasher runs for over two hours after dinner, most days, often
      with nobody in the kitchen: evidence of nobody;
    - a lamp is on while someone is awake in the room after dark;
    - a screen (a console, a monitor) is on while someone is at it, and
      sometimes left on.

    An appliance the area doesn't name is a chain.
    """
    kinds = history.area.appliances
    kind = kinds[index - 1] if index <= len(kinds) else None
    start, end = history.start, history.end
    awake = merge((p.start, p.end) for p in history.presence if p.awake > 0)
    on: list[tuple[datetime, datetime]] = []
    if kind == APPLIANCE_KETTLE:
        breakfast = _labelled_spans(history, "breakfast")
        for a, b in awake:
            chance = 0.9 if intersect([(a, b)], breakfast) else 0.3
            if rng.random() < chance:
                boil = a + timedelta(seconds=rng.uniform(20, 240))
                on.append((boil, boil + timedelta(minutes=rng.uniform(2.5, 4.0))))
    elif kind in (APPLIANCE_OVEN, APPLIANCE_DISHWASHER):
        tz = ZoneInfo(history.time_zone)
        dinners: dict[date, tuple[datetime, datetime]] = {}
        for a, b in _labelled_spans(history, "dinner"):
            day = a.astimezone(tz).date()
            first = dinners.get(day)
            dinners[day] = (min(first[0], a), max(first[1], b)) if first else (a, b)
        for a, b in dinners.values():
            if kind == APPLIANCE_OVEN:
                on.append((a - timedelta(minutes=40), a - timedelta(minutes=5)))
            elif rng.random() < 0.75:
                go = b + timedelta(minutes=rng.uniform(30, 90))
                on.append((go, go + timedelta(minutes=rng.uniform(130, 160))))
    elif kind in (APPLIANCE_WASHER, APPLIANCE_DRYER):
        # Its own stream, so a machine doesn't shift anything the room draws.
        wash_rng = random.Random(
            f"{kind}:{seed}:{history.area.slug}:{index}:{history.start.isoformat()}"
        )
        on = _laundry_runs(history, kind, wash_rng)
    elif kind == APPLIANCE_HOB:
        # Its own stream, so a hob doesn't shift anything the kitchen draws.
        hob_rng = random.Random(
            f"hob:{seed}:{history.area.slug}:{index}:{history.start.isoformat()}"
        )
        on = _hob_runs(history, hob_rng)
    elif kind == APPLIANCE_LAMP:
        lit = intersect(awake, _dark_spans(history))
        on = [(a, b + timedelta(minutes=rng.uniform(0.5, 3))) for a, b in lit]
    elif kind == APPLIANCE_SCREEN:
        for a, b in awake:
            if rng.random() < 0.8:
                left_on = (
                    rng.uniform(0, 40) if rng.random() < 0.15 else rng.uniform(0, 2)
                )
                on.append(
                    (
                        a + timedelta(minutes=rng.uniform(0, 3)),
                        b + timedelta(minutes=left_on),
                    )
                )
    else:
        head_count = _presence_at(history.presence)
        return list(
            _walk(
                start,
                end,
                lambda moment: spec.p_active(*head_count(moment)),
                spec.mean_active_minutes,
                rng,
            )
        )
    return _alternating(on, start, end)


#: How likely the TV goes on for a visit, by the hour it starts.
def _tv_chance(hour: int) -> float:
    if 17 <= hour < 23:
        return 0.75
    if 9 <= hour < 17:
        return 0.35
    return 0.2


def _media_runs(
    history: AreaHistory, rng: random.Random
) -> tuple[list[Run], list[str]]:
    """A TV or games PC following visits: playing, paused, left on, or off.

    It goes on for a visit with a chance that rises into the evening, and
    pauses while the room empties for a moment (back within ten minutes).
    Now and then it's left playing to an empty room; in a bedroom someone
    sometimes falls asleep to it.
    """
    tz = ZoneInfo(history.time_zone)
    start, end = history.start, history.end
    awake = merge((p.start, p.end) for p in history.presence if p.awake > 0)
    playing: list[tuple[datetime, datetime]] = []
    for a, b in awake:
        if rng.random() >= _tv_chance(a.astimezone(tz).hour):
            continue
        tail = (
            timedelta(minutes=rng.uniform(30, 90))
            if rng.random() < 0.1
            else timedelta(0)
        )
        playing.append((a + timedelta(minutes=rng.uniform(0, 4)), b + tail))
    if history.area.purpose == "sleeping":
        playing.extend(
            (p.start, min(p.end, p.start + timedelta(minutes=30)))
            for p in history.presence
            if p.asleep > 0 and p.awake == 0 and rng.random() < 0.05
        )
    playing = merge(playing)

    runs: list[Run] = []
    states: list[str] = []
    moment = start
    for a, b in playing:
        a, b = max(a, start), min(b, end)
        if b <= a:
            continue
        if a > moment:
            gap = a - moment
            # Back within ten minutes: it was only paused.
            paused = bool(runs) and gap <= timedelta(minutes=10)
            runs.append(Run(active=paused, start=moment, end=a))
            states.append("paused" if paused else "off")
        if runs and runs[-1].active and states[-1] == "playing":
            runs[-1] = Run(active=True, start=runs[-1].start, end=b)
        else:
            runs.append(Run(active=True, start=a, end=b))
            states.append("playing")
        moment = b
    if moment < end:
        runs.append(Run(active=False, start=moment, end=end))
        states.append("off")
    return runs, states


def _switched_on(
    runs: list[Run],
    states: list[str],
    spans: list[tuple[datetime, datetime]],
    on_state: str | None,
) -> tuple[list[Run], list[str]]:
    """Switch a sensor on during ``spans``, keeping every run outside them.

    Only stretches that were idle and fall inside a span change: they turn
    active, labelled ``on_state``. Everything else keeps its own run and
    state (a media player's ``paused`` gap stays paused), and neighbouring
    pieces with the same state are merged again.

    Args:
        runs: The sensor's runs, covering its window.
        states: Each run's state, or empty for the channel's defaults.
        spans: When the sensor is switched on.
        on_state: The state of switched-on stretches, used only when the
            sensor has its own states.

    Returns:
        The new runs, and their states (empty if ``states`` was).
    """
    on = merge(spans)
    pieces: list[tuple[Run, str | None]] = []
    for index, run in enumerate(runs):
        label = states[index] if states else None
        cuts = sorted(
            {run.start, run.end}
            | {t for a, b in on for t in (a, b) if run.start < t < run.end}
        )
        for a, b in pairwise(cuts):
            inside = any(s <= a and b <= e for s, e in on)
            if inside and not run.active:
                pieces.append((Run(active=True, start=a, end=b), on_state))
            else:
                pieces.append((Run(active=run.active, start=a, end=b), label))
    merged: list[tuple[Run, str | None]] = []
    for run, label in pieces:
        if merged and merged[-1][0].active == run.active and merged[-1][1] == label:
            previous = merged[-1][0]
            merged[-1] = (
                Run(active=run.active, start=previous.start, end=run.end),
                label,
            )
        else:
            merged.append((run, label))
    new_runs = [run for run, _ in merged]
    if not states:
        return new_runs, []
    return new_runs, [label or "" for _, label in merged]
