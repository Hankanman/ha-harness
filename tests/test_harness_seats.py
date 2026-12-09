"""Seat pressure sensors: on in short bursts while someone sits, part of a stay."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from harness import history, score, simulate
from harness.mock_config import DEVICE_MODELS
from harness.plugins.aod import SECTIONS
from harness.profiles import CHANNELS, PROFILES, area_entities

START = datetime(2026, 3, 2, tzinfo=UTC)
SEATS = {
    "living_room": ("sofa", "on_sofa"),
    "bathroom": ("toilet_seat", "on_toilet"),
    "kitchen": ("chair", "in_chair"),
}


def _generate(profile: str, days: int, seed: int = 7) -> dict[str, history.AreaHistory]:
    return history.generate(
        PROFILES[profile],
        days=days,
        time_zone="UTC",
        seed=seed,
        start=START,
        end=START + timedelta(days=days),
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


@pytest.fixture(scope="module")
def rooms() -> dict[str, history.AreaHistory]:
    return _generate("family-seats", days=90)


def _on(room: history.AreaHistory, channel: str) -> list[tuple[datetime, datetime]]:
    sensor = next(s for s in room.sensors if s.channel == channel)
    return [(r.start, r.end) for r in sensor.runs if r.active]


class TestProfile:
    def test_each_room_gets_its_seat_and_nothing_else_does(self) -> None:
        for slug, (channel, _) in SEATS.items():
            entities = area_entities(PROFILES["family-seats"].area(slug))
            assert entities[channel] == [f"binary_sensor.{slug}_{channel}_1"]
            assert channel not in PROFILES["family"].area(slug).channels
        for name in ("family", "couple", "house", "family-pads"):
            for area in PROFILES[name].areas:
                assert not {"sofa", "chair", "toilet_seat"} & set(area.channels)

    def test_registered_for_the_mock_config_and_aod(self) -> None:
        for channel, _ in SEATS.values():
            assert DEVICE_MODELS[channel] == "Seat pressure sensor"
            assert SECTIONS[channel] == "motion_sensors"
            assert CHANNELS[channel].device_class == "occupancy"


@pytest.mark.parametrize(
    ("slug", "channel", "kind", "low", "high"),
    [
        ("living_room", "sofa", "on_sofa", 3.0, 10.0),
        ("bathroom", "toilet_seat", "on_toilet", 1.0, 4.0),
        ("kitchen", "chair", "in_chair", 5.0, 15.0),
    ],
)
class TestBursts:
    def test_it_is_on_in_short_bursts_not_a_hold(
        self, rooms, slug, channel, kind, low, high
    ) -> None:
        on = _on(rooms[slug], channel)
        assert len(on) > 300
        mean = sum((b - a).total_seconds() for a, b in on) / len(on) / 60
        assert low < mean < high

    def test_it_covers_part_of_a_stay_not_all_of_it(
        self, rooms, slug, channel, kind, low, high
    ) -> None:
        room = rooms[slug]
        occupied = [(r.start, r.end) for r in room.occupied]
        covered = _hours(_overlap(_on(room, channel), occupied)) / _hours(occupied)
        assert 0.15 < covered < 0.75
        used = room.activities[kind]
        within = _hours(_overlap(_on(room, channel), used)) / _hours(used)
        assert 0.5 < within < 0.9  # the share of a used stay it is on for

    def test_it_is_only_on_in_stays_it_is_used_in(
        self, rooms, slug, channel, kind, low, high
    ) -> None:
        room = rooms[slug]
        used = room.activities[kind]
        tail = timedelta(seconds=CHANNELS[channel].release_seconds + 1)
        for a, _ in _on(room, channel):
            assert any(c <= a < d + tail for c, d in used), a

    def test_it_is_only_used_in_stays_long_enough_to_sit_through(
        self, rooms, slug, channel, kind, low, high
    ) -> None:
        room = rooms[slug]
        spec = CHANNELS[channel]
        minimum = timedelta(minutes=spec.min_stay_minutes)
        assert room.activities[kind]
        assert all(b - a >= minimum for a, b in room.activities[kind])

    def test_it_is_used_in_about_its_share_of_the_stays_it_could_be(
        self, rooms, slug, channel, kind, low, high
    ) -> None:
        room = rooms[slug]
        spec = CHANNELS[channel]
        awake: list[tuple[datetime, datetime]] = []
        for p in room.presence:
            if p.awake <= 0:
                continue
            if awake and p.start <= awake[-1][1]:
                awake[-1] = (awake[-1][0], max(awake[-1][1], p.end))
            else:
                awake.append((p.start, p.end))
        eligible = [
            s for s in awake if s[1] - s[0] >= timedelta(minutes=spec.min_stay_minutes)
        ]
        share = len(room.activities[kind]) / len(eligible)
        assert abs(share - spec.use_share) < 0.07

    def test_a_used_stay_is_in_occupied_time(
        self, rooms, slug, channel, kind, low, high
    ) -> None:
        room = rooms[slug]
        occupied = [(r.start, r.end) for r in room.occupied]
        assert all(
            any(c <= a and b <= d for c, d in occupied)
            for a, b in room.activities[kind]
        )


class TestOtherSensorsAreUntouched:
    def test_every_other_sensor_and_room_is_family_byte_for_byte(self, rooms) -> None:
        base = _generate("family", days=90)
        seats = {channel for channel, _ in SEATS.values()}
        for slug, room in base.items():
            other = rooms[slug]
            assert other.occupied == room.occupied
            keep = lambda r: sorted(  # noqa: E731
                (s.entity_id, s.runs, s.samples, s.states)
                for s in r.sensors
                if s.channel not in seats
            )
            assert keep(other) == keep(room), slug


class TestSeatTruth:
    def test_the_plan_writes_the_stays_each_seat_was_used_in(
        self, tmp_path: Path
    ) -> None:
        path = tmp_path / score.TRUTH_FILE
        simulate.plan(
            PROFILES["family-seats"],
            start=START,
            hours=24 * 7,
            time_zone="UTC",
            seed="s",
            truth=score.TruthLog(path, reset=True),
        )
        truth = score.read_truth(path)
        kinds = {kind for _, kind in truth.activities}
        assert {"on_sofa", "on_toilet", "in_chair"} <= kinds
        assert truth.activities[("Living Room", "on_sofa")]
