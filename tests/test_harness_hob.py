"""A hob that flickers while the cook moves in and out of the kitchen."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from itertools import pairwise
from pathlib import Path

from helpers import generate, hours, on, overlap
import pytest

from harness import history, household, score, simulate
from harness.house import families as houses
from harness.profiles import APPLIANCE_HOB, PROFILES, area_entities

START = datetime(2026, 3, 2, tzinfo=UTC)
HOB = "binary_sensor.kitchen_appliance_4"


@pytest.fixture(scope="module")
def kitchen() -> history.AreaHistory:
    return generate(START, "family-hob", days=90)["kitchen"]


def _hob_on(room: history.AreaHistory) -> list[tuple[datetime, datetime]]:
    sensor = next(s for s in room.sensors if s.entity_id == HOB)
    return on(sensor)


def _steps(room: history.AreaHistory) -> list[tuple[datetime, datetime]]:
    """The gaps between a dinner's chunks of cooking."""
    cooking = room.activities["cooking"]
    return [
        (a[1], b[0])
        for a, b in pairwise(cooking)
        if b[0] - a[1] < timedelta(minutes=15)
    ]


class TestProfile:
    def test_the_hob_is_a_fourth_appliance_in_the_kitchen(self) -> None:
        kitchen = PROFILES["family-hob"].area("kitchen")
        assert kitchen.appliances[-1] == APPLIANCE_HOB
        assert area_entities(kitchen)["appliance"][3] == HOB
        assert PROFILES["family"].area("kitchen").appliances[-1] != APPLIANCE_HOB

    def test_only_the_cooks_step_out(self) -> None:
        people = {p.slug: p for p in PROFILES["family-hob"].household.people}
        assert people["alex"].steps_out_cooking and people["sam"].steps_out_cooking
        assert not any(
            p.steps_out_cooking
            for slug, p in people.items()
            if slug not in ("alex", "sam")
        )
        assert not any(p.steps_out_cooking for p in houses.FAMILY.people)


class TestCookingStepsOut:
    def test_a_cook_steps_out_once_or_twice_for_five_to_nine_minutes(
        self, kitchen
    ) -> None:
        spells = kitchen.activities["cooking_spell"]
        assert len(spells) > 60
        steps = _steps(kitchen)
        assert len(steps) >= len(spells)  # at least one per spell
        assert len(steps) <= 2 * len(spells)
        lengths = [(b - a) for a, b in steps]
        assert min(lengths) >= timedelta(minutes=4)
        assert max(lengths) <= timedelta(minutes=10)

    def test_the_kitchen_is_mostly_empty_while_they_are_out(self, kitchen) -> None:
        # Not always: the other parent or a child is sometimes in it.
        occupied = [(r.start, r.end) for r in kitchen.occupied]
        steps = _steps(kitchen)
        in_steps = hours(overlap(steps, occupied)) / hours(steps)
        cooking = kitchen.activities["cooking"]
        in_cooking = hours(overlap(cooking, occupied)) / hours(cooking)
        assert in_cooking > 0.99
        assert in_steps < 0.4

    def test_a_household_that_sets_nothing_never_steps_out(self) -> None:
        timeline = household.timelines(
            houses.FAMILY,
            start=START,
            end=START + timedelta(days=30),
            time_zone="UTC",
            seed=1,
        )
        labels = {s.label for segments in timeline.values() for s in segments}
        assert "cooking" in labels
        assert household.STEPPED_AWAY not in labels

    def test_the_children_and_the_study_are_as_they_were(self) -> None:
        base, hob = (
            generate(START, "family", days=30),
            generate(START, "family-hob", days=30),
        )
        for slug in ("back_bedroom", "study"):
            assert hob[slug].occupied == base[slug].occupied
            assert [(s.entity_id, s.runs) for s in hob[slug].sensors] == [
                (s.entity_id, s.runs) for s in base[slug].sensors
            ]


class TestHobFlicker:
    def test_it_is_only_ever_on_inside_a_cooking_spell(self, kitchen) -> None:
        spells = kitchen.activities["cooking_spell"]
        for a, b in _hob_on(kitchen):
            assert any(c <= a and b <= d for c, d in spells), (a, b)

    def test_it_cycles_every_minute_or_so_not_a_clean_hold(self, kitchen) -> None:
        on = _hob_on(kitchen)
        spells = kitchen.activities["cooking_spell"]
        inside = [r for r in on if any(c <= r[0] < d for c, d in spells)]
        # Dozens of on-runs per 40 minute dinner.
        assert len(inside) / len(spells) > 15
        runs = [b - a for a, b in inside]
        # Most are a real burn of twenty seconds to two minutes (the last of
        # a spell is cut short by its end).
        full = [r for r in runs if timedelta(seconds=20) <= r <= timedelta(seconds=121)]
        assert len(full) / len(runs) > 0.95
        gaps = [
            b[0] - a[1]
            for a, b in pairwise(inside)
            if b[0] - a[1] < timedelta(minutes=5)
        ]
        assert timedelta(seconds=10) <= min(gaps)
        assert max(gaps) <= timedelta(seconds=61)

    def test_it_stays_on_through_the_steps_out_in_an_empty_kitchen(
        self, kitchen
    ) -> None:
        steps = _steps(kitchen)
        # The element is on for the share of the time it cycles on (60-70%).
        share = hours(overlap(_hob_on(kitchen), steps)) / hours(steps)
        assert 0.5 < share < 0.85

    def test_it_has_thousands_of_short_runs_not_a_few_long_ones(self, kitchen) -> None:
        # A hold would be one run per dinner; a cycle is dozens.
        on = _hob_on(kitchen)
        assert len(on) > 100 * 4


class TestCookingTruth:
    def test_the_plan_writes_the_cooks_time_and_the_whole_spell(
        self, tmp_path: Path
    ) -> None:
        path = tmp_path / score.TRUTH_FILE
        simulate.plan(
            PROFILES["family-hob"],
            start=START,
            hours=24 * 7,
            time_zone="UTC",
            seed="s",
            truth=score.TruthLog(path, reset=True),
        )
        truth = score.read_truth(path)
        kinds = {kind for area, kind in truth.activities if area == "Kitchen"}
        assert kinds == {"cooking", "cooking_spell"}
        cooking = truth.activities[("Kitchen", "cooking")]
        for a, b in truth.activities[("Kitchen", "cooking_spell")]:
            assert any(c >= a and d <= b for c, d in cooking)
