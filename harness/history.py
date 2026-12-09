"""Synthetic sensor history for a throwaway instance.

An instance with no history is only half an instance: nothing that learns
from the past has anything to look at. This module fabricates the history
instead of waiting days for it -- who was where, and what every mock sensor
did about it -- which backfill then lives through Home Assistant and the
live simulation carries on from now.

Occupancy comes from one of two places. A profile with a household is lived
in by people (``household.py``): each area is occupied by whoever is in it,
with a head count and how many of them are asleep. A profile without one
gets a two-state Markov chain per area whose stationary occupancy tracks the
profile's routine and whose dwell times come from ``mean_visit_minutes``.
Every sensor is then generated as a second chain conditioned on that
occupancy -- busier with more people awake, nearly still with only
sleepers -- and, with a household, also fires as people pass: a PIR as
someone walks in, a door as someone goes through it, the front door as
someone leaves or comes home. The declared ``p_active_occupied`` / ``p_active_empty`` shape the data but
are not what comes out of it: a sensor with a two-minute dwell time stays on
for a while after the room empties, so the realised correlation always drifts
from the target. The generator therefore measures what it produced, exactly,
and that measurement is the ground truth: what a plugin seeding an
integration's own store writes as learned, and what an integration's
correlation analysis can be held against.
"""

from __future__ import annotations

from bisect import bisect_right
from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from itertools import pairwise
from math import exp
import random
from zoneinfo import ZoneInfo

from homeassistant.util import dt as dt_util

from . import environment, household
from .household import Presence
from .profiles import (
    APPLIANCE_DISHWASHER,
    APPLIANCE_DRYER,
    APPLIANCE_HOB,
    APPLIANCE_KETTLE,
    APPLIANCE_LAMP,
    APPLIANCE_OVEN,
    APPLIANCE_SCREEN,
    APPLIANCE_WASHER,
    CHANNELS,
    FAULT_DROPOUTS,
    FAULT_FLAPPING,
    FAULT_LOSES_PRESENCE,
    FAULT_SILENT,
    FAULT_STUCK,
    FAULT_TIMER,
    MODEL_APPLIANCE,
    MODEL_BUTTON,
    MODEL_CHAIN,
    MODEL_COVER,
    MODEL_DESK,
    MODEL_DOOR,
    MODEL_LOCK,
    MODEL_MEDIA,
    MODEL_MMWAVE,
    MODEL_PAD,
    MODEL_PIR,
    MODEL_POWER,
    MODEL_SEAT,
    MODEL_WIFI,
    PULSE_CROSSING,
    PULSE_ENTRY,
    TIMER_SPANS,
    AreaSpec,
    ChannelSpec,
    Profile,
    area_entities,
)

#: Resolution the Markov chains are stepped at.
STEP = timedelta(minutes=1)

#: How often numeric channels are sampled.
SAMPLE_INTERVAL = timedelta(minutes=10)

#: Priors are bucketed into hourly slots, matching ``prior.DEFAULT_SLOT_MINUTES``.
SLOTS_PER_DAY = 24


@dataclass(frozen=True, slots=True)
class Run:
    """One uninterrupted stretch of a two-state chain.

    Attributes:
        active: Whether the chain was in its active state.
        start: Start of the stretch, aware UTC.
        end: End of the stretch, aware UTC.
    """

    active: bool
    start: datetime
    end: datetime

    @property
    def seconds(self) -> float:
        """Length of the stretch in seconds."""
        return (self.end - self.start).total_seconds()


@dataclass(slots=True)
class SensorHistory:
    """Generated history for one mock sensor.

    Attributes:
        entity_id: The sensor's entity id.
        channel: Channel name it was generated from.
        runs: Its state runs, for binary and media channels.
        samples: ``(timestamp, value)`` readings, for numeric channels.
        active_occupied_seconds: Seconds active while the area was occupied.
        occupied_seconds: Seconds the area was occupied over the window.
        active_empty_seconds: Seconds active while the area was empty.
        empty_seconds: Seconds the area was empty over the window.
        fault: The fault the profile gives it (``profiles.FAULT_*``), if any.
        states: The state of each run, when a channel has more than one
            idle or active state (a blind is ``open`` or ``closed``
            between moves); empty means each run's channel default.
        offline: When it dropped off the network (``FAULT_DROPOUTS``).
        used: The stays a seat sensor was used in (``MODEL_SEAT``): the whole
            stay, not just the bursts it was on for.
    """

    entity_id: str
    channel: str
    fault: str | None = None
    runs: list[Run] = field(default_factory=list)
    samples: list[tuple[datetime, float]] = field(default_factory=list)
    states: list[str] = field(default_factory=list)
    offline: list[tuple[datetime, datetime]] = field(default_factory=list)
    used: list[tuple[datetime, datetime]] = field(default_factory=list)
    active_occupied_seconds: float = 0.0
    occupied_seconds: float = 0.0
    active_empty_seconds: float = 0.0
    empty_seconds: float = 0.0

    @property
    def observed_prob_given_true(self) -> float:
        """Measured P(active | occupied) in the generated history."""
        if self.occupied_seconds <= 0:
            return 0.0
        return self.active_occupied_seconds / self.occupied_seconds

    @property
    def observed_prob_given_false(self) -> float:
        """Measured P(active | empty) in the generated history."""
        if self.empty_seconds <= 0:
            return 0.0
        return self.active_empty_seconds / self.empty_seconds


@dataclass(slots=True)
class AreaHistory:
    """Generated history for one area.

    Attributes:
        area: The area spec it came from.
        area_name: The area's display name, which is how the database keys it.
        start: Start of the generated window, aware UTC.
        end: End of the generated window, aware UTC.
        occupied: Occupied stretches.
        presence: Who was there over the occupied stretches: head counts,
            awake and asleep. One person awake throughout without a
            household.
        entries: When someone walked in (household only).
        exits: When someone walked out (household only).
        departures: When someone left or came home, for the front door
            of an entrance area (household only).
        time_zone: The instance's time zone.
        people: Everyone's timeline over the window (household only), for
            sensors that care who is where: a lock, blinds, phones.
        residents: The household, if the profile has one.
        pet: The pet's stays in this area. Never occupancy, but it trips
            motion sensors.
        activities: When someone was doing an activity here (a segment
            label such as ``"work"``), for each activity a partial-coverage
            sensor in the area is tied to. Written to the truth.
        sensors: Per-sensor history.
        slot_occupied_seconds: Occupied seconds per ``(weekday, hour)`` slot.
        slot_total_seconds: Total seconds per ``(weekday, hour)`` slot.
    """

    area: AreaSpec
    area_name: str
    start: datetime
    end: datetime
    occupied: list[Run] = field(default_factory=list)
    presence: list[Presence] = field(default_factory=list)
    entries: list[datetime] = field(default_factory=list)
    exits: list[datetime] = field(default_factory=list)
    departures: list[datetime] = field(default_factory=list)
    time_zone: str = "UTC"
    people: dict[str, list[household.Segment]] = field(default_factory=dict)
    residents: household.Household | None = None
    pet: list[household.Segment] = field(default_factory=list)
    activities: dict[str, list[tuple[datetime, datetime]]] = field(default_factory=dict)
    sensors: list[SensorHistory] = field(default_factory=list)
    slot_occupied_seconds: dict[tuple[int, int], float] = field(default_factory=dict)
    slot_total_seconds: dict[tuple[int, int], float] = field(default_factory=dict)

    @property
    def occupied_seconds(self) -> float:
        """Total occupied seconds over the window."""
        return sum(run.seconds for run in self.occupied)

    @property
    def total_seconds(self) -> float:
        """Length of the generated window in seconds."""
        return (self.end - self.start).total_seconds()

    @property
    def global_prior(self) -> float:
        """Fraction of the window the area was occupied."""
        if self.total_seconds <= 0:
            return 0.0
        return self.occupied_seconds / self.total_seconds


def _transition_probabilities(
    target: float, mean_active_minutes: float, step_minutes: float
) -> tuple[float, float]:
    """Solve per-step transition probabilities for a two-state chain.

    The chain is parameterised by where it should settle and how long an
    active stretch lasts: the leave rate follows from the mean duration, and
    the enter rate is whatever makes the stationary fraction equal ``target``.

    Args:
        target: Stationary probability of being active, in [0, 1].
        mean_active_minutes: Mean length of an active stretch.
        step_minutes: Chain step size in minutes.

    Returns:
        Tuple of ``(p_enter, p_leave)`` per step.
    """
    if target <= 0.0:
        return (0.0, 1.0)
    if target >= 1.0:
        return (1.0, 0.0)
    leave_rate = 1.0 / max(mean_active_minutes, step_minutes)
    enter_rate = leave_rate * target / (1.0 - target)
    return (
        1.0 - exp(-enter_rate * step_minutes),
        1.0 - exp(-leave_rate * step_minutes),
    )


def _walk(
    start: datetime,
    end: datetime,
    target_at: Callable[[datetime], float],
    mean_active_minutes: float,
    rng: random.Random,
) -> Iterator[Run]:
    """Step a two-state chain across a window, yielding merged runs.

    Args:
        start: Window start, aware UTC.
        end: Window end, aware UTC.
        target_at: Stationary active probability at a given moment.
        mean_active_minutes: Mean length of an active stretch.
        rng: Seeded random source.

    Yields:
        Consecutive runs covering the whole window, alternating state.
    """
    step_minutes = STEP.total_seconds() / 60.0
    moment = start
    active = rng.random() < target_at(start)
    run_start = start

    while moment < end:
        enter, leave = _transition_probabilities(
            target_at(moment), mean_active_minutes, step_minutes
        )
        flips = rng.random() < (leave if active else enter)
        moment += STEP
        if flips:
            yield Run(active=active, start=run_start, end=min(moment, end))
            active = not active
            run_start = moment

    if run_start < end:
        yield Run(active=active, start=run_start, end=end)


def _occupancy_target(area: AreaSpec, tz: ZoneInfo) -> Callable[[datetime], float]:
    """Build the area's routine lookup in local time.

    Args:
        area: The area whose routine to read.
        tz: Instance time zone. Routines are a local-time notion, and so are
            the prior slots they end up in.

    Returns:
        A callable from UTC moment to occupancy fraction.
    """

    def target(moment: datetime) -> float:
        local = moment.astimezone(tz)
        return area.occupancy.fraction_at(local.hour, local.weekday())

    return target


def _occupied_at(occupied: Sequence[Run]) -> Callable[[datetime], bool]:
    """Build a fast membership test over occupied stretches.

    Args:
        occupied: Occupied runs in ascending order.

    Returns:
        A callable answering whether a moment falls inside one of them. It
        assumes it is called with non-decreasing moments, which every caller
        here does, and walks the list once.
    """
    cursor = 0

    def is_occupied(moment: datetime) -> bool:
        nonlocal cursor
        while cursor < len(occupied) and occupied[cursor].end <= moment:
            cursor += 1
        return cursor < len(occupied) and occupied[cursor].start <= moment

    return is_occupied


def _presence_at(presence: Sequence[Presence]) -> Callable[[datetime], tuple[int, int]]:
    """Build a fast head-count lookup over presence stretches.

    Args:
        presence: Presence stretches in ascending order.

    Returns:
        A callable from moment to ``(awake, asleep)``, zero outside every
        stretch. Like ``_occupied_at`` it must be called with
        non-decreasing moments.
    """
    cursor = 0

    def at(moment: datetime) -> tuple[int, int]:
        nonlocal cursor
        while cursor < len(presence) and presence[cursor].end <= moment:
            cursor += 1
        if cursor < len(presence) and presence[cursor].start <= moment:
            return (presence[cursor].awake, presence[cursor].asleep)
        return (0, 0)

    return at


def _overlap_seconds(first: Sequence[Run], second: Sequence[Run]) -> float:
    """Seconds two ascending, non-overlapping run lists share."""
    total = 0.0
    i = j = 0
    while i < len(first) and j < len(second):
        start = max(first[i].start, second[j].start)
        end = min(first[i].end, second[j].end)
        if end > start:
            total += (end - start).total_seconds()
        if first[i].end <= second[j].end:
            i += 1
        else:
            j += 1
    return total


def _with_pulses(
    runs: list[Run],
    pulses: Sequence[datetime],
    seconds: float,
    probability: float,
    rng: random.Random,
    start: datetime,
    end: datetime,
) -> list[Run]:
    """Hold a sensor on for ``seconds`` after each pulse that fires.

    Args:
        runs: The sensor's chain, covering ``[start, end)``.
        pulses: Moments that may fire it, ascending.
        seconds: How long a pulse holds it on.
        probability: Chance each pulse fires.
        rng: Seeded random source.
        start: Window start.
        end: Window end.

    Returns:
        Alternating runs covering the window again, with the pulses merged
        into the active stretches.
    """
    hold = timedelta(seconds=seconds)
    active = [(run.start, run.end) for run in runs if run.active]
    active += [
        (moment, min(moment + hold, end))
        for moment in pulses
        if start <= moment < end and rng.random() < probability
    ]
    active.sort()
    merged: list[tuple[datetime, datetime]] = []
    for a, b in active:
        if merged and a <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], b))
        else:
            merged.append((a, b))
    result: list[Run] = []
    moment = start
    for a, b in merged:
        if a > moment:
            result.append(Run(active=False, start=moment, end=a))
        result.append(Run(active=True, start=a, end=b))
        moment = b
    if moment < end:
        result.append(Run(active=False, start=moment, end=end))
    return result


def _alternating(
    active: Sequence[tuple[datetime, datetime]], start: datetime, end: datetime
) -> list[Run]:
    """Merge active stretches and fill the gaps, covering ``[start, end)``."""
    merged: list[tuple[datetime, datetime]] = []
    for a, b in sorted(active):
        a, b = max(a, start), min(b, end)
        if b <= a:
            continue
        if merged and a <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], b))
        else:
            merged.append((a, b))
    runs: list[Run] = []
    moment = start
    for a, b in merged:
        if a > moment:
            runs.append(Run(active=False, start=moment, end=a))
        runs.append(Run(active=True, start=a, end=b))
        moment = b
    if moment < end:
        runs.append(Run(active=False, start=moment, end=end))
    return runs


#: How often a PIR catches the cat walking into its room, how often it
#: triggers while the cat prowls, and how often an mmWave sees it at all.
PET_PIR_CHANCE = 0.6
#: How long after someone walks in a PIR reports them.
PIR_ENTRY_LATENCY_SECONDS = (0.5, 3.0)
PET_TRIGGERS_PER_SECOND = 0.5 / 60.0
PET_MMWAVE_CHANCE = 0.3


def _pir_runs(spec: ChannelSpec, history: AreaHistory, rng: random.Random) -> list[Run]:
    """A PIR: fixed-length detections while someone moves, blind between.

    People in a room alternate between moving about and sitting still
    (a chain over "someone is moving", busier with more people awake,
    nearly still with only sleepers). While someone moves, the PIR is
    triggered at random, at ``trigger_rate`` per minute per person awake.
    Like most Zigbee PIRs, a trigger holds it on for ``hold_seconds``,
    then it is blind for ``blind_seconds`` before it can fire again. So its
    "on" stretches are short and all alike, which is how the integration
    tells a PIR from a presence sensor, and it goes quiet while someone
    sits still: the gap the motion timeout bridges.

    With a household, it also fires as someone walks in.
    """
    head_count = _presence_at(history.presence)
    # Someone lying in bed awake on a tablet barely moves: to a PIR they are as
    # still as a sleeper. (None unless a household has people do this.)
    in_bed = _in_bed_counter(history)

    def moving(moment: datetime) -> float:
        awake, asleep = head_count(moment)
        if in_bed is not None:
            still = min(in_bed(moment), awake)
            awake, asleep = awake - still, asleep + still
        return spec.p_active(awake, asleep)

    bouts = _walk(history.start, history.end, moving, spec.mean_active_minutes, rng)
    awake_at = _presence_at(history.presence)
    triggers: list[datetime] = []
    for bout in bouts:
        if not bout.active:
            continue
        awake, _ = awake_at(bout.start)
        if in_bed is not None:
            awake -= min(in_bed(bout.start), awake)
        per_second = spec.trigger_rate * max(1, awake) / 60.0
        moment = bout.start + timedelta(seconds=rng.expovariate(per_second))
        while moment < bout.end:
            triggers.append(moment)
            moment += timedelta(seconds=rng.expovariate(per_second))
    # Walking in: caught a moment later, not on the step through the door
    # (the person has to cross the PIR's zones, and Zigbee reports lag).
    triggers += [
        moment + timedelta(seconds=rng.uniform(*PIR_ENTRY_LATENCY_SECONDS))
        for moment in history.entries
        if rng.random() < spec.pulse_probability
    ]
    # The cat: caught walking in (most PIRs aren't pet-immune) and while it
    # prowls, not while it naps.
    for stay in history.pet:
        if stay.asleep:
            continue
        if rng.random() < PET_PIR_CHANCE:
            triggers.append(stay.start)
        moment = stay.start + timedelta(
            seconds=rng.expovariate(PET_TRIGGERS_PER_SECOND)
        )
        while moment < stay.end:
            triggers.append(moment)
            moment += timedelta(seconds=rng.expovariate(PET_TRIGGERS_PER_SECOND))
    triggers.sort()

    hold = timedelta(seconds=spec.hold_seconds)
    blind = timedelta(seconds=spec.blind_seconds)
    detections: list[tuple[datetime, datetime]] = []
    ready = history.start
    for moment in triggers:
        if moment < ready:
            continue
        detections.append((moment, moment + hold))
        ready = moment + hold + blind
    return _alternating(detections, history.start, history.end)


def _mmwave_runs(
    spec: ChannelSpec, history: AreaHistory, rng: random.Random
) -> list[Run]:
    """An mmWave presence sensor: on while anyone is there, asleep or not.

    It sees people sitting still and, at 60 GHz, sleepers breathing, so it
    holds "on" for as long as someone is in the room, and clears
    ``release_seconds`` after they go (its "unoccupied delay"). Its flaws
    are real ones: brief phantom detections in an empty room (a fan, a
    curtain, a radiator), ``phantoms_per_hour``, and dropouts on a very still
    sleeper, ``sleeper_dropouts_per_hour``, which a long release delay
    hides.
    """
    detected: list[tuple[datetime, datetime]] = []
    dropout_rate = spec.sleeper_dropouts_per_hour / 3600.0
    for stretch in history.presence:
        if stretch.awake > 0 or dropout_rate <= 0:
            detected.append((stretch.start, stretch.end))
            continue
        moment = stretch.start
        drop = moment + timedelta(seconds=rng.expovariate(dropout_rate))
        while drop < stretch.end:
            detected.append((moment, drop))
            moment = drop + timedelta(seconds=rng.uniform(60, 300))
            drop = moment + timedelta(seconds=rng.expovariate(dropout_rate))
        if moment < stretch.end:
            detected.append((moment, stretch.end))

    # A cat is a small target: some stays it's seen, most it isn't.
    detected += [
        (stay.start, stay.end)
        for stay in history.pet
        if rng.random() < PET_MMWAVE_CHANCE
    ]

    phantom_rate = spec.phantoms_per_hour / 3600.0
    if phantom_rate > 0:
        gaps: list[tuple[datetime, datetime]] = []
        moment = history.start
        for run in history.occupied:
            if run.start > moment:
                gaps.append((moment, run.start))
            moment = max(moment, run.end)
        if moment < history.end:
            gaps.append((moment, history.end))
        for a, b in gaps:
            moment = a + timedelta(seconds=rng.expovariate(phantom_rate))
            while moment < b:
                detected.append(
                    (moment, moment + timedelta(seconds=rng.uniform(5, 40)))
                )
                moment += timedelta(seconds=rng.expovariate(phantom_rate))

    release = timedelta(seconds=spec.release_seconds)
    return _alternating(
        [(a, b + release) for a, b in detected], history.start, history.end
    )


def _complement(
    spans: Sequence[tuple[datetime, datetime]], start: datetime, end: datetime
) -> list[tuple[datetime, datetime]]:
    """The parts of ``[start, end)`` outside ascending, merged ``spans``."""
    gaps: list[tuple[datetime, datetime]] = []
    moment = start
    for a, b in spans:
        if a > moment:
            gaps.append((moment, min(a, end)))
        moment = max(moment, b)
    if moment < end:
        gaps.append((moment, end))
    return [(a, b) for a, b in gaps if b > a]


def _door_runs(
    spec: ChannelSpec, history: AreaHistory, rng: random.Random, index: int
) -> list[Run]:
    """A door's resting state as a household leaves it, opened as people pass.

    Open counts as evidence, so where a door rests matters as much as when
    it moves:

    - the front door (an entrance's first) is shut, open for a moment at
      every coming and going;
    - a bathroom door is shut while someone's in and stands open otherwise
      (now and then someone doesn't bother);
    - a bedroom door is shut while someone sleeps, and some days left shut;
    - a study door is shut for calls;
    - anything else stands open, and some nights is shut once everyone's
      gone up;

    and a shut internal door is opened for a moment by anyone going through.
    """
    tz = ZoneInfo(history.time_zone)
    start, end = history.start, history.end
    moment = timedelta(seconds=rng.uniform(15, 40))
    if history.area.entrance:
        if index > 1:
            # A back door: the chain, as before.
            return list(
                _walk(
                    start,
                    end,
                    lambda _: spec.p_active_empty,
                    spec.mean_active_minutes,
                    rng,
                )
            )
        opened = [(at, at + moment) for at in history.departures]
        return _alternating(opened, start, end)

    purpose = history.area.purpose
    shut: list[tuple[datetime, datetime]] = []
    if purpose == "bathroom":
        shut = [(r.start, r.end) for r in history.occupied if rng.random() < 0.9]
    elif purpose == "working":
        shut = [(r.start, r.end) for r in history.occupied if rng.random() < 0.6]
    elif purpose == "sleeping":
        asleep = _merge_spans(
            (p.start, p.end) for p in history.presence if p.asleep > 0
        )
        shut = [span for span in asleep if rng.random() < 0.85]
        day = start.astimezone(tz).date()
        while day <= end.astimezone(tz).date():
            if rng.random() < 0.35:
                midnight = datetime.combine(day, time(), tzinfo=tz)
                daytime = (
                    (midnight + timedelta(hours=9)).astimezone(UTC),
                    (midnight + timedelta(hours=17)).astimezone(UTC),
                )
                shut += _complement(
                    [(r.start, r.end) for r in history.occupied], *daytime
                )
            day += timedelta(days=1)
    else:
        # Some nights the last one up shuts it.
        empty = _complement([(r.start, r.end) for r in history.occupied], start, end)
        for a, b in empty:
            local = a.astimezone(tz)
            if (local.hour >= 22 or local.hour < 2) and (b - a) > timedelta(hours=4):
                if rng.random() < 0.6:
                    shut.append((a, b))
    shut = _merge_spans(shut)
    opened = _complement(shut, start, end)
    crossings = sorted([*history.entries, *history.exits])
    opened += [(at, at + moment) for at in crossings]
    return _alternating(opened, start, end)


def _dark_spans(history: AreaHistory) -> list[tuple[datetime, datetime]]:
    """Sunset to sunrise over the window."""
    tz = ZoneInfo(history.time_zone)
    spans = []
    day = history.start.astimezone(tz).date() - timedelta(days=1)
    while day <= history.end.astimezone(tz).date():
        _, sunset = household.sun_times(day, tz)
        sunrise, _ = household.sun_times(day + timedelta(days=1), tz)
        spans.append((sunset, sunrise))
        day += timedelta(days=1)
    return spans


def _labelled_spans(
    history: AreaHistory, label: str
) -> list[tuple[datetime, datetime]]:
    """When someone in the area was doing ``label`` (dinner, breakfast)."""
    return _merge_spans(
        (segment.start, segment.end)
        for timeline in history.people.values()
        for segment in timeline
        if segment.place == history.area.slug and segment.label == label
    )


def _intersect_spans(
    first: Sequence[tuple[datetime, datetime]],
    second: Sequence[tuple[datetime, datetime]],
) -> list[tuple[datetime, datetime]]:
    """Where two ascending, merged span lists overlap."""
    result = []
    i = j = 0
    while i < len(first) and j < len(second):
        a, b = max(first[i][0], second[j][0]), min(first[i][1], second[j][1])
        if b > a:
            result.append((a, b))
        if first[i][1] <= second[j][1]:
            i += 1
        else:
            j += 1
    return result


#: The shortest a seated block or a time away from it lasts.
DESK_MIN_SEATED = timedelta(minutes=2)
DESK_MIN_AWAY = timedelta(minutes=1)
#: A sensor that caught the start of a stay comes on within this long of it:
#: the first mouse move or keystroke after sitting down. Short, because a
#: room-wide sensor and the PC are on together at most real onsets; a lag of
#: minutes would make the PC look off at nearly every one.
DESK_ONSET_LAG_SECONDS = 15.0
#: One that missed it stays off at least this long, so "on within five minutes
#: of the start" is exactly the sensor having caught the onset.
DESK_MISSED_MIN = timedelta(minutes=5)


def _desk_runs(
    spec: ChannelSpec, history: AreaHistory, rng: random.Random
) -> list[Run]:
    """A PC-in-use sensor: on while seated at a desk, not for the whole stay.

    It is tied to an activity (``spec.activity``, ``"work"``): only during
    stays labelled with it, so nothing at a weekend or in the evening. In a
    stay it is on at the start with probability ``spec.onset_share``; the
    rest it misses, and its first on comes after a gap, if the stay is long
    enough. From there it alternates seated blocks (exponential, averaging
    ``mean_active_minutes``) with time off the desk, standing, fidgeting or on
    a call, sized so the on-task share of the stay is
    ``p_active_occupied``. It clears ``release_seconds`` after the person
    leaves, as a lock screen takes to.

    The room's own occupancy sensors see him throughout, which is the point:
    this one has gaps while he is still there.
    """
    stays = _labelled_spans(history, spec.activity) if spec.activity else []
    share = min(max(spec.p_active_occupied, 0.01), 0.99)
    seated_mean = spec.mean_active_minutes * 60.0
    away_mean = seated_mean * (1.0 - share) / share
    release = timedelta(seconds=spec.release_seconds)
    detected: list[tuple[datetime, datetime]] = []
    for a, b in stays:
        if rng.random() < spec.onset_share:
            moment = a + timedelta(seconds=rng.uniform(0, DESK_ONSET_LAG_SECONDS))
        else:
            moment = (
                a
                + DESK_MISSED_MIN
                + timedelta(seconds=rng.expovariate(1.0 / away_mean))
            )
        while moment < b:
            seated = max(
                DESK_MIN_SEATED, timedelta(seconds=rng.expovariate(1.0 / seated_mean))
            )
            off = moment + seated
            if off >= b:
                detected.append((moment, b + release))
                break
            detected.append((moment, off))
            moment = off + max(
                DESK_MIN_AWAY, timedelta(seconds=rng.expovariate(1.0 / away_mean))
            )
    return _alternating(detected, history.start, history.end)


def _in_bed_counter(history: AreaHistory) -> Callable[[datetime], int] | None:
    """How many people are lying in bed awake in this area at a moment.

    ``None`` when nobody ever is (a household that doesn't give anyone a
    ``bed_screen_minutes``), so the sensors that use it behave exactly as
    they did before.
    """
    lists = []
    for timeline in history.people.values():
        spans = sorted(
            (s.start, s.end)
            for s in timeline
            if s.place == history.area.slug and s.label == household.IN_BED
        )
        if spans:
            lists.append((spans, [a for a, _ in spans]))
    if not lists:
        return None

    def count(moment: datetime) -> int:
        total = 0
        for spans, starts in lists:
            i = bisect_right(starts, moment) - 1
            if i >= 0 and moment < spans[i][1]:
                total += 1
        return total

    return count


def _bed_spans(history: AreaHistory, side: int) -> list[tuple[datetime, datetime]]:
    """When the person who sleeps on one side of the bed was in it.

    Asleep or lying awake (``IN_BED``), merged, so a night is one stretch
    broken only by a trip to the loo.
    """
    if history.residents is None:
        return []
    spans: list[tuple[datetime, datetime]] = []
    for slug, timeline in history.people.items():
        if household.bed_side(history.residents, slug, history.area.slug) != side:
            continue
        spans += [
            (s.start, s.end)
            for s in timeline
            if s.place == history.area.slug
            and (s.asleep or s.label == household.IN_BED)
        ]
    return _merge_spans(spans)


def _pad_runs(
    spec: ChannelSpec, history: AreaHistory, rng: random.Random, index: int
) -> list[Run]:
    """A pressure pad under one side of the bed: on while its sleeper is in it.

    Index 1 is the left side, 2 the right, and each is on only while the
    person who sleeps on that side is in bed, asleep or lying awake: a
    partner on nights leaves their side off while the other's is on, and a
    child climbing in presses neither. It notices someone settling after a
    few seconds, clears ``release_seconds`` after they get up, and now and
    then loses a sleeper who turns over (``sleeper_dropouts_per_hour``), for
    a minute or few.

    The room's PIR sees almost none of this, and its mmWave all of it.
    """
    release = timedelta(seconds=spec.release_seconds)
    dropout_rate = spec.sleeper_dropouts_per_hour / 3600.0
    detected: list[tuple[datetime, datetime]] = []
    for a, b in _bed_spans(history, index):
        moment = a + timedelta(seconds=rng.uniform(5, 60))
        if moment >= b:
            continue
        if dropout_rate > 0:
            drop = moment + timedelta(seconds=rng.expovariate(dropout_rate))
            while drop < b:
                detected.append((moment, drop))
                moment = drop + timedelta(seconds=rng.uniform(60, 300))
                drop = moment + timedelta(seconds=rng.expovariate(dropout_rate))
        if moment < b:
            detected.append((moment, b + release))
    return _alternating(detected, history.start, history.end)


def _seat_runs(
    spec: ChannelSpec, history: AreaHistory, rng: random.Random
) -> tuple[list[Run], list[tuple[datetime, datetime]]]:
    """A pressure sensor on a seat: on for a while at a time, part of a stay.

    Someone awake in the room for at least ``min_stay_minutes`` sits down in
    a ``use_share`` of such stays. While they are there it is on in bursts of
    about ``mean_active_minutes`` (they sit, get up, sit again, lean away),
    adding up to ``p_active_occupied`` of the stay, and it clears
    ``release_seconds`` after the weight goes. Whoever is in the room counts,
    awake together or not, and a pet does not.

    Returns:
        Its runs, and the stays it was used in.
    """
    release = timedelta(seconds=spec.release_seconds)
    share = spec.p_active_occupied
    mean_on = spec.mean_active_minutes
    mean_off = mean_on * (1.0 - share) / share
    min_stay = timedelta(minutes=spec.min_stay_minutes)
    awake = _merge_spans((p.start, p.end) for p in history.presence if p.awake > 0)
    used: list[tuple[datetime, datetime]] = []
    detected: list[tuple[datetime, datetime]] = []
    for a, b in awake:
        if b - a < min_stay or rng.random() >= spec.use_share:
            continue
        used.append((a, b))
        moment = a + timedelta(seconds=rng.uniform(5, 40))
        while moment < b:
            burst = timedelta(minutes=max(0.25, rng.expovariate(1.0 / mean_on)))
            detected.append((moment, min(moment + burst, b)))
            moment += burst + timedelta(minutes=rng.expovariate(1.0 / mean_off))
    runs = _alternating(
        [(a, b + release) for a, b in detected], history.start, history.end
    )
    return runs, used


def _activities(
    spec: ChannelSpec, history: AreaHistory, index: int, entity_id: str
) -> dict[str, list[tuple[datetime, datetime]]]:
    """The activity spans a partial-coverage sensor's truth is written as.

    A pad gives each side's time in bed (``in_bed_left``, ``in_bed_right``)
    and when anyone was lying awake (``in_bed_awake``), the evenings a PIR
    can't see. A hob gives when the cook was in the kitchen (``cooking``)
    and each dinner's whole spell, steps out included (``cooking_spell``). A
    washer or dryer gives when someone was in the room with it
    (``laundry``), which is not when it was running.
    A seat gives the stays it was used in (``on_sofa``, ``in_chair``,
    ``on_toilet``). Anything else with an ``activity`` is tied to one label
    (a desk's ``work``), and nothing else has any.
    """
    if spec.model == MODEL_SEAT:
        used = next(s.used for s in history.sensors if s.entity_id == entity_id)
        assert spec.activity is not None
        return {spec.activity: used}
    if spec.model == MODEL_PAD:
        side = "left" if index == 1 else "right"
        return {
            f"in_bed_{side}": _bed_spans(history, index),
            "in_bed_awake": _labelled_spans(history, household.IN_BED),
        }
    if spec.model == MODEL_APPLIANCE:
        kinds = history.area.appliances
        kind = kinds[index - 1] if index <= len(kinds) else None
        if kind == APPLIANCE_HOB:
            return {
                "cooking": _labelled_spans(history, "cooking"),
                "cooking_spell": _cooking_spells(history),
            }
        if kind in (APPLIANCE_WASHER, APPLIANCE_DRYER):
            return {
                "laundry": _merge_spans(
                    span
                    for label in (
                        household.LOADING,
                        household.TO_DRYER,
                        household.UNLOADING,
                    )
                    for span in _labelled_spans(history, label)
                )
            }
        return {}
    if spec.activity is None:
        return {}
    return {spec.activity: _labelled_spans(history, spec.activity)}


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
        (household.LOADING, 55.0, 85.0)
        if kind == APPLIANCE_WASHER
        else (household.TO_DRYER, 70.0, 100.0)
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
    awake = _merge_spans((p.start, p.end) for p in history.presence if p.awake > 0)
    on: list[tuple[datetime, datetime]] = []
    if kind == APPLIANCE_KETTLE:
        breakfast = _labelled_spans(history, "breakfast")
        for a, b in awake:
            chance = 0.9 if _intersect_spans([(a, b)], breakfast) else 0.3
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
        lit = _intersect_spans(awake, _dark_spans(history))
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
    awake = _merge_spans((p.start, p.end) for p in history.presence if p.awake > 0)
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
    playing = _merge_spans(playing)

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


def _merge_spans(
    spans: Iterable[tuple[datetime, datetime]],
) -> list[tuple[datetime, datetime]]:
    """Sort and join overlapping spans."""
    merged: list[tuple[datetime, datetime]] = []
    for a, b in sorted(spans):
        if merged and a <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], b))
        elif b > a:
            merged.append((a, b))
    return merged


def _episodes(
    history: AreaHistory,
    rng: random.Random,
    *,
    per_day: float,
    minutes: tuple[float, float],
) -> list[tuple[datetime, datetime]]:
    """Random episodes over the window: ``per_day`` on average, each a while long."""
    rate = per_day / 86400.0
    spans = []
    moment = history.start + timedelta(seconds=rng.expovariate(rate))
    while moment < history.end:
        length = timedelta(minutes=rng.uniform(*minutes))
        spans.append((moment, min(moment + length, history.end)))
        moment += length + timedelta(seconds=rng.expovariate(rate))
    return spans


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
    on = _merge_spans(spans)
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
    kept = _intersect_spans(active, _complement(bursts, history.start, history.end))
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
    kept = _intersect_spans(active, _complement(quiet, history.start, history.end))
    return _alternating(kept, history.start, history.end)


def _lock_runs(
    spec: ChannelSpec, history: AreaHistory, rng: random.Random
) -> list[Run]:
    """A front door smart lock: unlocked while the house is up, locked otherwise.

    Unlocked while someone is home and awake in the daytime (07:00-22:30),
    locked overnight and whenever the house empties, and unlocked for half a
    minute or so at every coming and going.
    """
    tz = ZoneInfo(history.time_zone)
    unlocked: list[tuple[datetime, datetime]] = []
    for a, b in household.awake_at_home(history.people):
        day = a.astimezone(tz).date()
        while day <= b.astimezone(tz).date():
            midnight = datetime.combine(day, time(), tzinfo=tz)
            lo = (midnight + timedelta(hours=7)).astimezone(UTC)
            hi = (midnight + timedelta(hours=22.5)).astimezone(UTC)
            if min(b, hi) > max(a, lo):
                unlocked.append((max(a, lo), min(b, hi)))
            day += timedelta(days=1)
    unlocked += [
        (moment, moment + timedelta(seconds=rng.uniform(30, 75)))
        for moment in history.departures
    ]
    return _alternating(unlocked, history.start, history.end)


#: How long a motorised blind takes to open or close.
_BLIND_TRAVEL = timedelta(seconds=20)


def _cover_runs(history: AreaHistory) -> tuple[list[Run], list[str]]:
    """Blinds: their moves (the active runs) and whether open or closed between."""
    assert history.residents is not None
    bedroom = any(p.bedroom == history.area.slug for p in history.residents.people)
    is_open, moves = household.blind_moves(
        history.people,
        history.area.slug,
        bedroom=bedroom,
        start=history.start,
        end=history.end,
        tz=ZoneInfo(history.time_zone),
    )
    runs: list[Run] = []
    states: list[str] = []
    moment = history.start
    for at, opened in moves:
        if opened == is_open or at < moment:
            continue
        if at > moment:
            runs.append(Run(active=False, start=moment, end=at))
            states.append("open" if is_open else "closed")
        finish = min(at + _BLIND_TRAVEL, history.end)
        runs.append(Run(active=True, start=at, end=finish))
        states.append("opening" if opened else "closing")
        moment, is_open = finish, opened
    if moment < history.end:
        runs.append(Run(active=False, start=moment, end=history.end))
        states.append("open" if is_open else "closed")
    return runs, states


def _button_runs(
    spec: ChannelSpec, history: AreaHistory, rng: random.Random
) -> list[Run]:
    """A light switch button, pressed on walking into a dark, unlit room.

    The light is off once the room has been empty for a while
    (``_LIGHT_OFF_AFTER``); walking in after dark then, someone presses the
    switch (most times). Passing through while the light is still on
    needs no press.
    """
    tz = ZoneInfo(history.time_zone)
    presses: list[tuple[datetime, datetime]] = []
    empty_since: datetime | None = None
    for run in history.occupied:
        unlit = empty_since is None or run.start - empty_since >= _LIGHT_OFF_AFTER
        if (
            unlit
            and run.start > history.start
            and household.is_dark(run.start, tz)
            and rng.random() < spec.pulse_probability
        ):
            presses.append((run.start, run.start + timedelta(seconds=1)))
        empty_since = run.end
    return _alternating(presses, history.start, history.end)


#: How long a room stays empty before its light is off again.
_LIGHT_OFF_AFTER = timedelta(minutes=10)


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
        for at, count in household.phone_counts(
            history.residents, history.people, places
        )
    ]


def _pulses_for(spec: ChannelSpec, history: AreaHistory, index: int) -> list[datetime]:
    """The moments a sensor fires as people move, if it does."""
    if spec.pulse_on == PULSE_ENTRY:
        return history.entries
    if spec.pulse_on == PULSE_CROSSING:
        if history.area.entrance:
            # The front door opens for comings and goings; any other door in
            # the entrance (a back door) isn't on the way through.
            return history.departures if index == 1 else []
        return sorted([*history.entries, *history.exits])
    return []


def _accumulate_slots(history: AreaHistory, tz: ZoneInfo) -> None:
    """Fill in per-slot occupied and total seconds for prior seeding.

    Args:
        history: The area history to annotate, with ``occupied`` already set.
        tz: Instance time zone, since slots are local.
    """
    is_occupied = _occupied_at(history.occupied)
    moment = history.start
    seconds = STEP.total_seconds()
    while moment < history.end:
        local = moment.astimezone(tz)
        slot = (local.weekday(), local.hour)
        history.slot_total_seconds[slot] = (
            history.slot_total_seconds.get(slot, 0.0) + seconds
        )
        if is_occupied(moment):
            history.slot_occupied_seconds[slot] = (
                history.slot_occupied_seconds.get(slot, 0.0) + seconds
            )
        moment += STEP


def _generate_sensor(
    entity_id: str,
    channel: str,
    spec: ChannelSpec,
    history: AreaHistory,
    rng: random.Random,
    fault: str | None = None,
    index: int = 1,
    seed: int | str = 0,
) -> SensorHistory:
    """Generate one sensor's history conditioned on the area's occupancy.

    Args:
        entity_id: The sensor's entity id.
        channel: Channel name.
        spec: The channel's behaviour.
        history: The area history, with occupancy already generated.
        rng: Seeded random source.
        fault: A silent sensor stays idle throughout.
        index: 1-based index within the channel (an entrance's first door
            is its front door).
        seed: The run's seed, for the sensors that draw from a stream of
            their own.

    Returns:
        The sensor's generated history, including the correlation actually
        realised, which will differ slightly from the declared one.
    """
    sensor = SensorHistory(entity_id=entity_id, channel=channel, fault=fault)
    head_count = _presence_at(history.presence)
    # A fault draws from its own stream, so faulting one sensor leaves every
    # other sensor's history as it was.
    fault_rng = random.Random(f"fault:{entity_id}:{history.start.isoformat()}")
    if fault == FAULT_DROPOUTS:
        sensor.offline = _episodes(history, fault_rng, per_day=2.0, minutes=(0.5, 10.0))

    if spec.is_numeric:
        model = spec.numeric
        assert model is not None
        if history.residents is not None and spec.model in environment.MODELS:
            sensor.samples = environment.MODELS[spec.model](history, rng)
            return sensor
        if spec.model == MODEL_POWER:
            sensor.samples = _power_samples(spec, history, rng)
            return sensor
        if spec.model == MODEL_WIFI:
            sensor.samples = _wifi_samples(history)
            return sensor
        moment = history.start
        while moment < history.end:
            mean = model.mean(*head_count(moment))
            value = round(rng.gauss(mean, model.sd), model.decimals)
            sensor.samples.append((moment, value))
            moment += SAMPLE_INTERVAL
        return sensor

    def target(moment: datetime) -> float:
        return spec.p_active(*head_count(moment))

    lived_in = history.residents is not None
    if spec.model == MODEL_PIR:
        sensor.runs = _pir_runs(spec, history, rng)
    elif spec.model == MODEL_MMWAVE:
        sensor.runs = _mmwave_runs(spec, history, rng)
    elif spec.model == MODEL_DESK and lived_in:
        # Its own stream: adding a desk to a room leaves the room's other
        # sensors as they were.
        desk_rng = random.Random(f"desk:{seed}:{entity_id}:{history.start.isoformat()}")
        sensor.runs = _desk_runs(spec, history, desk_rng)
    elif spec.model == MODEL_SEAT and lived_in:
        seat_rng = random.Random(f"seat:{seed}:{entity_id}:{history.start.isoformat()}")
        sensor.runs, sensor.used = _seat_runs(spec, history, seat_rng)
    elif spec.model == MODEL_PAD and lived_in:
        pad_rng = random.Random(f"pad:{seed}:{entity_id}:{history.start.isoformat()}")
        sensor.runs = _pad_runs(spec, history, pad_rng, index)
    elif spec.model == MODEL_LOCK and lived_in:
        sensor.runs = _lock_runs(spec, history, rng)
    elif spec.model == MODEL_COVER and lived_in:
        sensor.runs, sensor.states = _cover_runs(history)
    elif spec.model == MODEL_BUTTON and lived_in:
        sensor.runs = _button_runs(spec, history, rng)
    elif spec.model == MODEL_DOOR and lived_in:
        sensor.runs = _door_runs(spec, history, rng, index)
    elif spec.model == MODEL_APPLIANCE and lived_in:
        sensor.runs = _appliance_runs(spec, history, rng, index, seed)
    elif spec.model == MODEL_MEDIA and lived_in:
        sensor.runs, sensor.states = _media_runs(history, rng)
    else:
        sensor.runs = list(
            _walk(history.start, history.end, target, spec.mean_active_minutes, rng)
        )
    if spec.model == MODEL_CHAIN and (pulses := _pulses_for(spec, history, index)):
        front_door = history.area.entrance and spec.pulse_on == PULSE_CROSSING
        sensor.runs = _with_pulses(
            sensor.runs,
            pulses,
            spec.pulse_seconds,
            1.0 if front_door else spec.pulse_probability,
            rng,
            history.start,
            history.end,
        )
    if fault == FAULT_STUCK:
        stuck = _episodes(history, fault_rng, per_day=1 / 3, minutes=(120.0, 480.0))
        active = [(r.start, r.end) for r in sensor.runs if r.active]
        sensor.runs = _alternating([*active, *stuck], history.start, history.end)
        sensor.states = []
    elif fault == FAULT_FLAPPING:
        sensor.runs = _flapping(sensor.runs, history, fault_rng)
        sensor.states = []
    elif fault == FAULT_LOSES_PRESENCE:
        sensor.runs = _loses_presence(sensor.runs, history, fault_rng)
        sensor.states = []
    elif fault == FAULT_TIMER:
        sensor.runs, sensor.states = _switched_on(
            sensor.runs,
            sensor.states,
            _timer_spans(history),
            spec.active_states[0] if spec.active_states else None,
        )
    if fault == FAULT_SILENT:
        # Walked anyway, so the random stream (and every sensor after this
        # one) matches the unfaulted profile.
        sensor.runs = [Run(active=False, start=history.start, end=history.end)]
        sensor.states = []

    # Measured exactly, by intersecting the sensor's active stretches with
    # the occupied ones, so the seeded likelihoods are the true ones.
    active = [run for run in sensor.runs if run.active]
    active_seconds = sum(run.seconds for run in active)
    sensor.occupied_seconds = history.occupied_seconds
    sensor.empty_seconds = history.total_seconds - history.occupied_seconds
    sensor.active_occupied_seconds = _overlap_seconds(active, history.occupied)
    sensor.active_empty_seconds = active_seconds - sensor.active_occupied_seconds
    return sensor


def generate(
    profile: Profile,
    *,
    days: int,
    time_zone: str,
    seed: int | str = 1234,
    end: datetime | None = None,
    start: datetime | None = None,
    household_seed: int | str | None = None,
) -> dict[str, AreaHistory]:
    """Generate history for every area in a profile.

    Args:
        profile: The profile to generate for.
        days: How many days of history to synthesise, ending at ``end``.
        time_zone: Instance time zone, used for routines and prior slots.
        seed: Random seed, so a given profile and seed always produce the
            same history.
        end: End of the window, defaulting to now.
        start: Start of the window, overriding ``days`` (the simulator
            generates forward from now).
        household_seed: Seed for the household's lives, ``seed`` by
            default. The simulation plans one window at a time with a
            fresh ``seed`` each, but passes the same household seed
            throughout, so people carry on across windows instead of
            starting a new life every day.

    Returns:
        Mapping of area slug to its generated history.
    """
    tz = ZoneInfo(time_zone)
    window_end = end or dt_util.utcnow()
    window_start = start or window_end - timedelta(days=days)

    people: dict[str, list[household.Segment]] | None = None
    pet: list[household.Segment] = []
    departures: list[datetime] = []
    if profile.household is not None:
        lives = {
            "start": window_start,
            "end": window_end,
            "time_zone": time_zone,
            "seed": seed if household_seed is None else household_seed,
        }
        people = household.timelines(profile.household, **lives)
        pet = household.pet_timeline(profile.household, **lives)
        departures = household.front_door(people)

    histories: dict[str, AreaHistory] = {}
    for area in profile.areas:
        # Seed per area so adding an area to a profile does not reshuffle the
        # history of the ones before it.
        rng = random.Random(f"{seed}:{area.slug}")
        history = AreaHistory(
            area=area,
            area_name=area.name,
            start=window_start,
            end=window_end,
            time_zone=time_zone,
        )
        if people is not None:
            history.presence = household.area_presence(people, area.slug)
            history.occupied = _merge_presence(history.presence)
            history.entries = household.entries(people, area.slug)
            history.exits = household.exits(people, area.slug)
            history.departures = departures
            history.people = people
            history.residents = profile.household
            history.pet = [s for s in pet if s.place == area.slug]
        else:
            assert area.occupancy is not None  # Profile checks this.
            history.occupied = [
                run
                for run in _walk(
                    window_start,
                    window_end,
                    _occupancy_target(area, tz),
                    area.occupancy.mean_visit_minutes,
                    rng,
                )
                if run.active
            ]
            history.presence = [
                Presence(run.start, run.end, awake=1, asleep=0)
                for run in history.occupied
            ]
        _accumulate_slots(history, tz)

        # States before readings: a room's CO2 needs its window, its light
        # needs its blinds.
        channels = sorted(
            area_entities(area).items(), key=lambda item: CHANNELS[item[0]].is_numeric
        )
        for channel, entities in channels:
            spec = CHANNELS[channel]
            for index, entity in enumerate(entities, start=1):
                history.sensors.append(
                    _generate_sensor(
                        entity,
                        channel,
                        spec,
                        history,
                        rng,
                        area.fault(channel, index),
                        index,
                        seed,
                    )
                )
        if people is not None:
            for channel, entities in area_entities(area).items():
                spec = CHANNELS[channel]
                for index, entity in enumerate(entities, start=1):
                    found = _activities(spec, history, index, entity)
                    for kind, spans in found.items():
                        history.activities.setdefault(kind, spans)

        histories[area.slug] = history
    return histories


def _merge_presence(presence: Sequence[Presence]) -> list[Run]:
    """Occupied runs: presence stretches joined wherever they touch."""
    runs: list[Run] = []
    for item in presence:
        if runs and runs[-1].end >= item.start:
            runs[-1] = Run(
                active=True, start=runs[-1].start, end=max(runs[-1].end, item.end)
            )
        else:
            runs.append(Run(active=True, start=item.start, end=item.end))
    return runs


def run_states(spec: ChannelSpec, sensor: SensorHistory) -> list[str]:
    """The state of each of a sensor's runs, as Home Assistant shows it.

    Args:
        spec: The channel being recorded.
        sensor: Its generated history.

    Returns:
        One state per run: the sensor's own (a blind's ``open`` or
        ``closed``) where it has them, else the channel's first active
        state or its idle state.
    """
    if sensor.states:
        return list(sensor.states)
    return [
        spec.active_states[0] if run.active else spec.idle_state for run in sensor.runs
    ]
