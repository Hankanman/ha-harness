"""The bathroom with only a PIR and a door: a shut door is the evidence of someone in."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from harness import history
from harness.profiles import PROFILES, area_entities

START = datetime(2026, 3, 2, tzinfo=UTC)
DAYS = 90
END = START + timedelta(days=DAYS)


def _generate(profile: str) -> dict[str, history.AreaHistory]:
    return history.generate(
        PROFILES[profile], days=DAYS, time_zone="UTC", seed=7, start=START, end=END
    )


def _hours(spans: list[tuple[datetime, datetime]]) -> float:
    return sum((b - a).total_seconds() for a, b in spans) / 3600


def _overlap(
    first: list[tuple[datetime, datetime]], second: list[tuple[datetime, datetime]]
) -> list[tuple[datetime, datetime]]:
    return [
        (max(a, c), min(b, d))
        for a, b in first
        for c, d in second
        if min(b, d) > max(a, c)
    ]


def _runs(room: history.AreaHistory, channel: str, *, active: bool = True):
    sensor = next(s for s in room.sensors if s.channel == channel)
    return [(r.start, r.end) for r in sensor.runs if r.active == active]


@pytest.fixture(scope="module")
def base() -> dict[str, history.AreaHistory]:
    return _generate("family")


@pytest.fixture(scope="module")
def bath() -> dict[str, history.AreaHistory]:
    return _generate("family-bathroom-pir")


class TestProfile:
    def test_the_bathroom_has_a_pir_a_door_and_humidity_but_no_mmwave(self) -> None:
        entities = area_entities(PROFILES["family-bathroom-pir"].area("bathroom"))
        assert sorted(entities) == ["door", "humidity", "motion"]
        assert entities["motion"] == ["binary_sensor.bathroom_motion_1"]
        assert entities["door"] == ["binary_sensor.bathroom_door_1"]
        assert "mmwave" in area_entities(PROFILES["family"].area("bathroom"))

    def test_nothing_else_changes(self) -> None:
        base, bath = PROFILES["family"], PROFILES["family-bathroom-pir"]
        assert [a for a in bath.areas if a.slug != "bathroom"] == [
            a for a in base.areas if a.slug != "bathroom"
        ]
        assert bath.household == base.household


class TestClosedDoorBesideAQuietPir:
    def test_someone_is_often_in_with_the_door_shut_and_the_pir_quiet(
        self, bath
    ) -> None:
        room = bath["bathroom"]
        occupied = [(r.start, r.end) for r in room.occupied]
        door_open = _runs(room, "door")
        shut = _runs(room, "door", active=False)
        quiet = _runs(room, "motion", active=False)
        both = _overlap(_overlap(occupied, shut), quiet)
        assert _hours(both) / _hours(occupied) > 0.4
        long = [(a, b) for a, b in both if b - a >= timedelta(minutes=5)]
        assert len(long) > 100
        assert door_open  # the door is not just stuck shut

    def test_the_door_is_shut_for_most_stays_and_only_while_someone_is_in(
        self, bath
    ) -> None:
        room = bath["bathroom"]
        occupied = [(r.start, r.end) for r in room.occupied]
        shut = _runs(room, "door", active=False)
        in_use = _hours(_overlap(occupied, shut)) / _hours(occupied)
        assert 0.75 < in_use < 0.95
        # A shut door is not left shut in an empty bathroom.
        assert _hours(shut) - _hours(_overlap(occupied, shut)) < 0.02 * _hours(shut)

    def test_the_pir_goes_quiet_for_most_of_the_time_someone_is_in(self, bath) -> None:
        room = bath["bathroom"]
        occupied = [(r.start, r.end) for r in room.occupied]
        quiet = _runs(room, "motion", active=False)
        assert _hours(_overlap(occupied, quiet)) / _hours(occupied) > 0.5

    def test_the_pir_is_the_one_family_has(self, base, bath) -> None:
        # Dropping the mmWave leaves the PIR alone: it is drawn before it.
        assert _runs(bath["bathroom"], "motion") == _runs(base["bathroom"], "motion")


class TestOtherRoomsAreUntouched:
    def test_every_other_room_is_family_byte_for_byte(self, base, bath) -> None:
        for slug, room in base.items():
            if slug == "bathroom":
                continue
            other = bath[slug]
            assert other.occupied == room.occupied
            assert [
                (s.entity_id, s.runs, s.samples, s.states) for s in other.sensors
            ] == [(s.entity_id, s.runs, s.samples, s.states) for s in room.sensors], (
                slug
            )

    def test_the_bathroom_is_occupied_just_as_it_was(self, base, bath) -> None:
        assert bath["bathroom"].occupied == base["bathroom"].occupied
