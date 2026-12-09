"""The couple's Office with no PIR: a desk beside one room-wide mmWave."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from harness import history
from harness.profiles import CHANNELS, PROFILES, area_entities

START = datetime(2026, 3, 2, tzinfo=UTC)


def _office(profile: str, days: int = 120, seed: int = 7) -> history.AreaHistory:
    return history.generate(
        PROFILES[profile],
        days=days,
        time_zone="UTC",
        seed=seed,
        start=START,
        end=START + timedelta(days=days),
    )["office"]


def _on(room: history.AreaHistory, prefix: str) -> list[tuple[datetime, datetime]]:
    return [
        (r.start, r.end)
        for s in room.sensors
        if s.channel.startswith(prefix)
        for r in s.runs
        if r.active
    ]


def _desk_share(room: history.AreaHistory) -> float:
    onsets = [a for a, _ in _on(room, "mmwave")]
    desk = _on(room, "desk")
    on_at_onset = sum(
        any(a <= m + timedelta(seconds=30) < b for a, b in desk) for m in onsets
    )
    return on_at_onset / len(onsets)


@pytest.fixture(scope="module")
def plain() -> history.AreaHistory:
    return _office("couple-desk-nopir")


@pytest.fixture(scope="module")
def steady() -> history.AreaHistory:
    return _office("couple-desk-nopir-steady")


class TestProfiles:
    def test_the_office_has_no_pir_so_no_channel_holds_a_pir_shape(self) -> None:
        for name in ("couple-desk-nopir", "couple-desk-nopir-steady"):
            office = PROFILES[name].area("office")
            assert "motion" not in office.channels
            assert office.devices == ()
            assert office.channels["desk"] == 1

    def test_entities(self) -> None:
        plain = area_entities(PROFILES["couple-desk-nopir"].area("office"))
        steady = area_entities(PROFILES["couple-desk-nopir-steady"].area("office"))
        assert plain["mmwave"] == ["binary_sensor.office_mmwave_1"]
        assert steady["mmwave_steady"] == ["binary_sensor.office_mmwave_steady_1"]
        assert plain["desk"] == steady["desk"] == ["binary_sensor.office_desk_1"]

    def test_the_steady_mmwave_is_the_ordinary_one_without_phantoms(self) -> None:
        ordinary, steady = CHANNELS["mmwave"], CHANNELS["mmwave_steady"]
        assert steady.phantoms_per_hour == 0.0 < ordinary.phantoms_per_hour
        assert steady.model == ordinary.model
        assert steady.release_seconds == ordinary.release_seconds
        assert steady.sleeper_dropouts_per_hour == ordinary.sleeper_dropouts_per_hour

    def test_everything_else_is_couple_desks(self) -> None:
        base = PROFILES["couple-desk"]
        for name in ("couple-desk-nopir", "couple-desk-nopir-steady"):
            other = PROFILES[name]
            assert [a for a in other.areas if a.slug != "office"] == [
                a for a in base.areas if a.slug != "office"
            ]
            assert other.household == base.household


class TestWhatTheDeskIsBesideTheMmwave:
    def test_a_phantom_laden_mmwave_leaves_the_desk_a_sliver_of_its_onsets(
        self, plain
    ) -> None:
        # Phantoms in the empty room dominate: the desk is a small share.
        assert _desk_share(plain) < 0.3

    def test_without_phantoms_the_desk_is_on_at_about_half_the_onsets(
        self, steady
    ) -> None:
        assert 0.40 < _desk_share(steady) < 0.80

    def test_with_phantoms_gone_the_mmwave_still_covers_every_work_stay(
        self, steady
    ) -> None:
        stays = steady.activities["work"]
        assert len(stays) > 100
        mm = _on(steady, "mmwave")
        covered = sum(
            any(a <= s < b + timedelta(minutes=5) for a, b in mm) for s, _ in stays
        )
        assert covered / len(stays) > 0.95

    def test_without_phantoms_only_the_dog_sets_it_off_in_a_room_nobody_is_in(
        self, steady
    ) -> None:
        # Nothing but a pet can trip it in an empty room: Biscuit is a big
        # enough target that the mmWave sees some of his stays, and the room
        # is unoccupied by people for them.
        occupied = [(r.start, r.end) for r in steady.occupied]
        tail = timedelta(seconds=CHANNELS["mmwave_steady"].release_seconds + 1)
        pet = [(s.start, s.end) for s in steady.pet]
        assert pet, "the couple's dog should visit the Office"
        stray = [
            (a, b)
            for a, b in _on(steady, "mmwave")
            if not any(c <= a < d + tail for c, d in occupied)
        ]
        assert stray, "the dog is seen now and then"
        assert all(any(c <= a < d + tail for c, d in pet) for a, _ in stray)
