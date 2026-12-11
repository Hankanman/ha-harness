"""The family of five: its people, its rooms and how they are fitted out."""

from __future__ import annotations

from dataclasses import replace

from ...household import (
    CLEANER,
    GUEST,
    INFANT,
    INFANT_FRIEND,
    OFFICE_PARENT,
    PARENTS_BEDROOM,
    PET,
    SCHOOL_RUN_PARENT,
    SECONDARY,
    SECONDARY_FRIEND,
    STUDENT,
    Household,
    Person,
)
from ...timeline import SLEEP_BINARY, SLEEP_CONFIDENCE
from .. import (
    APPLIANCE_DISHWASHER,
    APPLIANCE_DRYER,
    APPLIANCE_HOB,
    APPLIANCE_KETTLE,
    APPLIANCE_LAMP,
    APPLIANCE_OVEN,
    APPLIANCE_SCREEN,
    APPLIANCE_WASHER,
    FAULT_DROPOUTS,
    FAULT_FLAPPING,
    FAULT_LOSES_PRESENCE,
    FAULT_OFFLINE,
    FAULT_SILENT,
    FAULT_STUCK,
    FAULT_TIMER,
    Fault,
    OccupancySpec,
    Profile,
    Room,
    _routine,
    in_bed_awake,
    with_area,
)

# Both sleep sensor kinds the integration reads, and one person without a
# phone, whose person entity is "unknown" (sleep is then trusted alone).
FAMILY = Household(
    name="two adults, children of 5 and 11, and a 19-year-old student",
    people=(
        Person(
            "alex",
            "Alex",
            44,
            OFFICE_PARENT,
            PARENTS_BEDROOM,
            sleep_sensor=SLEEP_CONFIDENCE,
        ),
        Person(
            "sam",
            "Sam",
            42,
            SCHOOL_RUN_PARENT,
            PARENTS_BEDROOM,
            sleep_sensor=SLEEP_BINARY,
        ),
        Person(
            "mia",
            "Mia",
            5,
            INFANT,
            "small_bedroom",
            phone=False,
            sleep_sensor=SLEEP_BINARY,
        ),
        Person(
            "leo",
            "Leo",
            11,
            SECONDARY,
            "back_bedroom",
            sleep_sensor=SLEEP_BINARY,
        ),
        Person(
            "jordan",
            "Jordan",
            19,
            STUDENT,
            "loft_room",
            sleep_sensor=SLEEP_CONFIDENCE,
        ),
    ),
    visitors=(
        # Thursday mornings, while the house is otherwise empty: occupied,
        # with every phone saying nobody's home.
        Person("cleaner", "The cleaner", 50, CLEANER, "", phone=False),
        Person("grandma", "Grandma", 72, GUEST, "", phone=False),
        Person("grandad", "Grandad", 74, GUEST, "", phone=False),
        Person(
            "leos_friend",
            "Leo's friend",
            11,
            SECONDARY_FRIEND,
            "back_bedroom",
            phone=False,
        ),
        Person(
            "mias_friend",
            "Mia's friend",
            5,
            INFANT_FRIEND,
            "small_bedroom",
            phone=False,
        ),
    ),
    pets=(Person("pepper", "Pepper the cat", 4, PET, PARENTS_BEDROOM, phone=False),),
)

_LIVING_ROOM = Room(
    slug="living_room",
    name="Living Room",
    purpose="social",
    volume_m3=60.0,
    floor="ground_floor",
    occupancy=OccupancySpec(
        hourly=_routine(night=0.02, morning=0.25, day=0.2, evening=0.72),
        mean_visit_minutes=75.0,
        weekend_scale=1.4,
    ),
    adjacent=("hallway", "kitchen"),
).fitted(
    channels={
        "motion": 2,
        # Someone on the sofa for a film: the PIRs go quiet, this doesn't.
        "mmwave": 1,
        "media": 1,
        "appliance": 2,
        "door": 1,
        "custom_binary": 1,
        "custom_numeric": 1,
        "temperature": 1,
        "humidity": 1,
        "illuminance": 1,
        "co2": 1,
        "cover": 1,
        "wifi_clients": 1,
    },
    # One device with a PIR and an mmWave in it, which the integration
    # counts once.
    devices=(("motion:1", "mmwave:1"),),
    # The downstairs access point.
    wifi_covers=("living_room", "kitchen", "hallway", "study"),
    # A lamp on a smart plug, and the games console.
    appliances=(APPLIANCE_LAMP, APPLIANCE_SCREEN),
)

_KITCHEN = Room(
    slug="kitchen",
    name="Kitchen",
    purpose="food_prep",
    volume_m3=35.0,
    floor="ground_floor",
    occupancy=OccupancySpec(
        hourly=_routine(night=0.01, morning=0.45, day=0.15, evening=0.4),
        mean_visit_minutes=20.0,
    ),
    adjacent=("hallway", "living_room"),
).fitted(
    channels={
        "motion": 2,
        "appliance": 3,
        "door": 1,
        "temperature": 1,
        "humidity": 1,
    },
    # The dishwasher runs on after dinner, often in an empty kitchen.
    appliances=(APPLIANCE_KETTLE, APPLIANCE_OVEN, APPLIANCE_DISHWASHER),
)

_BATHROOM = Room(
    slug="bathroom",
    name="Bathroom",
    purpose="bathroom",
    volume_m3=12.0,
    floor="first_floor",
    occupancy=OccupancySpec(
        hourly=_routine(night=0.02, morning=0.3, day=0.06, evening=0.18),
        mean_visit_minutes=11.0,
    ),
    adjacent=("hallway",),
).fitted(
    # mmWave sees through the shower screen that blinds the PIR (#676).
    channels={"motion": 1, "mmwave": 1, "door": 1, "humidity": 1},
)

_BEDROOM = Room(
    slug="bedroom",
    name="Bedroom",
    purpose="sleeping",
    volume_m3=32.0,
    floor="first_floor",
    occupancy=OccupancySpec(
        hourly=(
            *(0.95,) * 6,
            0.6,
            0.2,
            0.05,
            *(0.03,) * 8,
            *(0.05,) * 4,
            0.3,
            0.8,
            0.92,
        ),
        mean_visit_minutes=240.0,
    ),
    adjacent=("hallway",),
).fitted(
    # mmWave sees sleepers the PIR can't (#734); the children's rooms have
    # PIRs only, as most homes' do.
    channels={
        "motion": 1,
        "mmwave": 1,
        "media": 1,
        "door": 1,
        "window": 1,
        "temperature": 1,
        "cover": 1,
    },
)

_HALLWAY = Room(
    slug="hallway",
    name="Hallway",
    purpose="passageway",
    volume_m3=30.0,
    floor="ground_floor",
    occupancy=OccupancySpec(
        hourly=_routine(night=0.01, morning=0.12, day=0.05, evening=0.12),
        mean_visit_minutes=3.0,
    ),
    adjacent=("living_room", "kitchen", "bathroom", "bedroom"),
    entrance=True,
).fitted(
    # The front door (door 1) and its smart lock, a back door, and the
    # landing light switch.
    channels={"motion": 1, "door": 2, "lock": 1, "button": 1},
)

# The family's own rooms, which the five-area house has no sensors in.
_SMALL_BEDROOM = Room(
    slug="small_bedroom",
    name="Small Bedroom",
    purpose="sleeping",
    volume_m3=20.0,
    floor="first_floor",
    adjacent=("hallway",),
).fitted(
    channels={"motion": 1, "door": 1, "temperature": 1},
)

_BACK_BEDROOM = Room(
    slug="back_bedroom",
    name="Back Bedroom",
    purpose="sleeping",
    volume_m3=25.0,
    floor="first_floor",
    adjacent=("hallway",),
).fitted(
    channels={"motion": 1, "media": 1, "door": 1, "co2": 1},
)

_LOFT_ROOM = Room(
    slug="loft_room",
    name="Loft Room",
    purpose="sleeping",
    volume_m3=35.0,
    floor="loft",
    adjacent=("hallway",),
).fitted(
    channels={
        "motion": 1,
        "media": 1,
        "appliance": 1,
        "door": 1,
        "co2": 1,
        "power": 1,
        "wifi_clients": 1,
    },
    # The upstairs access point, in the loft.
    wifi_covers=("loft_room", "bedroom", "small_bedroom", "back_bedroom", "bathroom"),
    appliances=(APPLIANCE_SCREEN,),
)

_STUDY = Room(
    slug="study",
    name="Study",
    purpose="working",
    volume_m3=18.0,
    floor="ground_floor",
    adjacent=("hallway",),
).fitted(
    # Someone at a desk barely moves; the mmWave's long unoccupied delay
    # holds the room ten minutes after they leave (#697).
    channels={
        "motion": 1,
        "mmwave_slow": 1,
        "appliance": 1,
        "door": 1,
        "illuminance": 1,
        "power": 1,
    },
    appliances=(APPLIANCE_SCREEN,),
)

_FAMILY_HALLWAY = replace(
    _HALLWAY,
    adjacent=(
        "living_room",
        "kitchen",
        "bathroom",
        "bedroom",
        "small_bedroom",
        "back_bedroom",
        "loft_room",
        "study",
    ),
)


PROFILES: dict[str, Profile] = {
    "minimal": Profile(
        name="minimal",
        description="One social area with motion only -- fastest to boot.",
        areas=(
            Room(
                slug="living_room",
                name="Living Room",
                purpose="social",
                occupancy=OccupancySpec(
                    hourly=_routine(night=0.02, morning=0.25, day=0.2, evening=0.7),
                    mean_visit_minutes=60.0,
                ),
            ).fitted(
                channels={"motion": 1},
            ),
        ),
    ),
    "single": Profile(
        name="single",
        description="One area with every channel -- for sensor-group and preview work.",
        areas=(_LIVING_ROOM,),
    ),
    "house": Profile(
        name="house",
        description=(
            "Five adjacent areas covering every purpose, lived in by a family "
            "of five -- the default."
        ),
        areas=(_LIVING_ROOM, _KITCHEN, _BATHROOM, _BEDROOM, _HALLWAY),
        household=FAMILY,
    ),
    # The house with a real home's rough edges, for the Occupancy page:
    # health issues to list. Kept apart from "house" so verify and the
    # upgrade tests keep their clean baseline.
    "showcase": Profile(
        name="showcase",
        description=(
            "The house with faulty sensors (silent, offline, dropping out, "
            "stuck on, flapping) -- for the Occupancy page. Pair with "
            "--days 30 and simulate."
        ),
        areas=(
            replace(_LIVING_ROOM, faults=(Fault("appliance", 2, FAULT_STUCK),)),
            replace(_KITCHEN, faults=(Fault("motion", 2, FAULT_DROPOUTS),)),
            replace(_BATHROOM, faults=(Fault("door", 1, FAULT_FLAPPING),)),
            replace(_BEDROOM, faults=(Fault("window", 1, FAULT_OFFLINE),)),
            replace(_HALLWAY, faults=(Fault("door", 2, FAULT_SILENT),)),
        ),
        household=FAMILY,
    ),
    # Every room the family uses, so the children's rooms and the study have
    # data. Area Occupancy Detection wires its away mode to the household's
    # vacation switch here (``harness.plugins.aod``).
    "family": Profile(
        name="family",
        description=(
            "Nine areas, one per room the family of five uses, and a TV on a "
            "timer for an empty house to see through."
        ),
        areas=(
            # The TV comes on by itself twice a day, home or not: an empty
            # house to see through (away mode, #584).
            replace(_LIVING_ROOM, faults=(Fault("media", 1, FAULT_TIMER),)),
            # Every real home has a Zigbee sensor that drops out, and an
            # appliance that sticks on now and then (the dishwasher).
            replace(
                _KITCHEN,
                faults=(
                    Fault("motion", 2, FAULT_DROPOUTS),
                    Fault("appliance", 3, FAULT_STUCK),
                ),
            ),
            _BATHROOM,
            _BEDROOM,
            _FAMILY_HALLWAY,
            _SMALL_BEDROOM,
            _BACK_BEDROOM,
            _LOFT_ROOM,
            _STUDY,
        ),
        household=FAMILY,
    ),
}

# The same family with no sleep trackers configured, the common case
# (#734): in the PIR-only bedrooms a sleeper is seen only when they move.
PROFILES["family-nosleep"] = replace(
    PROFILES["family"],
    name="family-nosleep",
    description="The family profile with nobody's sleep tracked.",
    household=replace(
        FAMILY,
        people=tuple(replace(person, sleep_sensor=None) for person in FAMILY.people),
    ),
)
# The family's Study with a PC-in-use sensor beside a room-wide mmWave, the
# set-up that showed a partial-coverage sensor vetoing a lone mmWave onset
# (#798). The mmWave is the ordinary 30 s one, not the family's slow one. Every
# other room is the family's, byte for byte: the desk draws from its own
# stream, and each area has its own.
_STUDY_CHANNELS = {
    "motion": 1,
    "mmwave": 1,
    "appliance": 1,
    "door": 1,
    "illuminance": 1,
    "power": 1,
    "desk": 1,
}
_STUDY_DESK = replace(_STUDY, channels=_STUDY_CHANNELS)
# The same room as Seb's: no separate PIR, so the mmWave is the only
# room-wide sensor.
_STUDY_DESK_NO_PIR = replace(
    _STUDY,
    channels={
        name: count for name, count in _STUDY_CHANNELS.items() if name != "motion"
    },
)


PROFILES["family-desk"] = with_area(
    PROFILES["family"],
    _STUDY_DESK,
    "family-desk",
    "The family profile with a PC-in-use sensor at the Study desk, on at "
    "72% of work stays' starts and off while they stand or fidget, beside "
    "the PIR and a short-delay mmWave. The parent who works there does so "
    "about two weekdays in five.",
)
PROFILES["family-desk-nopir"] = with_area(
    PROFILES["family"],
    _STUDY_DESK_NO_PIR,
    "family-desk-nopir",
    "family-desk without the Study's PIR: the PC-in-use sensor and one "
    "room-wide mmWave, as in a real Study.",
)
# Pressure pads under each side of the parents' bed, and the parents lying in
# bed awake on a tablet or the TV before sleep (about 45 minutes): the
# evenings a bedroom PIR sees almost nothing of and a pad sees all of. The
# household's evenings change with it, so unlike the desk variants these
# aren't the base profile's other rooms byte for byte.
PROFILES["family-pads"] = with_area(
    PROFILES["family"],
    replace(_BEDROOM, channels={**_BEDROOM.channels, "bed_pad": 2}),
    "family-pads",
    "The family profile with a pressure pad under each side of the parents' "
    "bed (bedroom_bed_pad_1 left, _2 right), and the parents lying in bed "
    "awake on a tablet before sleep.",
    household=in_bed_awake(FAMILY, 45.0, "alex", "sam"),
)
# The family's bathroom as most homes have it: a PIR and a door, with no
# mmWave to hold the room. Someone washing, bathing or sitting is still, so the
# PIR goes quiet while they are in, and the door is shut behind them (about
# nine stays in ten): the only thing saying someone is there is a closed door.
# Only the bathroom's own sensors change (dropping the mmWave moves the
# bathroom's random stream along), so every other room is `family`'s byte for
# byte.
_FAMILY_BATHROOM = PROFILES["family"].area("bathroom")
PROFILES["family-bathroom-pir"] = with_area(
    PROFILES["family"],
    replace(
        _FAMILY_BATHROOM,
        channels={
            name: count
            for name, count in _FAMILY_BATHROOM.channels.items()
            if name != "mmwave"
        },
    ),
    "family-bathroom-pir",
    "The family profile with the bathroom's mmWave removed: a PIR "
    "(bathroom_motion_1) that goes quiet while someone is still, a door "
    "(bathroom_door_1) shut behind them, and humidity. A closed door is the "
    "main evidence of someone in a quiet room.",
)

# A bathroom that never quite dries: its humidity sits sixteen points above
# a dry room's all day (about 68% empty, higher with someone in), because the
# window stays shut and the extractor is weak. High humidity there says
# nothing about a shower, so an integration that reads "humid" as "someone is
# washing" names every short visit a shower. The truth says which visits were:
# ``showering`` and ``bathing`` in the bathroom's activities, the rest are
# visits. Only the bathroom's humidity changes, so every other room is
# `family`'s byte for byte.
PROFILES["family-damp-bathroom"] = with_area(
    PROFILES["family"],
    replace(PROFILES["family"].area("bathroom"), damp=16.0),
    "family-damp-bathroom",
    "The family profile with a bathroom that is always damp (about 68% "
    "humidity empty, steam from a shower on top), so a short visit looks "
    "like a shower to anything that takes high humidity for one. Its truth "
    "records each shower and bath as the activities showering and bathing.",
)

# A utility room off the kitchen with a washing machine and a dryer
# (binary_sensor.utility_appliance_1 and _2, device class power) and a PIR.
# On washing days (the school-run parent Monday, Wednesday and Friday, the
# other parent Saturday) someone loads the washer mid-morning, moves the wash
# to the dryer an hour and a half later and takes it out an hour and three
# quarters after that, six minutes each; the machines run in between with
# nobody there, so an appliance on never means the room is occupied. The two
# parents' washing days change their days, so the rooms they use, and the
# study one of them works in, differ from `family`'s, as in `family-hob`; the
# children's bedrooms and the loft don't.
_UTILITY = Room(
    slug="utility",
    name="Utility Room",
    purpose="working",
    volume_m3=9.0,
    floor="ground_floor",
    adjacent=("kitchen",),
).fitted(
    channels={"motion": 1, "appliance": 2},
    appliances=(APPLIANCE_WASHER, APPLIANCE_DRYER),
)
PROFILES["family-laundry"] = replace(
    PROFILES["family"],
    name="family-laundry",
    description=(
        "The family profile with a utility room off the kitchen: a PIR "
        "(utility_motion_1), a washing machine (utility_appliance_1) and a "
        "dryer (utility_appliance_2). A parent loads the washer, moves the "
        "wash to the dryer and takes it out on washing days; the machines "
        "run in between with the room empty."
    ),
    areas=(*PROFILES["family"].areas, _UTILITY),
    household=replace(
        FAMILY,
        people=tuple(
            replace(p, does_laundry=True) if p.slug in ("alex", "sam") else p
            for p in FAMILY.people
        ),
    ),
)

# A hob in the family's kitchen, a fourth appliance after the kettle, oven and
# dishwasher (binary_sensor.kitchen_appliance_4, device class power). Its
# element cycles on and off every minute or so through the forty minutes of
# cooking before dinner, and the cook, who steps out once or twice for five to
# nine minutes, leaves it going in an empty kitchen. Only the parents who
# cook (Alex and Sam) change, but their evenings do with them, so the rooms
# they use (kitchen, living room, hallway, bathroom, bedroom) differ from
# `family`'s; the children's rooms and the study are as they were.
_FAMILY_KITCHEN = PROFILES["family"].area("kitchen")
PROFILES["family-hob"] = with_area(
    PROFILES["family"],
    replace(
        _FAMILY_KITCHEN,
        channels={**_FAMILY_KITCHEN.channels, "appliance": 4},
        appliances=(*_FAMILY_KITCHEN.appliances, APPLIANCE_HOB),
    ),
    "family-hob",
    "The family profile with a hob in the kitchen (kitchen_appliance_4), "
    "its element flickering on and off through the cooking before dinner "
    "while the cook steps out of the kitchen once or twice for five to nine "
    "minutes.",
    household=replace(
        FAMILY,
        people=tuple(
            replace(p, steps_out_cooking=True) if p.slug in ("alex", "sam") else p
            for p in FAMILY.people
        ),
    ),
)

# Pressure sensors on seats in three of the family's rooms: the living room
# sofa, the bathroom's toilet seat and the kitchen's dining chair. Each is on
# for a few minutes at a time while someone sits and covers only part of a
# stay. They sit beside the rooms' PIRs and mmWaves, which are untouched.
# Nothing else changes, so every other sensor and room is `family`'s byte for
# byte.
_FAMILY_SEAT_ROOMS = {
    "living_room": "sofa",
    "bathroom": "toilet_seat",
    "kitchen": "chair",
}
PROFILES["family-seats"] = replace(
    PROFILES["family"],
    name="family-seats",
    description=(
        "The family profile with pressure sensors on seats: the living room "
        "sofa (living_room_sofa_1), the bathroom's toilet seat "
        "(bathroom_toilet_seat_1) and the kitchen's dining chair "
        "(kitchen_chair_1), each on in short bursts while someone sits."
    ),
    areas=tuple(
        replace(a, channels={**a.channels, _FAMILY_SEAT_ROOMS[a.slug]: 1})
        if a.slug in _FAMILY_SEAT_ROOMS
        else a
        for a in PROFILES["family"].areas
    ),
)

# A flaky mmWave in the family's living room, the room with the longest
# stays. Its PIRs (living_room_motion_1, _2) are untouched, so they show what
# the mmWave got wrong. The rest of the house is `family`'s byte for byte.
_FAMILY_LIVING_ROOM = PROFILES["family"].area("living_room")
PROFILES["family-mmwave-stuck"] = with_area(
    PROFILES["family"],
    replace(
        _FAMILY_LIVING_ROOM,
        faults=(*_FAMILY_LIVING_ROOM.faults, Fault("mmwave", 1, FAULT_STUCK)),
    ),
    "family-mmwave-stuck",
    "The family profile with the living room mmWave (living_room_mmwave_1) "
    "stuck on for two to eight hours about every third day, empty room or not.",
)
PROFILES["family-mmwave-drops"] = with_area(
    PROFILES["family"],
    replace(
        _FAMILY_LIVING_ROOM,
        faults=(*_FAMILY_LIVING_ROOM.faults, Fault("mmwave", 1, FAULT_LOSES_PRESENCE)),
    ),
    "family-mmwave-drops",
    "The family profile with the living room mmWave (living_room_mmwave_1) "
    "reporting nobody there for two to ten minutes, about every other hour "
    "the room is occupied.",
)
