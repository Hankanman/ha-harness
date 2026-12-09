"""Bed pads: one per side, on while their sleeper is in bed, and what that leaves a PIR."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from harness import history, household, score, simulate
from harness.mock_config import DEVICE_MODELS
from harness.plugins.aod import SECTIONS
from harness.profiles import CHANNELS, PROFILES, area_entities

START = datetime(2026, 3, 2, tzinfo=UTC)
RELEASE = timedelta(seconds=CHANNELS["bed_pad"].release_seconds)


def _generate(profile: str, days: int, seed: int = 7) -> dict[str, history.AreaHistory]:
    return history.generate(
        PROFILES[profile],
        days=days,
        time_zone="UTC",
        seed=seed,
        start=START,
        end=START + timedelta(days=days),
    )


def _on(sensor: history.SensorHistory) -> list[tuple[datetime, datetime]]:
    return [(r.start, r.end) for r in sensor.runs if r.active]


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
def couple() -> history.AreaHistory:
    """The couple's bedroom with a pad each side: nights apart on a rota."""
    return _generate("couple-pads", days=90)["bedroom"]


@pytest.fixture(scope="module")
def family() -> history.AreaHistory:
    return _generate("family-pads", days=90)["bedroom"]


def _pad(room: history.AreaHistory, index: int) -> history.SensorHistory:
    return next(s for s in room.sensors if s.entity_id.endswith(f"bed_pad_{index}"))


class TestProfiles:
    def test_each_side_has_a_pad(self) -> None:
        for name in ("family-pads", "couple-pads"):
            entities = area_entities(PROFILES[name].area("bedroom"))
            assert entities["bed_pad"] == [
                "binary_sensor.bedroom_bed_pad_1",
                "binary_sensor.bedroom_bed_pad_2",
            ]
        assert CHANNELS["bed_pad"].device_class == "occupancy"
        assert SECTIONS["bed_pad"] == "motion_sensors"
        assert DEVICE_MODELS["bed_pad"] == "Bed occupancy pad"

    def test_the_couples_bedroom_has_no_mmwave_so_only_the_pad_sees_a_sleeper(
        self,
    ) -> None:
        entities = area_entities(PROFILES["couple-pads"].area("bedroom"))
        assert "mmwave" not in entities

    def test_nothing_that_existed_gets_a_pad(self) -> None:
        for name in ("family", "couple", "house", "family-desk", "couple-desk"):
            for area in PROFILES[name].areas:
                assert "bed_pad" not in area.channels

    def test_only_the_parents_lie_in_bed_awake(self) -> None:
        people = {p.slug: p for p in PROFILES["family-pads"].household.people}
        assert people["alex"].bed_screen_minutes > 0
        assert people["sam"].bed_screen_minutes > 0
        assert people["leo"].bed_screen_minutes == 0
        assert all(
            p.bed_screen_minutes == 0 for p in PROFILES["family"].household.people
        )


class TestSides:
    def test_sides_follow_the_order_the_household_lists_its_sleepers(self) -> None:
        family = household.FAMILY
        assert household.bed_side(family, "alex", household.PARENTS_BEDROOM) == 1
        assert household.bed_side(family, "sam", household.PARENTS_BEDROOM) == 2
        couple = household.COUPLE
        assert household.bed_side(couple, "priya", household.PARENTS_BEDROOM) == 1
        assert household.bed_side(couple, "tom", household.PARENTS_BEDROOM) == 2

    def test_nobody_else_takes_a_side(self) -> None:
        family = household.FAMILY
        # A child sleeps in their own room; and a child climbing in is not on a pad.
        assert household.bed_side(family, "mia", "small_bedroom") is None
        assert household.bed_side(family, "leo", household.PARENTS_BEDROOM) is None
        assert household.bed_side(family, "alex", "small_bedroom") is None
        infant_in_parents = tuple(
            replace(p, bedroom=household.PARENTS_BEDROOM) if p.slug == "mia" else p
            for p in family.people
        )
        moved = replace(family, people=infant_in_parents)
        assert household.bed_side(moved, "mia", household.PARENTS_BEDROOM) is None
        assert household.bed_side(moved, "sam", household.PARENTS_BEDROOM) == 2

    def test_a_third_sleeper_gets_no_pad(self) -> None:
        extra = replace(household.COUPLE.people[0], slug="extra", name="Extra")
        crowded = replace(household.COUPLE, people=(*household.COUPLE.people, extra))
        assert household.bed_side(crowded, "extra", household.PARENTS_BEDROOM) is None


class TestPadBehaviour:
    @pytest.mark.parametrize("index", [1, 2])
    def test_a_pad_covers_nearly_all_of_its_sleepers_time_in_bed(
        self, couple, index
    ) -> None:
        side = "left" if index == 1 else "right"
        in_bed = couple.activities[f"in_bed_{side}"]
        assert len(in_bed) > 100
        covered = _hours(_overlap(in_bed, _on(_pad(couple, index)))) / _hours(in_bed)
        # Only the odd dropout when they turn over.
        assert 0.96 < covered < 1.0

    @pytest.mark.parametrize("index", [1, 2])
    def test_a_pad_is_on_only_while_its_sleeper_is_in_bed(self, couple, index) -> None:
        side = "left" if index == 1 else "right"
        in_bed = couple.activities[f"in_bed_{side}"]
        for x, y in _on(_pad(couple, index)):
            assert any(a <= x and y <= b + RELEASE for a, b in in_bed), (x, y)

    def test_a_lone_sleeper_leaves_the_other_pad_off(self, couple) -> None:
        left, right = (couple.activities[f"in_bed_{s}"] for s in ("left", "right"))
        both = _overlap(left, right)
        left_only = [
            (a, b) for a, b in left if not any(c < b and d > a for c, d in both)
        ]
        assert _hours(left_only) > 20  # Priya's nights on, Tom's nights alone, and back
        # While only the left side is in bed, the right pad is off apart from tails.
        stray = _hours(_overlap(left_only, _on(_pad(couple, 2))))
        assert stray < 1.0

    def test_both_pads_are_on_when_both_are_in_bed(self, couple) -> None:
        left, right = (couple.activities[f"in_bed_{s}"] for s in ("left", "right"))
        both = _overlap(left, right)
        assert _hours(both) > 500
        for index in (1, 2):
            assert (
                _hours(_overlap(both, _on(_pad(couple, index)))) / _hours(both) > 0.95
            )

    def test_the_second_pad_has_its_own_dropouts(self, couple) -> None:
        # Independent streams, so the two sides don't blink together.
        assert _on(_pad(couple, 1)) != _on(_pad(couple, 2))


class TestWhatThePadSeesThatThePirDoesNot:
    def test_a_pir_is_quiet_while_someone_lies_awake_in_bed(self, couple) -> None:
        awake = couple.activities["in_bed_awake"]
        assert len(awake) > 100
        pir = next(s for s in couple.sensors if s.channel == "motion")
        # The walk in sets it off once; lying there with a tablet doesn't.
        assert _hours(_overlap(awake, _on(pir))) / _hours(awake) < 0.2

    def test_the_pad_sees_all_of_it(self, couple) -> None:
        awake = couple.activities["in_bed_awake"]
        on = _on(_pad(couple, 1)) + _on(_pad(couple, 2))
        on.sort()
        assert _hours(_overlap(awake, on)) / _hours(awake) > 0.95

    def test_in_bed_awake_is_a_minute_or_more_not_the_old_fifteen(self, family) -> None:
        awake = family.activities["in_bed_awake"]
        mean = _hours(awake) / len(awake) * 60
        assert 35 < mean < 80  # the parents lie awake for about 45 minutes

    def test_the_mmwave_sees_it_too(self, family) -> None:
        awake = family.activities["in_bed_awake"]
        mm = next(s for s in family.sensors if s.channel == "mmwave")
        assert _hours(_overlap(awake, _on(mm))) / _hours(awake) > 0.99


class TestOtherSensorsAreUntouched:
    def test_the_bedrooms_other_sensors_are_as_they_were_without_the_pads(self) -> None:
        # Same household either way (nobody lies awake longer), so the only
        # difference is the pads, which draw their own streams.
        no_screen = replace(
            PROFILES["couple-pads"],
            household=household.COUPLE,
        )
        pads = history.generate(
            no_screen,
            days=30,
            time_zone="UTC",
            seed=3,
            start=START,
            end=START + timedelta(days=30),
        )["bedroom"]
        plain = _generate("couple", days=30, seed=3)["bedroom"]
        keep = lambda room: [  # noqa: E731
            (s.entity_id, s.runs, s.samples, s.states)
            for s in room.sensors
            if s.channel != "bed_pad"
        ]
        assert keep(pads) == keep(plain)

    def test_a_household_that_sets_nothing_draws_what_it_always_did(self) -> None:
        person = household.COUPLE.people[1]
        assert person.bed_screen_minutes == 0.0
        timeline = household.timelines(
            household.COUPLE,
            start=START,
            end=START + timedelta(days=14),
            time_zone="UTC",
            seed=1,
        )
        labels = {s.label for segments in timeline.values() for s in segments}
        assert "winding down" in labels
        assert household.IN_BED not in labels


class TestBedTruth:
    def test_the_plan_writes_each_sides_time_in_bed_and_the_awake_evenings(
        self, tmp_path: Path
    ) -> None:
        path = tmp_path / score.TRUTH_FILE
        simulate.plan(
            PROFILES["couple-pads"],
            start=START,
            hours=72,
            time_zone="UTC",
            seed="s",
            truth=score.TruthLog(path, reset=True),
        )
        truth = score.read_truth(path)
        kinds = {kind for area, kind in truth.activities if area == "Bedroom"}
        assert kinds == {"in_bed_left", "in_bed_right", "in_bed_awake"}
        # Lying awake is part of being in bed, on one side or the other.
        in_bed = sorted(
            [
                *truth.activities[("Bedroom", "in_bed_left")],
                *truth.activities[("Bedroom", "in_bed_right")],
            ]
        )
        for a, b in truth.activities[("Bedroom", "in_bed_awake")]:
            assert any(c <= a and b <= d for c, d in in_bed)
        # And the room was occupied through it.
        occupied = truth.occupied["Bedroom"]
        for a, b in truth.activities[("Bedroom", "in_bed_left")]:
            assert any(c <= a and b <= d for c, d in occupied)
