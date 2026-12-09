"""A partial-coverage sensor: a PC in use at a desk (#798), and the truth about it."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta
import json
from pathlib import Path

import pytest

from harness import history, score, simulate
from harness.mock_config import DEVICE_MODELS
from harness.plugins.aod import SECTIONS
from harness.profiles import CHANNELS, PROFILES, area_entities

#: A Monday, so weekdays and weekends are easy to tell apart.
START = datetime(2026, 3, 2, tzinfo=UTC)
#: How long after someone leaves the desk it clears (``CHANNELS["desk"]``).
RELEASE = timedelta(seconds=CHANNELS["desk"].release_seconds)


def _generate(profile: str, days: int, seed: int = 7) -> dict[str, history.AreaHistory]:
    return history.generate(
        PROFILES[profile],
        days=days,
        time_zone="UTC",
        seed=seed,
        start=START,
        end=START + timedelta(days=days),
    )


def _sensors(area: history.AreaHistory, *, skip: str | None = None) -> list[tuple]:
    return [
        (s.entity_id, s.runs, s.samples, s.states)
        for s in area.sensors
        if s.channel != skip
    ]


@pytest.fixture(scope="module")
def office() -> history.AreaHistory:
    """The couple's Office with a desk: Tom works there every weekday."""
    return _generate("couple-desk", days=120)["office"]


def _desk_on_spans(area: history.AreaHistory) -> list[tuple[datetime, datetime]]:
    desk = next(s for s in area.sensors if s.channel == "desk")
    return [(r.start, r.end) for r in desk.runs if r.active]


def _at_a(span: tuple[datetime, datetime], on: list[tuple[datetime, datetime]]) -> list:
    """The parts of ``on`` inside ``span``."""
    a, b = span
    return [(max(x, a), min(y, b)) for x, y in on if x < b and y > a]


class TestProfiles:
    def test_the_desk_is_a_presence_channel_in_the_study(self) -> None:
        entities = area_entities(PROFILES["family-desk"].area("study"))
        assert entities["desk"] == ["binary_sensor.study_desk_1"]
        assert entities["mmwave"] == ["binary_sensor.study_mmwave_1"]
        assert entities["motion"] == ["binary_sensor.study_motion_1"]
        assert "mmwave_slow" not in entities  # the 30 s one, not the family's slow one
        spec = CHANNELS["desk"]
        assert spec.device_class == "occupancy"
        assert SECTIONS["desk"] == "motion_sensors"
        assert DEVICE_MODELS["desk"] == "PC in use"

    def test_the_variant_without_a_pir_is_a_desk_and_one_room_wide_sensor(self) -> None:
        entities = area_entities(PROFILES["family-desk-nopir"].area("study"))
        assert "motion" not in entities
        assert entities["mmwave"] == ["binary_sensor.study_mmwave_1"]
        assert entities["desk"] == ["binary_sensor.study_desk_1"]

    def test_the_couples_office_gets_a_desk_too(self) -> None:
        entities = area_entities(PROFILES["couple-desk"].area("office"))
        assert entities["desk"] == ["binary_sensor.office_desk_1"]
        assert "mmwave" in entities
        assert "motion" in entities

    def test_the_existing_profiles_have_no_desk(self) -> None:
        for name in ("family", "couple", "house"):
            for area in PROFILES[name].areas:
                assert "desk" not in area.channels


class TestDeskBehaviour:
    def test_it_is_on_only_while_working_there(self, office) -> None:
        stays = office.activities["work"]
        assert len(stays) > 100
        for x, y in _desk_on_spans(office):
            # Inside a work stay, or the two minutes after it a lock screen takes.
            assert any(a <= x and y <= b + RELEASE for a, b in stays), (x, y)

    def test_it_is_off_all_weekend(self, office) -> None:
        for x, _ in _desk_on_spans(office):
            assert x.weekday() < 5

    def test_it_is_on_at_about_72_percent_of_starts(self, office) -> None:
        stays = office.activities["work"]
        on = _desk_on_spans(office)
        caught = sum(
            1
            for a, _ in stays
            if any(
                x <= a + timedelta(minutes=5) < y or a <= x <= a + timedelta(minutes=5)
                for x, y in on
            )
        )
        # 150-odd stays: a standard deviation of about 4 points.
        assert caught / len(stays) == pytest.approx(0.72, abs=0.12)

    def test_a_missed_start_stays_off_for_at_least_five_minutes(self, office) -> None:
        on = _desk_on_spans(office)
        delays = []
        for a, b in office.activities["work"]:
            first = min(
                (x for x, _ in on if a - timedelta(seconds=1) <= x < b), default=None
            )
            if first is not None:
                delays.append(first - a)
        caught = timedelta(seconds=history.DESK_ONSET_LAG_SECONDS + 1)
        missed = [d for d in delays if d > caught]
        assert len(missed) > 20  # about 28% of 150-odd stays: the check isn't vacuous
        # Nothing falls between "caught the start" and "five minutes in".
        assert min(missed) >= history.DESK_MISSED_MIN

    def test_it_goes_off_while_the_person_is_still_there(self, office) -> None:
        # The point of the sensor: gaps inside a stay, while the room is occupied.
        on = _desk_on_spans(office)
        occupied = [(r.start, r.end) for r in office.occupied]
        per_stay = [len(_at_a(span, on)) for span in office.activities["work"]]
        assert sorted(per_stay)[len(per_stay) // 2] >= 3  # the median stay has several
        share = sum(
            (y - x).total_seconds()
            for span in office.activities["work"]
            for x, y in _at_a(span, on)
        ) / sum((b - a).total_seconds() for a, b in office.activities["work"])
        assert 0.6 < share < 0.85
        # Those gaps are inside occupied time.
        gaps_inside = sum(
            1
            for a, b in office.activities["work"]
            if any(o_a <= a and b <= o_b for o_a, o_b in occupied)
        )
        assert gaps_inside > 0

    def test_without_a_household_there_is_no_work_to_tie_it_to(self) -> None:
        # No household, no "work" label: it falls back to an ordinary chain
        # rather than crashing or inventing stays.
        single = PROFILES["single"]
        area = single.areas[0]
        profile = replace(
            single,
            areas=(
                replace(area, channels={**area.channels, "desk": 1}),
                *single.areas[1:],
            ),
        )
        generated = history.generate(
            profile,
            days=2,
            time_zone="UTC",
            seed=3,
            start=START,
            end=START + timedelta(days=2),
        )[area.slug]
        assert any(s.channel == "desk" for s in generated.sensors)
        assert generated.activities == {}


class TestOtherSensorsAreUntouched:
    def test_every_other_room_is_the_familys_byte_for_byte(self) -> None:
        plain = _generate("family", days=30)
        desk = _generate("family-desk", days=30)
        for slug in plain:
            if slug == "study":
                continue
            assert _sensors(plain[slug]) == _sensors(desk[slug]), slug

    def test_adding_a_desk_leaves_the_rooms_other_sensors_as_they_were(self) -> None:
        # Its own random stream: the Office's other sensors match the couple's.
        plain = _generate("couple", days=30)["office"]
        desk = _generate("couple-desk", days=30)["office"]
        assert _sensors(plain) == _sensors(desk, skip="desk")

    def test_the_same_seed_gives_the_same_desk_and_another_gives_another(self) -> None:
        a = _desk_on_spans(_generate("couple-desk", days=14, seed=1)["office"])
        b = _desk_on_spans(_generate("couple-desk", days=14, seed=1)["office"])
        c = _desk_on_spans(_generate("couple-desk", days=14, seed=2)["office"])
        assert a == b
        assert a != c


def _at(minutes: int) -> datetime:
    return datetime(2026, 1, 1, tzinfo=UTC) + timedelta(minutes=minutes)


def _span(a: int, b: int) -> tuple[datetime, datetime]:
    return (_at(a), _at(b))


class TestActivityTruth:
    def test_an_activity_is_written_nested_and_read_back(self, tmp_path: Path) -> None:
        path = tmp_path / score.TRUTH_FILE
        log = score.TruthLog(path, reset=True)
        log.window(_at(0), _at(100))
        log("Study", _at(5), _at(60))
        log.activity("Study", "work", _at(10), _at(40))

        truth = score.read_truth(path)
        assert truth.activities == {("Study", "work"): [_span(10, 40)]}
        assert truth.occupied == {"Study": [_span(5, 60)]}  # not mistaken for occupancy

        record = json.loads(path.read_text().splitlines()[-1])
        # Neither key at the top: a reader from before activities can't take it
        # for occupancy.
        assert "area" not in record
        assert "span" not in record

    def test_a_gap_takes_activities_away_as_it_does_occupancy(
        self, tmp_path: Path
    ) -> None:
        path = tmp_path / score.TRUTH_FILE
        log = score.TruthLog(path, reset=True)
        log.window(_at(0), _at(100))
        log.activity("Study", "work", _at(10), _at(80))
        log.gap(_at(50), _at(10_000))

        assert score.read_truth(path).activities[("Study", "work")] == [_span(10, 50)]

    def test_a_record_it_does_not_know_is_skipped(self, tmp_path: Path) -> None:
        path = tmp_path / score.TRUTH_FILE
        log = score.TruthLog(path, reset=True)
        log.window(_at(0), _at(100))
        log("Study", _at(5), _at(60))
        with path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps({"from_the_future": {"x": 1}}) + "\n")
            handle.write(
                json.dumps({"span": [_at(1).isoformat(), _at(2).isoformat()]}) + "\n"
            )

        truth = score.read_truth(path)
        assert truth.occupied == {"Study": [_span(5, 60)]}
        assert truth.covered == [_span(0, 100)]

    def test_a_truth_without_activities_reads_as_before(self, tmp_path: Path) -> None:
        path = tmp_path / score.TRUTH_FILE
        log = score.TruthLog(path, reset=True)
        log.window(_at(0), _at(10))
        log("Den", _at(1), _at(2))
        assert score.read_truth(path).activities == {}

    def test_the_plan_writes_the_work_stays_for_the_area_with_a_desk(
        self, tmp_path: Path
    ) -> None:
        path = tmp_path / score.TRUTH_FILE
        simulate.plan(
            PROFILES["couple-desk"],
            start=START,
            hours=48,
            time_zone="UTC",
            seed="s",
            truth=score.TruthLog(path, reset=True),
        )
        truth = score.read_truth(path)
        stays = truth.activities[("Office", "work")]
        assert len(stays) >= 3  # two a weekday
        # Someone doing it was in the room.
        occupied = truth.occupied["Office"]
        for a, b in stays:
            assert any(o_a <= a and b <= o_b for o_a, o_b in occupied)

    def test_a_profile_without_a_desk_writes_no_activities(
        self, tmp_path: Path
    ) -> None:
        path = tmp_path / score.TRUTH_FILE
        simulate.plan(
            PROFILES["family"],
            start=START,
            hours=24,
            time_zone="UTC",
            seed="s",
            truth=score.TruthLog(path, reset=True),
        )
        assert '"activity"' not in path.read_text()
        assert score.read_truth(path).activities == {}
