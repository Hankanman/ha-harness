"""Tests for a household's own day plans, and pets that follow people."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta

from harness.household import (
    DAY_START,
    IN_BED,
    OUT,
    WITH_PETS,
    Anchor,
    DayPlan,
    Household,
    Out,
    Person,
    all_day,
)
from harness.timeline import Segment

START = datetime(2026, 11, 9, tzinfo=UTC)
WINDOW = {
    "start": START,
    "end": START + timedelta(days=7),
    "time_zone": "Europe/London",
    "seed": 5,
}


def _office(ctx, rng, seed) -> DayPlan:
    """Up at seven, out nine to five, in bed with a tablet from eight."""
    return DayPlan(
        wake=7.0,
        bed=23.0,
        outs=[Out(9.0, 17.0, "work")],
        anchors=[Anchor(20.0, 23.0, "bedroom", IN_BED)],
    )


ANNE = Person(
    "anne",
    "Anne",
    40,
    "adult",
    "bedroom",
    plan=_office,
    weights=all_day({"lounge": 3, "kitchen": 1}),
)
DOG = Person(
    "rex",
    "Rex",
    5,
    "dog",
    "bedroom",
    phone=False,
    follows=("anne",),
    weights=all_day({"kitchen": 1, "hallway": 1}),
)
HOME = Household("Anne and Rex", (ANNE,), pets=(DOG,), shut_to_pets=("lounge",))


def _at(timeline: list[Segment], moment: datetime) -> Segment:
    return next(s for s in timeline if s.start <= moment < s.end)


def _every_ten_minutes():
    moment = START + timedelta(hours=DAY_START + 24)
    while moment < START + timedelta(days=6):
        yield moment
        moment += timedelta(minutes=10)


def test_a_persons_own_plan_is_the_whole_of_their_day() -> None:
    anne = HOME.lives(**WINDOW).people["anne"]

    for day in range(1, 6):
        midnight = START + timedelta(days=day)
        assert _at(anne, midnight + timedelta(hours=12)).place == OUT
        evening = _at(anne, midnight + timedelta(hours=21))
        assert (evening.place, evening.label) == ("bedroom", IN_BED)
    # Only their own places, the way between them and the night-time loo.
    rooms = {"bedroom", "lounge", "kitchen", "hallway", "bathroom"}
    assert {s.place for s in anne} <= rooms | {OUT}


def test_a_pet_stays_with_its_person_but_not_in_a_shut_room() -> None:
    lives = HOME.lives(**WINDOW)
    anne = lives.people["anne"]
    together = 0
    for moment in _every_ten_minutes():
        person, dog = _at(anne, moment), _at(lives.pet, moment)
        assert dog.place != "lounge"
        if person.home and person.place not in ("lounge", "hallway"):
            together += dog.place == person.place
            assert dog.asleep == person.asleep
        elif not person.home:
            assert dog.place in ("kitchen", "hallway")
    assert together > 100


def test_a_pet_goes_away_with_its_people() -> None:
    def away(ctx, rng, seed) -> DayPlan:
        return DayPlan(wake=7.0, bed=23.0, outs=[Out(10.0, 16.0, WITH_PETS)])

    lives = replace(HOME, people=(replace(ANNE, plan=away),)).lives(**WINDOW)

    for day in range(1, 6):
        noon = START + timedelta(days=day, hours=12)
        assert _at(lives.pet, noon).place == OUT


def test_with_the_door_open_the_pet_comes_in() -> None:
    lives = replace(HOME, shut_to_pets=()).lives(**WINDOW)

    assert any(s.place == "lounge" for s in lives.pet)
