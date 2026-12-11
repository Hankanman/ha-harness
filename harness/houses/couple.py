"""The couple: their people, their rooms and how they are fitted out."""

from __future__ import annotations

from dataclasses import replace

from ..catalogue import (
    APPLIANCE_DISHWASHER,
    APPLIANCE_KETTLE,
    APPLIANCE_OVEN,
    APPLIANCE_SCREEN,
    Profile,
    Room,
    in_bed_awake,
    with_area,
)
from ..household import (
    BATHROOM,
    CLEANER,
    DOG,
    ENSUITE,
    GUEST,
    GUEST_ROOM,
    HALL,
    HALLWAY,
    HOME_WORKER,
    KITCHEN,
    LANDING,
    LIVING_KITCHEN,
    LIVING_ROOM,
    OFFICE,
    PARENTS_BEDROOM,
    SHIFT_WORKER,
    STUDY,
    WC,
    Household,
    Person,
)
from ..timeline import ELSEWHERE, SLEEP_BINARY

COUPLE = Household(
    name="a nurse on rotating day and night shifts, a partner working from home, and a dog",
    people=(
        Person(
            "priya",
            "Priya",
            36,
            SHIFT_WORKER,
            PARENTS_BEDROOM,
            sleep_sensor=SLEEP_BINARY,
        ),
        Person("tom", "Tom", 39, HOME_WORKER, PARENTS_BEDROOM),
    ),
    visitors=(
        # The same cleaner's Thursday mornings, with Tom working upstairs.
        Person("cleaner", "The cleaner", 50, CLEANER, "", phone=False),
        # Friends round on some Sunday afternoons.
        Person("friend", "A friend", 38, GUEST, "", phone=False),
    ),
    # Sleeps in the kitchen, follows Tom up to the office, out on the walks.
    pets=(Person("biscuit", "Biscuit the dog", 6, DOG, LIVING_KITCHEN, phone=False),),
    places={
        HALLWAY: HALL,
        KITCHEN: LIVING_KITCHEN,
        LIVING_ROOM: LIVING_KITCHEN,
        BATHROOM: ENSUITE,
        STUDY: OFFICE,
        # The cleaner's round: the family's other rooms are the guest room
        # here, or nowhere a sensor sees.
        "small_bedroom": GUEST_ROOM,
        "back_bedroom": ELSEWHERE,
        "loft_room": ELSEWHERE,
    },
    doors=(
        (HALL, LIVING_KITCHEN),
        (HALL, WC),
        (HALL, LANDING),
        (LIVING_KITCHEN, ELSEWHERE),  # the garden, through the back door
        (LANDING, PARENTS_BEDROOM),
        (LANDING, OFFICE),
        (LANDING, GUEST_ROOM),
        (PARENTS_BEDROOM, ENSUITE),
    ),
)

# The couple's house (household.COUPLE): laid out and fitted out unlike the
# family's, so what is learned in one can be tested in the other. Two
# passageways, an open-plan room, an en suite reached only through the
# bedroom, a guest room that's nearly always empty, and a different mix of
# sensors: no mmWave downstairs, a PIR-only master bedroom with a day
# sleeper in it, and an mmWave-only en suite.
_COUPLE_AREAS = (
    Room(
        slug="hall",
        name="Hall",
        purpose="passageway",
        volume_m3=20.0,
        floor="ground_floor",
        adjacent=("living_kitchen", "wc", "landing"),
        entrance=True,
    ).fitted(
        channels={"motion": 1, "door": 1},
    ),
    Room(
        slug="living_kitchen",
        name="Living Kitchen",
        purpose="social",
        volume_m3=90.0,
        floor="ground_floor",
        adjacent=("hall",),
    ).fitted(
        channels={"motion": 2, "media": 1, "appliance": 3, "door": 1, "temperature": 1},
        appliances=(APPLIANCE_KETTLE, APPLIANCE_OVEN, APPLIANCE_DISHWASHER),
    ),
    Room(
        slug="wc",
        name="WC",
        purpose="bathroom",
        volume_m3=4.0,
        floor="ground_floor",
        adjacent=("hall",),
    ).fitted(
        channels={"motion": 1, "door": 1},
    ),
    Room(
        slug="landing",
        name="Landing",
        purpose="passageway",
        volume_m3=15.0,
        floor="first_floor",
        adjacent=("hall", "bedroom", "office", "guest_room"),
    ).fitted(
        channels={"motion": 1},
    ),
    Room(
        slug="bedroom",
        name="Bedroom",
        purpose="sleeping",
        volume_m3=36.0,
        floor="first_floor",
        adjacent=("landing", "ensuite"),
    ).fitted(
        channels={"motion": 1, "media": 1, "door": 1, "temperature": 1},
    ),
    Room(
        slug="ensuite",
        name="En Suite",
        purpose="bathroom",
        volume_m3=8.0,
        floor="first_floor",
        adjacent=("bedroom",),
    ).fitted(
        # Presence only: the PIR was moved out when it kept missing showers.
        channels={"mmwave": 1, "door": 1, "humidity": 1},
    ),
    Room(
        slug="office",
        name="Office",
        purpose="working",
        volume_m3=16.0,
        floor="first_floor",
        adjacent=("landing",),
    ).fitted(
        channels={"motion": 1, "mmwave": 1, "appliance": 1, "door": 1, "power": 1},
        devices=(("motion:1", "mmwave:1"),),
        appliances=(APPLIANCE_SCREEN,),
    ),
    Room(
        slug="guest_room",
        name="Guest Room",
        purpose="sleeping",
        volume_m3=22.0,
        floor="first_floor",
        adjacent=("landing",),
    ).fitted(
        channels={"motion": 1, "door": 1},
    ),
)

PROFILES: dict[str, Profile] = {
    "couple": Profile(
        name="couple",
        description=(
            "A second home: a nurse on rotating day and night shifts, a "
            "partner working from home and a dog, over eight rooms on two "
            "floors with a different sensor mix."
        ),
        areas=_COUPLE_AREAS,
        household=COUPLE,
    ),
}

PROFILES["couple-nosleep"] = replace(
    PROFILES["couple"],
    name="couple-nosleep",
    description="The couple profile with nobody's sleep tracked.",
    household=replace(
        COUPLE,
        people=tuple(replace(person, sleep_sensor=None) for person in COUPLE.people),
    ),
)
# The couple's Office, where Tom works every weekday: the same desk beside the
# Office's combined PIR and mmWave, for a dense run of work stays.
PROFILES["couple-desk"] = with_area(
    PROFILES["couple"],
    replace(
        PROFILES["couple"].area("office"),
        channels={
            "motion": 1,
            "mmwave": 1,
            "appliance": 1,
            "door": 1,
            "power": 1,
            "desk": 1,
        },
    ),
    "couple-desk",
    "The couple profile with a PC-in-use sensor at the Office desk, where "
    "the partner works from home every weekday.",
)
# The same Office without its PIR: the desk and the one room-wide mmWave that
# holds on while someone is there, so no PIR-kind channel exists. A work stay
# dominates the room, so the desk is on at about 72% of the mmWave's onsets.
_COUPLE_DESK_OFFICE = PROFILES["couple-desk"].area("office")
PROFILES["couple-desk-nopir"] = with_area(
    PROFILES["couple"],
    replace(
        _COUPLE_DESK_OFFICE,
        channels={
            name: count
            for name, count in _COUPLE_DESK_OFFICE.channels.items()
            if name != "motion"
        },
        devices=(),
    ),
    "couple-desk-nopir",
    "couple-desk without the Office's PIR: the PC-in-use sensor "
    "(binary_sensor.office_desk_1) and one room-wide mmWave "
    "(binary_sensor.office_mmwave_1), where the partner works from home "
    "every weekday.",
)
# The same again with a phantom-free mmWave (office_mmwave_steady_1). The
# ordinary mmWave fires a phantom now and then in an empty room, about 650 in
# 180 days, which is most of its onsets here; without them the desk is on at
# about half of the mmWave's onsets (three in four of the work stays', the
# rest being the dog, which the mmWave still sees, and the Office used outside
# work), the case a partial sensor has to be graded on.
PROFILES["couple-desk-nopir-steady"] = with_area(
    PROFILES["couple"],
    replace(
        _COUPLE_DESK_OFFICE,
        channels={
            ("mmwave_steady" if name == "mmwave" else name): count
            for name, count in _COUPLE_DESK_OFFICE.channels.items()
            if name != "motion"
        },
        devices=(),
    ),
    "couple-desk-nopir-steady",
    "couple-desk-nopir with a phantom-free mmWave "
    "(binary_sensor.office_mmwave_steady_1), so nearly every onset is "
    "someone really there and the desk is on at most of them.",
)

# The couple's bedroom has a PIR and no mmWave, so a sleeper is seen only by
# the pad; and a partner on nights leaves one side empty.
_COUPLE_BEDROOM = PROFILES["couple"].area("bedroom")
PROFILES["couple-pads"] = with_area(
    PROFILES["couple"],
    replace(_COUPLE_BEDROOM, channels={**_COUPLE_BEDROOM.channels, "bed_pad": 2}),
    "couple-pads",
    "The couple profile with a pressure pad under each side of the bed "
    "(bedroom_bed_pad_1 left, _2 right). The nurse's night shifts leave the "
    "other side to sleep alone; both lie awake on a tablet before sleep.",
    household=in_bed_awake(COUPLE, 40.0, "priya", "tom"),
)
