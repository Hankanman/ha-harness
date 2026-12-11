"""Tests for a household with more than one pet."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta

from harness import household
from harness.house.families import COUPLE
from harness.household import DOG, LIVING_KITCHEN, Person

START = datetime(2026, 11, 9, tzinfo=UTC)
WINDOW = {
    "start": START,
    "end": START + timedelta(days=7),
    "time_zone": "Europe/London",
    "seed": 3,
}
DOGS = tuple(
    Person(slug, slug.title(), 5, DOG, LIVING_KITCHEN, phone=False)
    for slug in ("first", "second", "third")
)


def test_every_pet_is_in_the_house_and_none_is_a_person() -> None:
    home = replace(COUPLE, pets=DOGS)

    lives = home.lives(**WINDOW)
    alone = [replace(COUPLE, pets=(dog,)).lives(**WINDOW).pet for dog in DOGS]

    assert set(lives.people) == {p.slug for p in (*COUPLE.people, *COUPLE.visitors)}
    # Each dog lives as it would alone, merged in order of arrival.
    assert sorted(lives.pet, key=repr) == sorted(
        (s for stays in alone for s in stays), key=repr
    )
    assert [s.start for s in lives.pet] == sorted(s.start for s in lives.pet)


def test_a_house_without_pets_has_no_pet_stays() -> None:
    assert household.pet_timeline(replace(COUPLE, pets=()), **WINDOW) == []
