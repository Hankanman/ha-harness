"""One person's plan for a day, by role."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, timedelta
import random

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
from .calendar import DayContext, _g
from .people import (
    BATHROOM,
    DAY_END,
    DAY_START,
    HOME_WORKER,
    INFANT,
    KITCHEN,
    OFFICE_PARENT,
    OWN_ROOM,
    SCHOOL_RUN_PARENT,
    SECONDARY,
    SHIFT_WORKER,
    STUDENT,
    STUDY,
)

# --- One person's plan ----------------------------------------------------


@dataclass(slots=True)
class Out:
    """Time away from home, in local hours of the day."""

    start: float
    end: float
    label: str


@dataclass(slots=True)
class Anchor:
    """A fixed stay at home: dinner, working from home, a bath."""

    start: float
    end: float
    place: str
    label: str


@dataclass(slots=True)
class DayPlan:
    """One person's day before it is filled in."""

    wake: float
    bed: float
    outs: list[Out] = field(default_factory=list)
    anchors: list[Anchor] = field(default_factory=list)


def _family_outs(ctx: DayContext, *, student: bool = False) -> list[Out]:
    """Outings the whole family goes on, for someone who goes on them."""
    outs: list[Out] = []
    if ctx.trip == "leave":
        outs.append(Out(17.5, DAY_END, "weekend away"))
    elif ctx.trip == "away":
        outs.append(Out(DAY_START, DAY_END, "weekend away"))
    elif ctx.trip == "return":
        outs.append(Out(DAY_START, 17.0, "weekend away"))
    if ctx.outing is not None and (not student or ctx.student_joins_outing):
        label = "family day out" if ctx.weekday == 6 else "visiting family"
        outs.append(Out(*ctx.outing, label))
    return outs


def _office_parent(ctx: DayContext, rng: random.Random) -> DayPlan:
    if ctx.weekend:
        plan = DayPlan(wake=7.75 + _g(rng, 20), bed=23.25 + _g(rng, 20))
        if ctx.football:
            plan.outs.append(Out(8.75, 11.6 + _g(rng, 5), "football"))
        if ctx.swimming:
            plan.outs.append(Out(9.25, 10.9 + _g(rng, 5), "swimming"))
        if ctx.date_night:
            plan.outs.append(Out(19.25, 23.0 + _g(rng, 15), "date night"))
    else:
        plan = DayPlan(wake=6.5 + _g(rng, 8), bed=23.0 + _g(rng, 15))
        # Office three days a week; at home with a poorly child instead.
        if ctx.weekday in (0, 1, 3) and not ctx.secondary_sick:
            plan.outs.append(Out(7.5 + _g(rng, 8), 18.2 + _g(rng, 18), "work"))
        else:
            # Working from home: the study, with lunch in the kitchen.
            plan.anchors += [
                Anchor(8.75, 12.5 + _g(rng, 10), STUDY, "work"),
                Anchor(12.5, 13.0 + _g(rng, 5), KITCHEN, "lunch"),
                Anchor(13.0, 17.5 + _g(rng, 15), STUDY, "work"),
            ]
        if ctx.weekday == 1 and rng.random() < 0.6:
            plan.outs.append(Out(19.5, 21.0 + _g(rng, 10), "gym"))
    plan.outs += _family_outs(ctx)
    return plan


def _school_run_parent(ctx: DayContext, rng: random.Random) -> DayPlan:
    if ctx.weekend:
        plan = DayPlan(wake=7.5 + _g(rng, 20), bed=23.0 + _g(rng, 20))
        if ctx.weekday == 5 and ctx.trip is None and rng.random() < 0.8:
            plan.outs.append(Out(12.5, 14.0 + _g(rng, 10), "food shop"))
        if ctx.date_night:
            plan.outs.append(Out(19.25, 23.0, "date night"))
    else:
        plan = DayPlan(wake=6.75 + _g(rng, 8), bed=22.75 + _g(rng, 15))
        works = ctx.weekday in (0, 1, 3)
        if ctx.school and not ctx.infant_sick:
            if works:
                # School run, work, and the pick-up on the way home.
                plan.outs.append(Out(ctx.school_leave, ctx.infant_home, "work"))
            else:
                plan.outs.append(Out(ctx.school_leave, 9.05 + _g(rng, 5), "school run"))
                if ctx.weekday == 4 and rng.random() < 0.6:
                    plan.outs.append(Out(10.0, 11.5 + _g(rng, 10), "errands"))
                plan.outs.append(Out(ctx.collect_leave, ctx.infant_home, "pick-up"))
        elif not ctx.school and works:
            # Holidays: the infant goes to the grandparents on work days.
            plan.outs.append(Out(8.4, 15.6, "work"))
        elif ctx.holiday_outing is not None:
            plan.outs.append(Out(*ctx.holiday_outing, "day out with the kids"))
        if ctx.weekday == 3 and rng.random() < 0.5:
            plan.outs.append(Out(19.5, 21.75 + _g(rng, 10), "evening out"))
    plan.outs += _family_outs(ctx)
    return plan


def _infant(ctx: DayContext, rng: random.Random) -> DayPlan:
    late = ctx.weekday in (4, 5)
    plan = DayPlan(
        wake=(7.25 if ctx.weekend else 7.0) + _g(rng, 10),
        bed=(19.5 if late else 19.0) + _g(rng, 5),
    )
    if ctx.school and not ctx.infant_sick:
        plan.outs.append(Out(ctx.school_leave, ctx.infant_home, "school"))
    elif not ctx.school and not ctx.weekend and ctx.weekday in (0, 1, 3):
        plan.outs.append(Out(8.4, 15.6, "grandparents"))
    elif ctx.holiday_outing is not None:
        plan.outs.append(Out(*ctx.holiday_outing, "day out"))
    if ctx.swimming:
        plan.outs.append(Out(9.25, 10.9, "swimming"))
    if ctx.infant_bath:
        plan.anchors.append(Anchor(plan.bed - 0.55, plan.bed - 0.25, BATHROOM, "bath"))
    plan.anchors.append(Anchor(plan.bed - 0.25, plan.bed, OWN_ROOM, "story"))
    plan.outs += _family_outs(ctx)
    return plan


def _secondary(ctx: DayContext, rng: random.Random) -> DayPlan:
    late = ctx.weekday in (4, 5)
    if ctx.weekend or not ctx.school:
        plan = DayPlan(
            wake=8.5 + _g(rng, 30), bed=(21.5 if late else 21.0) + _g(rng, 10)
        )
    else:
        plan = DayPlan(
            wake=7.0 + _g(rng, 5), bed=(21.5 if late else 21.0) + _g(rng, 10)
        )
    if ctx.school and not ctx.secondary_sick:
        plan.outs.append(Out(ctx.secondary_leave, ctx.secondary_home, "school"))
    if ctx.football:
        plan.outs.append(Out(8.75, 11.6, "football"))
    if ctx.holiday_outing is not None and ctx.secondary_on_holiday_outing:
        plan.outs.append(Out(*ctx.holiday_outing, "day out"))
    elif ctx.secondary_social == "away" or (
        not ctx.school
        and not ctx.weekend
        and ctx.outing is None
        and ctx.trip is None
        and rng.random() < 0.3
    ):
        # Saturdays are decided with the household (a friend might come
        # here instead); holiday weekdays are the child's own.
        plan.outs.append(Out(14.0, 17.5 + _g(rng, 20), "at a friend's"))
    plan.outs += _family_outs(ctx)
    return plan


#: Lectures per weekday in term: ``(first starts, last ends)``.
_LECTURES = {0: (10.0, 15.0), 1: (12.0, 17.0), 3: (9.0, 13.0)}


def _student(ctx: DayContext, rng: random.Random) -> DayPlan:
    plan = DayPlan(wake=10.25 + _g(rng, 35), bed=24.75 + _g(rng, 25))
    if ctx.student_back_from_stay:
        plan.outs.append(Out(DAY_START, 11.5 + _g(rng, 60), "back from a friend's"))
        plan.wake = 11.0
    if ctx.uni and ctx.weekday in _LECTURES:
        first, last = _LECTURES[ctx.weekday]
        leave = first - 0.9 + _g(rng, 8)
        back = last + 0.8 + _g(rng, 15) + (2.0 if rng.random() < 0.3 else 0.0)
        plan.outs.append(Out(leave, back, "uni"))
    elif ctx.uni and ctx.weekday == 2 and rng.random() < 0.4:
        plan.outs.append(Out(11.0, 16.0 + _g(rng, 30), "library"))
    if ctx.student_shift is not None:
        plan.outs.append(Out(*ctx.student_shift, "work"))
    if ctx.student_night_out and not ctx.date_night:
        start = (
            ctx.student_shift[1]
            if ctx.student_shift and ctx.weekday == 4
            else 20.0 + _g(rng, 20)
        )
        end = DAY_END if ctx.student_stays_over else 25.75 + _g(rng, 40)
        plan.outs.append(Out(start, end, "night out"))
    if ctx.student_on_trip or (ctx.outing is not None and ctx.student_joins_outing):
        plan.outs += _family_outs(ctx, student=True)
    # A late snack.
    if rng.random() < 0.5:
        plan.anchors.append(Anchor(23.4, 23.65, KITCHEN, "snack"))
    return plan


#: A nurse's shift, as local hours out of the house (commute included).
_DAY_SHIFT = (6.6, 20.1)
#: A night shift leaves in the evening and is home after the next morning's
#: handover; the household day turns over at 04:00 in between.
_NIGHT_LEAVE = 18.6
_NIGHT_HOME = 8.1


def _rota(seed: int | str, day: date) -> tuple[bool, bool]:
    """The shift worker's rota: ``(day shift today, night shift tonight)``.

    Weeks rotate through day shifts (four of the seven days), nights
    (three in a row) and a quieter week (two day shifts), decided per ISO
    week so every day of a week agrees.
    """
    year, week, _ = day.isocalendar()
    offset = random.Random(f"{seed}:rota").randrange(3)
    kind = ("days", "nights", "quiet")[(week + offset) % 3]
    rng = random.Random(f"{seed}:rota:{year}-{week}")
    weekday = day.weekday()
    if kind == "nights":
        first = rng.randrange(5)
        return False, first <= weekday < first + 3
    shifts = rng.sample(range(7), 4 if kind == "days" else 2)
    return weekday in shifts, False


def _walks(seed: int | str, day: date, weekend: bool) -> list[tuple[float, float]]:
    """The dog's two walks, shared by whoever walks it and the dog."""
    rng = random.Random(f"{seed}:walks:{day.isoformat()}")
    if weekend:
        morning = 8.6 + _g(rng, 15)
        evening = 16.5 + _g(rng, 20)
        return [
            (morning, morning + 0.8 + _g(rng, 8)),
            (evening, evening + 0.6 + _g(rng, 6)),
        ]
    morning = 7.2 + _g(rng, 6)
    evening = 17.7 + _g(rng, 10)
    return [
        (morning, morning + 0.5 + _g(rng, 5)),
        (evening, evening + 0.65 + _g(rng, 6)),
    ]


def _shift_worker(ctx: DayContext, rng: random.Random, seed: int | str) -> DayPlan:
    day_shift, night_tonight = _rota(seed, ctx.day)
    _, night_before = _rota(seed, ctx.day - timedelta(days=1))
    # Never straight from a night onto a day shift (a run ending on Sunday,
    # the next week's rota starting Monday).
    day_shift = day_shift and not night_before
    if day_shift:
        plan = DayPlan(wake=5.85 + _g(rng, 5), bed=22.25 + _g(rng, 15))
        plan.outs.append(
            Out(_DAY_SHIFT[0] + _g(rng, 4), _DAY_SHIFT[1] + _g(rng, 10), "day shift")
        )
    else:
        plan = DayPlan(wake=8.25 + _g(rng, 25), bed=23.25 + _g(rng, 20))
    if night_before:
        # Home after the night, asleep through most of the day.
        home = _NIGHT_HOME + _g(rng, 8)
        plan.outs.append(Out(DAY_START, home, "night shift"))
        until = (14.75 if night_tonight else 13.0) + _g(rng, 20)
        plan.anchors.append(Anchor(home + 0.45, until, OWN_ROOM, DAY_SLEEP))
    elif night_tonight:
        # The first night of a run: a nap in the afternoon beforehand.
        plan.anchors.append(
            Anchor(14.0 + _g(rng, 15), 16.5 + _g(rng, 10), OWN_ROOM, DAY_SLEEP)
        )
    if night_tonight:
        plan.outs.append(Out(_NIGHT_LEAVE + _g(rng, 4), DAY_END, "night shift"))
    elif (
        not day_shift
        and not night_before
        and ctx.weekday in (2, 5)
        and rng.random() < 0.6
    ):
        plan.outs.append(Out(10.5, 12.5 + _g(rng, 15), "gym and errands"))
    if not day_shift and not night_tonight and not night_before:
        plan.outs += _family_outs(ctx)
    return plan


def _home_worker(ctx: DayContext, rng: random.Random, seed: int | str) -> DayPlan:
    walks = [Out(a, b, "dog walk") for a, b in _walks(seed, ctx.day, ctx.weekend)]
    if ctx.weekend:
        plan = DayPlan(wake=8.1 + _g(rng, 15), bed=23.5 + _g(rng, 20))
        if ctx.weekday == 5 and ctx.trip is None and rng.random() < 0.7:
            plan.outs.append(Out(11.0, 12.5 + _g(rng, 15), "food shop"))
    else:
        plan = DayPlan(wake=6.9 + _g(rng, 6), bed=23.25 + _g(rng, 15))
        # Works from home every day: the office, lunch downstairs.
        plan.anchors += [
            Anchor(8.6, 12.5 + _g(rng, 10), STUDY, "work"),
            Anchor(12.5, 13.0 + _g(rng, 5), KITCHEN, "lunch"),
            Anchor(13.0, 17.5 + _g(rng, 15), STUDY, "work"),
        ]
        if ctx.weekday in (1, 3) and rng.random() < 0.6:
            plan.outs.append(Out(19.5, 21.0 + _g(rng, 10), "five-a-side"))
    plan.outs += walks
    plan.outs += _family_outs(ctx)
    return plan


#: An anchor spent asleep: the shift worker's day sleep after a night.
DAY_SLEEP = "day sleep"

_PLANS: dict[str, Callable[..., DayPlan]] = {
    OFFICE_PARENT: _office_parent,
    SCHOOL_RUN_PARENT: _school_run_parent,
    INFANT: _infant,
    SECONDARY: _secondary,
    STUDENT: _student,
    SHIFT_WORKER: _shift_worker,
    HOME_WORKER: _home_worker,
}
#: Plans that also need the seed (for a rota or walks shared across days or
#: with the dog).
_SEEDED_PLANS = frozenset({SHIFT_WORKER, HOME_WORKER})
