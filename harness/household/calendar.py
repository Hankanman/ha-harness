"""The shared day: terms, holidays, weekends away and what is on."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, timedelta
import random
from typing import NamedTuple

from ..timeline import (  # noqa: F401
    ELSEWHERE,
    IN_BED,
    LOADING,
    OUT,
    SLEEP_BINARY,
    SLEEP_CONFIDENCE,
    TO_DRYER,
    UNLOADING,
    Lives,
    Segment,
)

# School and university calendars, as (month, day) inclusive ranges. These
# are the shape of an English year rather than any one county's dates; they
# only need to put holidays roughly where a real family has them.
_SCHOOL_HOLIDAYS: tuple[tuple[tuple[int, int], tuple[int, int]], ...] = (
    ((10, 23), (10, 31)),  # October half term
    ((12, 20), (1, 3)),  # Christmas
    ((2, 13), (2, 21)),  # February half term
    ((4, 1), (4, 14)),  # Easter
    ((5, 25), (5, 31)),  # May half term
    ((7, 22), (9, 2)),  # Summer
)
_UNI_BREAKS: tuple[tuple[tuple[int, int], tuple[int, int]], ...] = (
    ((12, 13), (1, 11)),
    ((3, 22), (4, 19)),
    ((6, 8), (9, 27)),
)
#: Days that behave like a Sunday whatever the weekday.
_BANK_HOLIDAYS: frozenset[tuple[int, int]] = frozenset({(12, 25), (12, 26), (1, 1)})
#: No weekend away is planned across Christmas.
_NO_TRIPS = ((12, 18), (1, 4))


def _in_ranges(
    day: date, ranges: Iterable[tuple[tuple[int, int], tuple[int, int]]]
) -> bool:
    """Whether a date falls in any of a set of (month, day) ranges.

    A range whose end is before its start wraps over the new year.
    """
    key = (day.month, day.day)
    for first, last in ranges:
        if first <= last:
            if first <= key <= last:
                return True
        elif key >= first or key <= last:
            return True
    return False


# --- The shared day ---------------------------------------------------------


@dataclass(frozen=True, slots=True)
class DayContext:
    """What the household as a whole is doing on one day.

    Everything two or more people do together is decided here, once, so
    they do it at the same time. Times are local hours of ``day``; past 24
    means after midnight.
    """

    day: date
    weekday: int
    weekend: bool
    school: bool
    uni: bool
    bank_holiday: bool
    #: ``"leave"`` (Friday), ``"away"`` (Saturday) or ``"return"`` (Sunday)
    #: on the household's weekend away, else ``None``.
    trip: str | None
    #: Whether the student goes on the weekend away (otherwise they stay).
    student_on_trip: bool
    school_leave: float
    collect_leave: float
    infant_home: float
    secondary_leave: float
    secondary_home: float
    dinner: float
    infant_sick: bool
    secondary_sick: bool
    infant_bath: bool
    #: Saturday morning football: the secondary child and the office parent.
    football: bool
    #: Sunday morning swimming: the infant and the office parent.
    swimming: bool
    #: A family afternoon out (Sunday) or a visit to grandparents (Saturday,
    #: Boxing Day), as ``(leave, back)``; the student comes if ``student_joins``.
    outing: tuple[float, float] | None
    student_joins_outing: bool
    #: A school-holiday day out with the school-run parent and the children.
    holiday_outing: tuple[float, float] | None
    secondary_on_holiday_outing: bool
    #: The parents' evening out, the student babysitting.
    date_night: bool
    #: The student's shift (``(start, end)``), and their night out.
    student_shift: tuple[float, float] | None
    student_night_out: bool
    student_stays_over: bool
    #: The student stayed over somewhere the night before.
    student_back_from_stay: bool
    #: Visits, as ``(arrive, leave)``: the cleaner (Thursday mornings), the
    #: grandparents (some Sunday afternoons), and the children's friends.
    cleaner: tuple[float, float] | None = None
    grandparents: tuple[float, float] | None = None
    #: When the infant's friend goes home (they arrive with the infant).
    infant_friend: float | None = None
    #: The secondary child's Saturday afternoon: ``"away"`` at a friend's,
    #: ``"host"`` with a friend over, or ``None``.
    secondary_social: str | None = None


def _week_trip(seed: int | str, day: date) -> tuple[bool, bool]:
    """Whether the household goes away the weekend of ``day``'s week.

    Returns:
        ``(going, student_comes)``. Decided per ISO week, so Friday,
        Saturday and Sunday agree.
    """
    year, week, _ = day.isocalendar()
    rng = random.Random(f"{seed}:trip:{year}-{week}")
    going = rng.random() < 1 / 6
    student_comes = rng.random() < 0.35
    friday = day - timedelta(days=day.weekday() - 4)
    if _in_ranges(friday, (_NO_TRIPS,)) or _in_ranges(
        friday + timedelta(days=2), (_NO_TRIPS,)
    ):
        going = False
    return going, student_comes


def _student_nights(seed: int | str, day: date) -> tuple[bool, bool]:
    """The student's night out and whether they stay over, for ``day``.

    Split from the rest of the day's draws so the next day can read
    whether they come home in the morning without generating this one.
    """
    rng = random.Random(f"{seed}:nights:{day.isoformat()}")
    chance = {4: 0.45, 5: 0.5}.get(day.weekday(), 0.04)
    out = rng.random() < chance
    stays = out and rng.random() < 0.3
    return out, stays


def _student_shift(
    rng: random.Random, weekday: int, uni: bool
) -> tuple[float, float] | None:
    """The hours of the student's paid shift, if they have one."""
    if weekday == 4 and rng.random() < 0.6:
        return (16.5, 22.25)
    if weekday == 5 and rng.random() < 0.75:
        return (8.75, 17.25)
    if weekday == 6 and rng.random() < 0.25:
        return (9.75, 16.25)
    if not uni and weekday in (1, 3) and rng.random() < 0.6:
        return (9.5, 16.0)
    return None


class _Visitors(NamedTuple):
    """Who comes to the house, or who the secondary pupil sees."""

    cleaner: tuple[float, float] | None
    grandparents: tuple[float, float] | None
    secondary_social: str | None
    infant_friend: float | None


def _visitors(
    seed: int | str,
    day: date,
    *,
    at_home: bool,
    school_day: bool,
    bank_holiday: bool,
) -> _Visitors:
    """Decide the day's visitors, from a stream of their own."""
    weekday = day.weekday()
    # Visitors, decided after everything above so adding them didn't
    # reshuffle the family's own days.
    visits = random.Random(f"{seed}:visits:{day.isoformat()}")
    cleaner = (
        (10.0 + _g(visits, 10), 12.5 + _g(visits, 15))
        if weekday == 3 and not bank_holiday and visits.random() < 0.9
        else None
    )
    grandparents = (
        (12.5 + _g(visits, 15), 16.5 + _g(visits, 30))
        if weekday == 6 and at_home and visits.random() < 0.3
        else None
    )
    secondary_social = None
    if weekday == 5 and at_home:
        roll = visits.random()
        secondary_social = "away" if roll < 0.3 else "host" if roll < 0.55 else None
    # Comes home from school with the infant (arriving at ``infant_home``).
    infant_friend = (
        17.5 + _g(visits, 10)
        if weekday == 4 and school_day and visits.random() < 0.25
        else None
    )
    return _Visitors(cleaner, grandparents, secondary_social, infant_friend)


def day_context(seed: int | str, day: date) -> DayContext:
    """Decide what the household does together on one day."""
    rng = random.Random(f"{seed}:day:{day.isoformat()}")
    weekday = day.weekday()
    bank_holiday = (day.month, day.day) in _BANK_HOLIDAYS
    weekend = weekday >= 5 or bank_holiday
    school = not weekend and not _in_ranges(day, _SCHOOL_HOLIDAYS)
    uni = not weekend and not _in_ranges(day, _UNI_BREAKS)

    going, student_comes = _week_trip(seed, day)
    trip = {4: "leave", 5: "away", 6: "return"}.get(weekday) if going else None
    student_on_trip = trip is not None and student_comes

    infant_sick = school and rng.random() < 0.03
    secondary_sick = school and rng.random() < 0.03

    night_out, stays_over = _student_nights(seed, day)
    _, stayed_before = _student_nights(seed, day - timedelta(days=1))
    if student_on_trip:
        night_out = stays_over = False
    if trip in ("away", "return") and student_comes:
        stayed_before = False

    shift = (
        None if student_on_trip or bank_holiday else _student_shift(rng, weekday, uni)
    )

    outing: tuple[float, float] | None = None
    joins = False
    if trip is None and not bank_holiday:
        if weekday == 6 and rng.random() < 0.35:
            outing = (12.75 + rng.gauss(0, 0.15), 17.5 + rng.gauss(0, 0.3))
        elif weekday == 5 and rng.random() < 0.15:
            outing = (14.5 + rng.gauss(0, 0.15), 18.5 + rng.gauss(0, 0.3))
    elif (day.month, day.day) == (12, 26):
        outing = (11.0, 19.0)
    if outing is not None:
        joins = rng.random() < 0.45 and (
            shift is None or shift[1] < outing[0] or shift[0] > outing[1]
        )

    holiday_outing: tuple[float, float] | None = None
    secondary_goes = False
    if not weekend and not school and weekday in (2, 4) and rng.random() < 0.35:
        holiday_outing = (10.0 + rng.gauss(0, 0.2), 15.5 + rng.gauss(0, 0.3))
        secondary_goes = rng.random() < 0.7

    date_night = (
        weekday == 5
        and trip is None
        and outing is None
        and not night_out
        and rng.random() < 0.2
    )

    visitors = _visitors(
        seed,
        day,
        # Nobody away or out for the day.
        at_home=trip is None and outing is None,
        school_day=school and not infant_sick and trip is None,
        bank_holiday=bank_holiday,
    )

    return DayContext(
        day=day,
        weekday=weekday,
        weekend=weekend,
        school=school,
        uni=uni,
        bank_holiday=bank_holiday,
        trip=trip,
        student_on_trip=student_on_trip,
        school_leave=8.42 + rng.gauss(0, 0.03),
        collect_leave=15.05 + rng.gauss(0, 0.03),
        infant_home=15.58 + rng.gauss(0, 0.05),
        secondary_leave=7.92 + rng.gauss(0, 0.04),
        secondary_home=(17.25 if weekday == 2 else 15.83) + rng.gauss(0, 0.08),
        dinner=(18.0 if weekend else 17.85) + rng.gauss(0, 0.1),
        infant_sick=infant_sick,
        secondary_sick=secondary_sick,
        infant_bath=rng.random() < 0.6,
        # A term-time club: not in the holidays, not on a weekend away.
        football=weekday == 5
        and not bank_holiday
        and not _in_ranges(day, _SCHOOL_HOLIDAYS)
        and trip is None,
        swimming=weekday == 6 and trip is None and rng.random() < 0.8,
        outing=outing,
        student_joins_outing=joins,
        holiday_outing=holiday_outing,
        secondary_on_holiday_outing=secondary_goes,
        date_night=date_night,
        student_shift=shift,
        student_night_out=night_out,
        student_stays_over=stays_over,
        student_back_from_stay=stayed_before,
        cleaner=visitors.cleaner,
        grandparents=visitors.grandparents,
        infant_friend=visitors.infant_friend,
        secondary_social=visitors.secondary_social,
    )


def _g(rng: random.Random, minutes: float) -> float:
    """Gaussian jitter of ``minutes`` standard deviation, in hours."""
    return rng.gauss(0, minutes / 60.0)
