"""A utility room: a washer and a dryer that run with nobody in it."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from harness import history, household, houses, score, simulate
from harness.profiles import APPLIANCE_DRYER, APPLIANCE_WASHER, PROFILES, area_entities

START = datetime(2026, 3, 2, tzinfo=UTC)  # a Monday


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
def utility() -> history.AreaHistory:
    return _generate("family-laundry", days=120)["utility"]


def _on(room: history.AreaHistory, entity: str) -> list[tuple[datetime, datetime]]:
    sensor = next(s for s in room.sensors if s.entity_id == entity)
    return [(r.start, r.end) for r in sensor.runs if r.active]


WASHER = "binary_sensor.utility_appliance_1"
DRYER = "binary_sensor.utility_appliance_2"


class TestProfile:
    def test_a_utility_room_with_a_pir_a_washer_and_a_dryer(self) -> None:
        room = PROFILES["family-laundry"].area("utility")
        assert room.appliances == (APPLIANCE_WASHER, APPLIANCE_DRYER)
        entities = area_entities(room)
        assert entities["motion"] == ["binary_sensor.utility_motion_1"]
        assert entities["appliance"] == [WASHER, DRYER]
        assert room.adjacent == ("kitchen",)

    def test_no_other_profile_has_a_utility_room(self) -> None:
        for name, profile in PROFILES.items():
            if name == "family-laundry":
                continue
            assert all(a.slug != "utility" for a in profile.areas), name

    def test_only_the_parents_do_the_washing(self) -> None:
        people = {p.slug: p for p in PROFILES["family-laundry"].household.people}
        assert people["alex"].does_laundry and people["sam"].does_laundry
        assert not any(
            p.does_laundry for slug, p in people.items() if slug not in ("alex", "sam")
        )
        assert not any(p.does_laundry for p in houses.FAMILY.people)


class TestWashingDays:
    def test_there_are_washing_days_on_the_right_days_of_the_week(
        self, utility
    ) -> None:
        visits = utility.activities["laundry"]
        assert len(visits) > 100
        weekdays = {a.weekday() for a, _ in visits}
        assert weekdays <= {0, 2, 4, 5}  # Monday, Wednesday, Friday, Saturday
        assert {0, 2, 4, 5} <= weekdays

    def test_a_visit_is_about_six_minutes(self, utility) -> None:
        for a, b in utility.activities["laundry"]:
            assert timedelta(minutes=4) < b - a < timedelta(minutes=8), (a, b)

    def test_it_is_only_ever_visited_to_do_the_washing(self, utility) -> None:
        occupied = [(r.start, r.end) for r in utility.occupied]
        laundry = utility.activities["laundry"]
        assert _hours(_overlap(occupied, laundry)) == pytest.approx(_hours(occupied))


class TestMachinesRunInAnEmptyRoom:
    @pytest.mark.parametrize(
        ("entity", "low", "high"), [(WASHER, 55, 86), (DRYER, 70, 101)]
    )
    def test_a_cycle_is_the_right_length(self, utility, entity, low, high) -> None:
        on = _on(utility, entity)
        assert len(on) > 30
        for a, b in on:
            assert timedelta(minutes=low) <= b - a <= timedelta(minutes=high), (a, b)

    @pytest.mark.parametrize("entity", [WASHER, DRYER])
    def test_nobody_is_in_the_room_while_it_runs(self, utility, entity) -> None:
        occupied = [(r.start, r.end) for r in utility.occupied]
        on = _on(utility, entity)
        assert _hours(_overlap(on, occupied)) == pytest.approx(0, abs=0.01)

    def test_the_washer_starts_just_after_its_loaded_and_is_done_before_the_next_visit(
        self, utility
    ) -> None:
        visits = utility.activities["laundry"]
        for a, b in _on(utility, WASHER):
            starts = [
                v for v in visits if v[1] <= a and a - v[1] <= timedelta(minutes=2)
            ]
            assert starts, a
            # The next visit after the load comes later than the wash ends.
            later = [v for v in visits if v[0] > a]
            assert not later or later[0][0] > b

    def test_the_dryer_is_done_before_it_is_emptied(self, utility) -> None:
        visits = utility.activities["laundry"]
        for a, b in _on(utility, DRYER):
            later = [v for v in visits if v[0] > a]
            assert not later or later[0][0] > b

    def test_the_machines_are_on_for_hours_with_the_room_empty(self, utility) -> None:
        on = _on(utility, WASHER) + _on(utility, DRYER)
        occupied = [(r.start, r.end) for r in utility.occupied]
        assert _hours(on) > 80
        assert _hours(occupied) < 0.2 * _hours(on)

    def test_the_pir_sees_only_the_visits(self, utility) -> None:
        pir = next(s for s in utility.sensors if s.channel == "motion")
        on = [(r.start, r.end) for r in pir.runs if r.active]
        machines = _on(utility, WASHER) + _on(utility, DRYER)
        # Whatever the PIR saw, it is not on because a machine is.
        occupied = [(r.start, r.end) for r in utility.occupied]
        assert _hours(_overlap(machines, on)) < 0.15 * _hours(on) + 0.5 * _hours(
            occupied
        )
        assert _hours(on) < 0.2 * _hours(machines)


class TestOtherSensorsAreUntouched:
    def test_the_childrens_bedrooms_and_the_loft_are_occupied_as_they_were(
        self,
    ) -> None:
        # The parents' days change with the washing, and the Study, which one
        # of them works in, with them; the children's rooms don't.
        base, laundry = (
            _generate("family", days=30),
            _generate("family-laundry", days=30),
        )
        for slug in ("back_bedroom", "small_bedroom", "loft_room"):
            assert laundry[slug].occupied == base[slug].occupied

    def test_a_household_that_sets_nothing_never_does_the_laundry(self) -> None:
        timeline = household.timelines(
            houses.FAMILY,
            start=START,
            end=START + timedelta(days=30),
            time_zone="UTC",
            seed=1,
        )
        places = {s.place for segments in timeline.values() for s in segments}
        assert household.UTILITY not in places


class TestLaundryTruth:
    def test_the_plan_writes_when_someone_was_in_the_room(self, tmp_path: Path) -> None:
        path = tmp_path / score.TRUTH_FILE
        simulate.plan(
            PROFILES["family-laundry"],
            start=START,
            hours=24 * 7,
            time_zone="UTC",
            seed="s",
            truth=score.TruthLog(path, reset=True),
        )
        truth = score.read_truth(path)
        assert ("Utility Room", "laundry") in truth.activities
        occupied = truth.occupied["Utility Room"]
        for a, b in truth.activities[("Utility Room", "laundry")]:
            assert any(c <= a and b <= d for c, d in occupied)
