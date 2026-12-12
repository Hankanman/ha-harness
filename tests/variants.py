"""Houses the tests use that the harness doesn't ship.

The built-in houses are ``home``, ``family``, ``couple`` and ``minimal``. Each
of these is one of them with a sensor added or taken away (a desk, a pad, a
dropping mmWave...), or the older five-room ``house``, so a test can look at
one change at a time. They are built here from the shipped files, so they stay
in step with them, and registered by ``conftest`` under their names.
"""

from __future__ import annotations

from dataclasses import replace

from harness.house.bundled import PROFILES as BUNDLED
from harness.house.rooms import OccupancySpec, day_routine
from harness.household import Household
from harness.profiles import (
    APPLIANCE_DRYER,
    APPLIANCE_HOB,
    APPLIANCE_WASHER,
    FAULT_DROPOUTS,
    FAULT_FLAPPING,
    FAULT_LOSES_PRESENCE,
    FAULT_OFFLINE,
    FAULT_SILENT,
    FAULT_STUCK,
    AreaSpec,
    Fault,
    Profile,
    in_bed_awake,
    with_area,
)

_FAMILY = BUNDLED["family"]
_COUPLE = BUNDLED["couple"]
assert _FAMILY.household is not None
assert _COUPLE.household is not None
FAMILY: Household = _FAMILY.household
COUPLE: Household = _COUPLE.household


def _without(channels: dict[str, int], *names: str) -> dict[str, int]:
    return {name: count for name, count in channels.items() if name not in names}


def _nosleep(household: Household) -> Household:
    return replace(
        household,
        people=tuple(replace(p, sleep_sensor=None) for p in household.people),
    )


def _parents(household: Household, **change: bool) -> Household:
    return replace(
        household,
        people=tuple(
            replace(p, **change) if p.slug in ("alex", "sam") else p
            for p in household.people
        ),
    )


def _build() -> dict[str, Profile]:
    profiles: dict[str, Profile] = {}

    # -- the family's rooms, without its rough edges, as the old default -----
    def clean(slug: str) -> AreaSpec:
        return replace(_FAMILY.area(slug), faults=())

    five = ("living_room", "kitchen", "bathroom", "bedroom", "hallway")
    hallway = replace(
        clean("hallway"),
        adjacent=("living_room", "kitchen", "bathroom", "bedroom"),
    )
    house_areas = tuple(hallway if s == "hallway" else clean(s) for s in five)
    profiles["house"] = Profile(
        "house",
        "Five adjacent areas covering every purpose, lived in by a family of five.",
        house_areas,
        FAMILY,
    )
    profiles["showcase"] = Profile(
        "showcase",
        "The house with faulty sensors, for the Occupancy page.",
        (
            replace(house_areas[0], faults=(Fault("appliance", 2, FAULT_STUCK),)),
            replace(house_areas[1], faults=(Fault("motion", 2, FAULT_DROPOUTS),)),
            replace(house_areas[2], faults=(Fault("door", 1, FAULT_FLAPPING),)),
            replace(house_areas[3], faults=(Fault("window", 1, FAULT_OFFLINE),)),
            replace(house_areas[4], faults=(Fault("door", 2, FAULT_SILENT),)),
        ),
        FAMILY,
    )
    profiles["single"] = Profile(
        "single",
        "One area with every channel.",
        (
            replace(
                clean("living_room"),
                occupancy=OccupancySpec(
                    hourly=day_routine(night=0.02, morning=0.25, day=0.2, evening=0.72),
                    mean_visit_minutes=75.0,
                    weekend_scale=1.4,
                ),
            ),
        ),
    )

    # -- the family ----------------------------------------------------------
    family = _FAMILY
    profiles["family-nosleep"] = replace(
        family,
        name="family-nosleep",
        description="The family profile with nobody's sleep tracked.",
        household=_nosleep(FAMILY),
    )
    study = family.area("study")
    desk_channels = {
        "motion": 1,
        "mmwave": 1,
        "appliance": 1,
        "door": 1,
        "illuminance": 1,
        "power": 1,
        "desk": 1,
    }
    profiles["family-desk"] = with_area(
        family,
        replace(study, channels=desk_channels),
        "family-desk",
        "The family with a PC-in-use sensor at the Study desk.",
    )
    profiles["family-desk-nopir"] = with_area(
        family,
        replace(study, channels=_without(desk_channels, "motion")),
        "family-desk-nopir",
        "family-desk without the Study's PIR.",
    )
    bedroom = family.area("bedroom")
    profiles["family-pads"] = with_area(
        family,
        replace(bedroom, channels={**bedroom.channels, "bed_pad": 2}),
        "family-pads",
        "The family with a pressure pad under each side of the parents' bed.",
        household=in_bed_awake(FAMILY, 45.0, "alex", "sam"),
    )
    bathroom = family.area("bathroom")
    profiles["family-bathroom-pir"] = with_area(
        family,
        replace(bathroom, channels=_without(bathroom.channels, "mmwave")),
        "family-bathroom-pir",
        "The family with the bathroom's mmWave removed.",
    )
    profiles["family-damp-bathroom"] = with_area(
        family,
        replace(bathroom, damp=16.0),
        "family-damp-bathroom",
        "The family with a bathroom that is always damp.",
    )
    utility = AreaSpec(
        slug="utility",
        name="Utility Room",
        purpose="working",
        channels={"motion": 1, "appliance": 2},
        adjacent=("kitchen",),
        volume_m3=9.0,
        floor="ground_floor",
        appliances=(APPLIANCE_WASHER, APPLIANCE_DRYER),
    )
    profiles["family-laundry"] = replace(
        family,
        name="family-laundry",
        description="The family with a utility room off the kitchen.",
        areas=(*family.areas, utility),
        household=_parents(FAMILY, does_laundry=True),
    )
    kitchen = family.area("kitchen")
    profiles["family-hob"] = with_area(
        family,
        replace(
            kitchen,
            channels={**kitchen.channels, "appliance": 4},
            appliances=(*kitchen.appliances, APPLIANCE_HOB),
        ),
        "family-hob",
        "The family with a hob in the kitchen.",
        household=_parents(FAMILY, steps_out_cooking=True),
    )
    seats = {"living_room": "sofa", "bathroom": "toilet_seat", "kitchen": "chair"}
    profiles["family-seats"] = replace(
        family,
        name="family-seats",
        description="The family with pressure sensors on seats.",
        areas=tuple(
            replace(a, channels={**a.channels, seats[a.slug]: 1})
            if a.slug in seats
            else a
            for a in family.areas
        ),
    )
    living = family.area("living_room")
    profiles["family-mmwave-stuck"] = with_area(
        family,
        replace(living, faults=(*living.faults, Fault("mmwave", 1, FAULT_STUCK))),
        "family-mmwave-stuck",
        "The family with the living room mmWave stuck on now and then.",
    )
    profiles["family-mmwave-drops"] = with_area(
        family,
        replace(
            living, faults=(*living.faults, Fault("mmwave", 1, FAULT_LOSES_PRESENCE))
        ),
        "family-mmwave-drops",
        "The family with the living room mmWave losing presence.",
    )

    # -- the couple ----------------------------------------------------------
    couple = _COUPLE
    profiles["couple-nosleep"] = replace(
        couple,
        name="couple-nosleep",
        description="The couple profile with nobody's sleep tracked.",
        household=_nosleep(COUPLE),
    )
    office = couple.area("office")
    couple_desk = {**office.channels, "desk": 1}
    profiles["couple-desk"] = with_area(
        couple,
        replace(office, channels=couple_desk),
        "couple-desk",
        "The couple with a PC-in-use sensor at the Office desk.",
    )
    desk_office = replace(office, channels=couple_desk)
    profiles["couple-desk-nopir"] = with_area(
        couple,
        replace(desk_office, channels=_without(couple_desk, "motion"), devices=()),
        "couple-desk-nopir",
        "couple-desk without the Office's PIR.",
    )
    profiles["couple-desk-nopir-steady"] = with_area(
        couple,
        replace(
            desk_office,
            channels={
                ("mmwave_steady" if name == "mmwave" else name): count
                for name, count in _without(couple_desk, "motion").items()
            },
            devices=(),
        ),
        "couple-desk-nopir-steady",
        "couple-desk-nopir with a phantom-free mmWave.",
    )
    couple_bedroom = couple.area("bedroom")
    profiles["couple-pads"] = with_area(
        couple,
        replace(couple_bedroom, channels={**couple_bedroom.channels, "bed_pad": 2}),
        "couple-pads",
        "The couple with a pressure pad under each side of the bed.",
        household=in_bed_awake(COUPLE, 40.0, "priya", "tom"),
    )
    return profiles


#: Every variant, by name.
ALL: dict[str, Profile] = _build()
