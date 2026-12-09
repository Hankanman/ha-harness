"""A flaky mmWave: stuck on for hours, or losing someone for minutes while they are there."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from harness import history
from harness.profiles import FAULT_LOSES_PRESENCE, FAULT_STUCK, PROFILES

START = datetime(2026, 3, 2, tzinfo=UTC)
DAYS = 60
SENSOR = "binary_sensor.living_room_mmwave_1"


def _generate(profile: str) -> dict[str, history.AreaHistory]:
    return history.generate(
        PROFILES[profile],
        days=DAYS,
        time_zone="UTC",
        seed=11,
        start=START,
        end=START + timedelta(days=DAYS),
    )


def _on(room: history.AreaHistory) -> list[tuple[datetime, datetime]]:
    sensor = next(s for s in room.sensors if s.entity_id == SENSOR)
    return [(r.start, r.end) for r in sensor.runs if r.active]


def _minus(
    first: list[tuple[datetime, datetime]], second: list[tuple[datetime, datetime]]
) -> list[tuple[datetime, datetime]]:
    """The parts of ``first`` that ``second`` does not cover."""
    out = []
    for a, b in first:
        pieces = [(a, b)]
        for c, d in second:
            if d <= a or c >= b:
                continue
            pieces = [
                part
                for lo, hi in pieces
                for part in ((lo, min(hi, c)), (max(lo, d), hi))
                if part[1] > part[0]
            ]
        out += pieces
    return out


def _hours(spans: list[tuple[datetime, datetime]]) -> float:
    return sum((b - a).total_seconds() for a, b in spans) / 3600


def _inside(spans, occupied) -> bool:
    return all(any(c <= a and b <= d for c, d in occupied) for a, b in spans)


@pytest.fixture(scope="module")
def base() -> dict[str, history.AreaHistory]:
    return _generate("family")


@pytest.fixture(scope="module")
def stuck() -> dict[str, history.AreaHistory]:
    return _generate("family-mmwave-stuck")


@pytest.fixture(scope="module")
def drops() -> dict[str, history.AreaHistory]:
    return _generate("family-mmwave-drops")


def _faults(profile: str) -> list[tuple[str, str, int, str]]:
    return [
        (area.slug, fault.channel, fault.index, fault.kind)
        for area in PROFILES[profile].areas
        for fault in area.faults
    ]


class TestProfiles:
    def test_only_the_living_room_mmwave_is_faulted(self) -> None:
        base = _faults("family")
        for name, kind in (
            ("family-mmwave-stuck", FAULT_STUCK),
            ("family-mmwave-drops", FAULT_LOSES_PRESENCE),
        ):
            added = [f for f in _faults(name) if f not in base]
            assert added == [("living_room", "mmwave", 1, kind)]
            assert [f for f in base if f not in _faults(name)] == []


class TestLosesPresence:
    def test_it_only_ever_loses_what_the_sensor_reported(self, base, drops) -> None:
        room = drops["living_room"]
        # Nothing is added: never on in a room it wasn't on in before.
        assert _minus(_on(room), _on(base["living_room"])) == []

    def test_what_it_loses_is_in_occupied_time_in_spells_of_two_to_ten_minutes(
        self, base, drops
    ) -> None:
        room = drops["living_room"]
        lost = _minus(_on(base["living_room"]), _on(room))
        assert len(lost) > 50  # a few a day over 60 days
        occupied = [(r.start, r.end) for r in room.occupied]
        assert _inside(lost, occupied)
        # A spell can be cut short by the sensor having already let go, or by
        # the end of the stay, but never runs past ten minutes.
        assert max((b - a) for a, b in lost) <= timedelta(minutes=10, seconds=1)

    def test_it_loses_a_real_share_but_not_most_of_the_time(self, base, drops) -> None:
        before = _hours(_on(base["living_room"]))
        after = _hours(_on(drops["living_room"]))
        assert 0.02 < (before - after) / before < 0.30

    def test_the_rooms_truth_does_not_change(self, base, drops) -> None:
        assert drops["living_room"].occupied == base["living_room"].occupied


class TestStuck:
    def test_it_only_ever_adds_time(self, base, stuck) -> None:
        room = stuck["living_room"]
        assert _minus(_on(base["living_room"]), _on(room)) == []

    def test_it_sticks_on_for_hours_mostly_in_an_empty_room(self, base, stuck) -> None:
        room = stuck["living_room"]
        extra = _minus(_on(room), _on(base["living_room"]))
        assert len(extra) >= 5
        long = [(a, b) for a, b in extra if b - a >= timedelta(hours=1)]
        assert long, "expected stretches of an hour or more"
        occupied = [(r.start, r.end) for r in room.occupied]
        empty_extra = _hours(_minus(extra, occupied))
        assert empty_extra > 0.5 * _hours(extra)


class TestOtherSensorsAreUntouched:
    @pytest.mark.parametrize("profile", ["family-mmwave-stuck", "family-mmwave-drops"])
    def test_every_other_sensor_and_room_is_as_it_was(self, base, profile) -> None:
        faulted = _generate(profile)
        for slug, room in base.items():
            other = faulted[slug]
            assert other.occupied == room.occupied
            keep = lambda r: sorted(  # noqa: E731
                (s.entity_id, s.runs, s.samples, s.states)
                for s in r.sensors
                if s.entity_id != SENSOR
            )
            assert keep(other) == keep(room), slug
