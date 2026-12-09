"""Declarative descriptions of the instances the harness can build.

A profile is the single source of truth for one throwaway instance: which
areas exist, which mock sensors each area has, and how those sensors behave
relative to occupancy. Every other module derives its output from it --
``mock_config`` renders the entities and devices, ``storage`` writes the
areas and floors, ``history`` synthesises sensor histories that match the
declared correlations, and a plugin (``harness.plugins``) points its
integration at the sensors. Change a profile and all of them follow.

Nothing here belongs to an integration: a profile describes a house, its
sensors and the people living in it. ``purpose`` names what a room is for
(``sleeping``, ``food_prep``, ``bathroom`` ...), which the household and the
environment use to decide who goes there and what the air does.

A profile with a ``household`` is lived in by people (``household.py``):
areas are occupied by whoever is in them, so the house empties when
everyone is out, sleep is quiet, and doors open as people pass. A profile
without one gives each area its own routine chain, the original model.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace

from .household import COUPLE, FAMILY, Household

#: Pulse triggers: someone walking in, or anyone crossing the threshold.
PULSE_ENTRY = "entry"
PULSE_CROSSING = "crossing"

#: How a binary channel's history is generated: a chain conditioned on
#: occupancy, a PIR's fixed-length detections, or an mmWave's presence.
MODEL_CHAIN = "chain"
MODEL_PIR = "pir"
MODEL_MMWAVE = "mmwave"
#: Household-driven models (each falls back to the chain without a
#: household): the front door lock, blinds, a light switch button, a PC's
#: power draw, and the phones on an access point.
MODEL_LOCK = "lock"
MODEL_COVER = "cover"
MODEL_BUTTON = "button"
MODEL_POWER = "power"
MODEL_WIFI = "wifi"
MODEL_DOOR = "door"
MODEL_APPLIANCE = "appliance"
MODEL_MEDIA = "media"
#: A sensor that covers only part of a stay: a PC in use at a desk, on while
#: the person is seated at it and off while they stand, fidget or do something
#: else (``history._desk_runs``). With a household; a chain without.
MODEL_DESK = "desk"
#: A pressure pad under one side of a bed (``history._pad_runs``): on while
#: that side's sleeper is in bed, asleep or lying awake. With a household.
MODEL_PAD = "pad"
#: A pressure sensor on a seat (``history._seat_runs``): on in short bursts
#: while someone sits, off whenever they get up or lean away, so it covers
#: only part of a stay. With a household.
MODEL_SEAT = "seat"

#: Floors an area can be on: id -> (name, level).
FLOORS: dict[str, tuple[str, int]] = {
    "ground_floor": ("Ground Floor", 0),
    "first_floor": ("First Floor", 1),
    "loft": ("Loft", 2),
}

#: What an appliance sensor is (``AreaSpec.appliances``), with a household.
APPLIANCE_KETTLE = "kettle"
APPLIANCE_OVEN = "oven"
APPLIANCE_DISHWASHER = "dishwasher"
APPLIANCE_LAMP = "lamp"
APPLIANCE_SCREEN = "screen"
#: A hob: its element cycles on and off every minute or so while someone is
#: cooking (``history._appliance_runs``), however often they step out.
APPLIANCE_HOB = "hob"
#: A washing machine and a tumble dryer: on for a cycle after someone loads
#: them, with nobody in the room (``history._appliance_runs``).
APPLIANCE_WASHER = "washer"
APPLIANCE_DRYER = "dryer"
#: Environmental physics (``environment.py``), with a household: CO2 that
#: builds and clears, heating-led temperature, shower-led humidity, and
#: daylight plus room lights.
MODEL_CO2 = "co2"
MODEL_TEMPERATURE = "temperature"
MODEL_HUMIDITY = "humidity"
MODEL_LIGHT = "light"


@dataclass(frozen=True, slots=True)
class NumericModel:
    """How a numeric sensor's readings differ between empty and occupied.

    With a household, ``occupied_mean`` is the reading for one person; more
    people push it further from ``empty_mean`` (two give 1.5 times the
    shift, three 1.75 times), as a crowded room is warmer and stuffier.

    Attributes:
        empty_mean: Mean reading while the area is empty.
        occupied_mean: Mean reading while one person is there.
        sd: Standard deviation applied to both means.
        decimals: Rounding applied to generated readings.
        awake_only: Only people awake count (light: a sleeper is in the
            dark). Otherwise sleepers count too (CO2 rises all night).
        minimum: Lowest value the helper accepts, when the means don't say
            (a count).
        maximum: Highest value the helper accepts, likewise.
    """

    empty_mean: float
    occupied_mean: float
    sd: float
    decimals: int = 1
    awake_only: bool = False
    minimum: float | None = None
    maximum: float | None = None

    def mean(self, awake: int, asleep: int) -> float:
        """The mean reading with this many people present.

        Args:
            awake: People there and awake.
            asleep: People there and asleep.

        Returns:
            The mean to draw a reading around.
        """
        people = awake if self.awake_only else awake + asleep
        if people <= 0:
            return self.empty_mean
        if people == 1:
            return self.occupied_mean
        scale = 2.0 * (1.0 - 0.5**people)
        return self.empty_mean + (self.occupied_mean - self.empty_mean) * scale


@dataclass(frozen=True, slots=True)
class ChannelSpec:
    """One class of mock sensor: how it is exposed, and how it behaves.

    ``p_active_occupied`` and ``p_active_empty`` are the correlation the
    generator aims for. The realised correlation drifts from them -- a sensor
    with a dwell time cannot track occupancy exactly -- so history generation
    measures what it actually produced and uses that as ground truth.

    Attributes:
        domain: Entity domain the mock entity lives in.
        device_class: Device class of the mock entity.
        unit: Unit of measurement, for numeric channels.
        active_states: States that mean the sensor is active.
        idle_state: State used when the channel is not active.
        p_active_occupied: Target P(active | area occupied).
        p_active_empty: Target P(active | area empty).
        mean_active_minutes: Average length of one active stretch, so that
            generated history has realistic dwell times rather than a state
            change every slot.
        numeric: Reading model for numeric channels, ``None`` for binary ones.
        p_active_asleep: Target P(active) while everyone there is asleep;
            ``None`` treats a sleeper like an empty room. Household
            profiles only.
        pulse_on: ``PULSE_ENTRY`` (a PIR catching someone walking in) or
            ``PULSE_CROSSING`` (a door opened on the way in or out), when
            the sensor also fires on movement through the area's
            threshold. Household profiles only.
        pulse_seconds: How long one pulse holds the sensor on.
        pulse_probability: Chance one crossing fires it (a door left open
            doesn't).
        model: ``MODEL_CHAIN``, ``MODEL_PIR`` or ``MODEL_MMWAVE``. For a
            PIR, ``p_active_*`` and ``mean_active_minutes`` describe
            someone moving about, not the sensor being on.
        trigger_rate: PIR triggers per minute per person moving.
        hold_seconds: How long one PIR detection holds it on.
        blind_seconds: How long a PIR is blind after a detection.
        release_seconds: How long an mmWave sensor stays on after the
            room empties (its "unoccupied delay").
        phantoms_per_hour: Brief false mmWave detections in an empty room.
        sleeper_dropouts_per_hour: mmWave losing a sleeper for a minute or
            few.
        extra_states: Other idle states the helper offers (a blind is
            ``closed`` or ``open``).
        activity: The household activity (a segment label such as ``"work"``)
            a partial-coverage sensor is tied to. Its stays are written to the
            truth as ``activity`` records so a grader can tell "at the desk
            with the sensor off" from "not at the desk".
        onset_share: For ``MODEL_DESK``, the chance the sensor is on at the
            start of a stay. The first on of a stay it missed comes late, if
            at all.
        use_share: For ``MODEL_SEAT``, the chance a stay long enough to sit
            through is one the seat is used in at all.
        min_stay_minutes: For ``MODEL_SEAT``, how long a stay must be before
            anyone sits.
    """

    domain: str
    device_class: str | None = None
    unit: str | None = None
    active_states: tuple[str, ...] = ("on",)
    idle_state: str = "off"
    p_active_occupied: float = 0.5
    p_active_empty: float = 0.02
    mean_active_minutes: float = 5.0
    numeric: NumericModel | None = None
    p_active_asleep: float | None = None
    pulse_on: str | None = None
    pulse_seconds: float = 0.0
    pulse_probability: float = 1.0
    model: str = MODEL_CHAIN
    trigger_rate: float = 1.5
    hold_seconds: float = 45.0
    blind_seconds: float = 15.0
    release_seconds: float = 30.0
    phantoms_per_hour: float = 0.0
    sleeper_dropouts_per_hour: float = 0.0
    extra_states: tuple[str, ...] = ()
    activity: str | None = None
    onset_share: float = 1.0
    use_share: float = 1.0
    min_stay_minutes: float = 0.0

    @property
    def is_numeric(self) -> bool:
        """Whether this channel produces numeric readings rather than states."""
        return self.numeric is not None

    def p_active(self, awake: int, asleep: int) -> float:
        """Target P(active) with this many people present.

        Each person awake is another chance to trip the sensor, so two
        people in a room keep a PIR busier than one. A room of sleepers is
        nearly still.

        Args:
            awake: People there and awake.
            asleep: People there and asleep.

        Returns:
            The stationary probability for the sensor's chain.
        """
        if awake == 1:
            return self.p_active_occupied
        if awake > 1:
            return 1.0 - (1.0 - self.p_active_occupied) ** awake
        if asleep > 0 and self.p_active_asleep is not None:
            return self.p_active_asleep
        return self.p_active_empty


# The channels a profile can ask for. Deliberately a useful subset rather than
# every InputType: one channel per distinct behaviour the pipeline treats
# differently (ground truth, session-shaped, transient, numeric).
CHANNELS: dict[str, ChannelSpec] = {
    "motion": ChannelSpec(
        domain="binary_sensor",
        device_class="motion",
        model=MODEL_PIR,
        # Someone is moving about for about half the time they are in a
        # room, in bouts of a few minutes; with more people awake, more.
        p_active_occupied=0.55,
        # A pet or a sunbeam now and then.
        p_active_empty=0.005,
        mean_active_minutes=3.0,
        # Rolling over in bed now and then.
        p_active_asleep=0.03,
        pulse_on=PULSE_ENTRY,
        pulse_probability=0.97,
        trigger_rate=1.5,
        hold_seconds=45.0,
        blind_seconds=15.0,
    ),
    # A 60 GHz presence sensor: sees people sitting still and sleepers
    # breathing, clears half a minute after the room empties, and has the
    # odd phantom (a fan, a curtain) and the odd dropout on a sleeper.
    "mmwave": ChannelSpec(
        domain="binary_sensor",
        device_class="occupancy",
        model=MODEL_MMWAVE,
        release_seconds=30.0,
        phantoms_per_hour=0.15,
        sleeper_dropouts_per_hour=0.3,
    ),
    # The same sensor with no phantom detections: a well-sited one whose
    # on-runs are nearly all someone really there, so a partial sensor beside
    # it (a desk) is a real share of its onsets rather than a sliver of
    # mostly empty-room noise.
    "mmwave_steady": ChannelSpec(
        domain="binary_sensor",
        device_class="occupancy",
        model=MODEL_MMWAVE,
        release_seconds=30.0,
        phantoms_per_hour=0.0,
        sleeper_dropouts_per_hour=0.3,
    ),
    # The same sensor with a long unoccupied delay, as users set to stop
    # lights going off on them: it holds a room for ten minutes after it
    # empties (#697).
    "mmwave_slow": ChannelSpec(
        domain="binary_sensor",
        device_class="occupancy",
        model=MODEL_MMWAVE,
        release_seconds=600.0,
        phantoms_per_hour=0.15,
        sleeper_dropouts_per_hour=0.3,
    ),
    "media": ChannelSpec(
        domain="media_player",
        active_states=("playing", "paused"),
        idle_state="off",
        model=MODEL_MEDIA,
        p_active_occupied=0.35,
        p_active_empty=0.02,
        mean_active_minutes=50.0,
        # Falling asleep to something.
        p_active_asleep=0.05,
    ),
    "appliance": ChannelSpec(
        domain="binary_sensor",
        device_class="power",
        model=MODEL_APPLIANCE,
        p_active_occupied=0.3,
        p_active_empty=0.06,
        mean_active_minutes=25.0,
    ),
    # A PC-in-use sensor: a presence channel that covers only part of the
    # time someone is working. It is on at 72% of the starts of a stay, and
    # while on-task it alternates seated blocks (about half an hour) with
    # time off it (standing, fidgeting, a call): 75% of the time, so gaps
    # of about ten minutes. It clears two minutes after they leave, the time
    # a lock screen takes. Tuned on a real Study (#798).
    "desk": ChannelSpec(
        domain="binary_sensor",
        device_class="occupancy",
        model=MODEL_DESK,
        activity="work",
        onset_share=0.72,
        p_active_occupied=0.75,
        mean_active_minutes=30.0,
        release_seconds=120.0,
    ),
    # A pressure pad under one side of the bed: index 1 is the left side, 2
    # the right. On while that side's sleeper is in bed, asleep or lying
    # awake on a tablet or the TV, where a PIR sees almost nothing. It takes
    # a minute to notice someone settle, clears a minute after they get up,
    # and now and then loses a sleeper who turns over for a few minutes.
    "bed_pad": ChannelSpec(
        domain="binary_sensor",
        device_class="occupancy",
        model=MODEL_PAD,
        activity="in_bed",
        release_seconds=60.0,
        sleeper_dropouts_per_hour=0.25,
    ),
    # Pressure sensors on seats: on for a few minutes at a time while someone
    # sits, off whenever they get up or shift, so each covers only part of a
    # stay (``p_active_occupied`` is the share of a used stay it is on for,
    # ``mean_active_minutes`` the length of a burst, ``use_share`` how many
    # stays it is used in at all). They clear within seconds of the weight
    # going.
    "sofa": ChannelSpec(
        domain="binary_sensor",
        device_class="occupancy",
        model=MODEL_SEAT,
        activity="on_sofa",
        p_active_occupied=0.6,
        mean_active_minutes=6.0,
        release_seconds=15.0,
        use_share=0.85,
        min_stay_minutes=8.0,
    ),
    "chair": ChannelSpec(
        domain="binary_sensor",
        device_class="occupancy",
        model=MODEL_SEAT,
        activity="in_chair",
        p_active_occupied=0.7,
        mean_active_minutes=10.0,
        release_seconds=15.0,
        use_share=0.5,
        min_stay_minutes=5.0,
    ),
    "toilet_seat": ChannelSpec(
        domain="binary_sensor",
        device_class="occupancy",
        model=MODEL_SEAT,
        activity="on_toilet",
        p_active_occupied=0.85,
        mean_active_minutes=2.5,
        release_seconds=5.0,
        use_share=0.7,
        min_stay_minutes=1.0,
    ),
    "door": ChannelSpec(
        domain="binary_sensor",
        device_class="door",
        # With a household, where the door rests (history._door_runs);
        # without, a chain.
        model=MODEL_DOOR,
        p_active_occupied=0.12,
        p_active_empty=0.04,
        mean_active_minutes=1.5,
        pulse_on=PULSE_CROSSING,
        pulse_seconds=25.0,
        pulse_probability=0.6,
    ),
    "window": ChannelSpec(
        domain="binary_sensor",
        device_class="window",
        p_active_occupied=0.1,
        p_active_empty=0.08,
        mean_active_minutes=45.0,
    ),
    # A plain ``binary_sensor`` with no device class, which a sensor picker
    # filtering by device class leaves out: the odd one every real home
    # has. Active when "on".
    "custom_binary": ChannelSpec(
        domain="binary_sensor",
        p_active_occupied=0.45,
        p_active_empty=0.03,
        mean_active_minutes=35.0,
    ),
    # Its numeric twin: an unclassed count that reads below 1 in an empty
    # area and above it in an occupied one (Area Occupancy Detection's
    # default active range for it starts at 1).
    "custom_numeric": ChannelSpec(
        domain="sensor",
        numeric=NumericModel(empty_mean=0.2, occupied_mean=3.1, sd=0.5),
    ),
    "temperature": ChannelSpec(
        domain="sensor",
        device_class="temperature",
        unit="°C",
        model=MODEL_TEMPERATURE,
        numeric=NumericModel(
            empty_mean=20.4, occupied_mean=21.6, sd=0.3, minimum=0.0, maximum=40.0
        ),
    ),
    "humidity": ChannelSpec(
        domain="sensor",
        device_class="humidity",
        unit="%",
        model=MODEL_HUMIDITY,
        numeric=NumericModel(
            empty_mean=45.0, occupied_mean=52.0, sd=2.0, minimum=0.0, maximum=100.0
        ),
    ),
    "illuminance": ChannelSpec(
        domain="sensor",
        device_class="illuminance",
        unit="lx",
        model=MODEL_LIGHT,
        numeric=NumericModel(
            empty_mean=6.0,
            occupied_mean=120.0,
            sd=25.0,
            decimals=0,
            awake_only=True,
            minimum=0.0,
            maximum=5000.0,
        ),
    ),
    "co2": ChannelSpec(
        domain="sensor",
        device_class="carbon_dioxide",
        unit="ppm",
        model=MODEL_CO2,
        numeric=NumericModel(
            empty_mean=450.0,
            occupied_mean=720.0,
            sd=45.0,
            decimals=0,
            minimum=300.0,
            maximum=5000.0,
        ),
    ),
    # A smart lock on the front door: unlocked while someone is home and up
    # in the day, locked overnight and whenever the house empties, and
    # unlocked for a moment at every coming and going.
    "lock": ChannelSpec(
        domain="lock",
        active_states=("unlocked",),
        idle_state="locked",
        model=MODEL_LOCK,
        p_active_occupied=0.4,
        p_active_empty=0.02,
        mean_active_minutes=30.0,
    ),
    # Motorised blinds: opened once someone is up, closed when someone goes
    # up for the night (bedroom) or at dusk (anywhere else). Moving takes
    # twenty seconds, which is all that counts as active.
    "cover": ChannelSpec(
        domain="cover",
        active_states=("opening", "closing"),
        idle_state="closed",
        extra_states=("open",),
        model=MODEL_COVER,
        p_active_occupied=0.02,
        p_active_empty=0.001,
        mean_active_minutes=0.4,
    ),
    # A wall switch for the lights, pressed on the way in after dark.
    "button": ChannelSpec(
        domain="event",
        model=MODEL_BUTTON,
        p_active_occupied=0.02,
        p_active_empty=0.0,
        mean_active_minutes=0.02,
        pulse_probability=0.6,
    ),
    # A smart plug under a desk: a PC drawing around 110 W while in use,
    # 2.5 W on standby, sometimes left on. Reported as it changes, as a
    # plug does, rather than on a clock.
    "power": ChannelSpec(
        domain="sensor",
        device_class="power",
        unit="W",
        model=MODEL_POWER,
        p_active_occupied=0.85,
        p_active_empty=0.03,
        p_active_asleep=0.05,
        mean_active_minutes=40.0,
        numeric=NumericModel(empty_mean=2.5, occupied_mean=110.0, sd=20.0),
    ),
    # A Wi-Fi access point's connected clients: the phones within its
    # reach (one downstairs, one up), counted as they come and go.
    "wifi_clients": ChannelSpec(
        domain="sensor",
        model=MODEL_WIFI,
        p_active_occupied=0.9,
        p_active_empty=0.0,
        mean_active_minutes=30.0,
        numeric=NumericModel(
            empty_mean=0.0, occupied_mean=1.0, sd=0.0, decimals=0, maximum=10.0
        ),
    ),
}


@dataclass(frozen=True, slots=True)
class OccupancySpec:
    """A daily occupancy routine, as the fraction of each hour spent occupied.

    History generation turns this into a two-state Markov chain per hour: the
    rate out of "occupied" comes from ``mean_visit_minutes`` and the rate into
    it is solved so the stationary occupancy matches ``hourly``. Visits
    therefore have realistic dwell times while the day still adds up to the
    routine asked for.

    Attributes:
        hourly: 24 occupancy fractions, index 0 = midnight local time.
        mean_visit_minutes: Average length of a single occupied stretch.
        weekend_scale: Multiplier applied to ``hourly`` on Saturday and Sunday.
    """

    hourly: tuple[float, ...]
    mean_visit_minutes: float = 35.0
    weekend_scale: float = 1.0

    def __post_init__(self) -> None:
        """Reject routines that are not a full day of valid fractions."""
        if len(self.hourly) != 24:
            raise ValueError(f"hourly needs 24 values, got {len(self.hourly)}")
        if any(not 0.0 <= value <= 1.0 for value in self.hourly):
            raise ValueError("hourly values must be fractions in [0, 1]")

    def fraction_at(self, hour: int, weekday: int) -> float:
        """Occupancy fraction for an hour, adjusted for the day of week.

        Args:
            hour: Local hour of day, 0-23.
            weekday: Python weekday, 0 = Monday.

        Returns:
            The occupancy fraction, clamped to [0, 1].
        """
        value = self.hourly[hour]
        if weekday >= 5:
            value *= self.weekend_scale
        return min(1.0, max(0.0, value))


def _routine(
    *, night: float, morning: float, day: float, evening: float
) -> tuple[float, ...]:
    """Build an hourly routine from four coarse parts of the day.

    Args:
        night: Fraction for 00:00-06:00.
        morning: Fraction for 06:00-09:00.
        day: Fraction for 09:00-17:00.
        evening: Fraction for 17:00-24:00.

    Returns:
        A 24-value tuple suitable for ``OccupancySpec.hourly``.
    """
    return (
        *(night,) * 6,
        *(morning,) * 3,
        *(day,) * 8,
        *(evening,) * 7,
    )


#: Never active: seeded idle all along, so it reads as never triggered.
FAULT_SILENT = "silent"
#: Unavailable: its entity starts offline (a repair after an hour); turn on
#: its ``<knob>_online`` helper to bring it back.
FAULT_OFFLINE = "offline"
#: Drops off the network now and then: unavailable for half a minute to ten
#: minutes, a couple of times a day (its ``_online`` helper is moved).
FAULT_DROPOUTS = "dropouts"
#: Sticks on for hours every few days, then recovers.
FAULT_STUCK = "stuck"
#: Flaps on and off every few seconds for a few minutes, a couple of times
#: a day (interference, a failing contact).
FAULT_FLAPPING = "flapping"
#: Reports nobody there for a few minutes at a time while the room is
#: occupied, about every other hour (an mmWave that loses someone sitting
#: still, or a flaky link). It never comes on when the room is empty.
FAULT_LOSES_PRESENCE = "loses_presence"

#: Also comes on by itself at fixed times every day, whoever is home (a TV
#: or radio on a timer): on top of its own use, for ``TIMER_SPANS``. What
#: away mode (#584) is meant to see through in an empty house.
FAULT_TIMER = "timer"
#: The local times a ``FAULT_TIMER`` sensor is on each day, as
#: ``(hour, minute, hour, minute)``: mid-morning and early afternoon, when
#: the family's house is often empty on weekdays.
TIMER_SPANS: tuple[tuple[int, int, int, int], ...] = ((9, 30, 11, 0), (13, 30, 15, 0))

#: Faults whose sensor needs an availability switch.
FAULTS_WITH_ONLINE = frozenset({FAULT_OFFLINE, FAULT_DROPOUTS})


@dataclass(frozen=True, slots=True)
class Fault:
    """A sensor that misbehaves on purpose.

    Attributes:
        channel: Channel name.
        index: 1-based index within the channel.
        kind: One of the ``FAULT_*`` kinds.
    """

    channel: str
    index: int
    kind: str


@dataclass(frozen=True, slots=True)
class AreaSpec:
    """One area in a profile.

    Attributes:
        slug: Identifier used for the HA area id and the mock entity prefix.
        name: Human-readable area name.
        purpose: What the room is for (``social``, ``food_prep``,
            ``bathroom``, ``sleeping``, ``passageway``, ``working``): what
            people do there and what its air does. Area Occupancy
            Detection's purposes, which it is configured with too.
        channels: Channel name to how many sensors of it to create.
        occupancy: The routine synthetic history is generated from when
            the profile has no household. Ignored when it has one: the
            area is then occupied by whoever's place matches its slug.
        adjacent: Slugs of adjacent areas, applied symmetrically.
        faults: Sensors that misbehave on purpose, to raise health issues.
        entrance: The way in and out of the house: with a household, its
            first door sensor is the front door, opening whenever someone
            leaves or comes home rather than as people pass through.
        devices: Sensors that share one physical device, as groups of
            ``"channel:index"`` (``("motion:1", "mmwave:1")`` is a combined
            PIR and mmWave sensor). Every other sensor is its own device.
        wifi_covers: The places whose phones its Wi-Fi access point sees,
            defaulting to the area itself.
        volume_m3: The room's volume, which sets how fast people raise its
            CO2 and humidity.
        appliances: What each of its appliance sensors is, by index
            (``APPLIANCE_*``), with a household; one not named is a chain.
        floor: The floor it is on, a key of ``FLOORS``, or ``None``. The
            integration builds floor-wide sensors from floors.
    """

    slug: str
    name: str
    purpose: str
    channels: dict[str, int]
    occupancy: OccupancySpec | None = None
    adjacent: tuple[str, ...] = ()
    faults: tuple[Fault, ...] = ()
    entrance: bool = False
    devices: tuple[tuple[str, ...], ...] = ()
    wifi_covers: tuple[str, ...] = ()
    volume_m3: float = 40.0
    appliances: tuple[str, ...] = ()
    floor: str | None = None

    def device_key(self, channel: str, index: int) -> str:
        """The device a sensor belongs to, as a key unique in the profile.

        Args:
            channel: Channel name.
            index: 1-based index within the channel.

        Returns:
            ``<slug>_device_<n>`` for a shared device, else the sensor's
            own ``<slug>_<channel>_<index>``.
        """
        for number, group in enumerate(self.devices, start=1):
            if f"{channel}:{index}" in group:
                return f"{self.slug}_device_{number}"
        return f"{self.slug}_{channel}_{index}"

    def fault(self, channel: str, index: int) -> str | None:
        """The fault a sensor has, if any.

        Args:
            channel: Channel name.
            index: 1-based index within the channel.

        Returns:
            ``FAULT_SILENT``, ``FAULT_OFFLINE`` or ``None``.
        """
        for fault in self.faults:
            if fault.channel == channel and fault.index == index:
                return fault.kind
        return None


@dataclass(frozen=True, slots=True)
class Profile:
    """A named set of areas to build an instance from.

    Attributes:
        name: Profile name, as passed to ``--profile``.
        description: One-line summary shown by ``harness profiles``.
        areas: The areas to create.
        household: The people who live there, or ``None`` for one routine
            chain per area.
    """

    name: str
    description: str
    areas: tuple[AreaSpec, ...] = field(default_factory=tuple)
    household: Household | None = None

    def __post_init__(self) -> None:
        """Reject areas that have nothing to generate occupancy from."""
        if self.household is None:
            for area in self.areas:
                if area.occupancy is None:
                    raise ValueError(
                        f"{self.name}: {area.slug} needs an occupancy routine "
                        "when the profile has no household"
                    )

    def area(self, slug: str) -> AreaSpec:
        """Return the area with this slug.

        Args:
            slug: The area slug to look up.

        Returns:
            The matching area spec.

        Raises:
            KeyError: If no area in the profile has that slug.
        """
        for area in self.areas:
            if area.slug == slug:
                return area
        raise KeyError(f"{self.name} has no area {slug!r}")


_LIVING_ROOM = AreaSpec(
    slug="living_room",
    name="Living Room",
    purpose="social",
    volume_m3=60.0,
    floor="ground_floor",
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
    occupancy=OccupancySpec(
        hourly=_routine(night=0.02, morning=0.25, day=0.2, evening=0.72),
        mean_visit_minutes=75.0,
        weekend_scale=1.4,
    ),
    adjacent=("hallway", "kitchen"),
    # One device with a PIR and an mmWave in it, which the integration
    # counts once.
    devices=(("motion:1", "mmwave:1"),),
    # The downstairs access point.
    wifi_covers=("living_room", "kitchen", "hallway", "study"),
    # A lamp on a smart plug, and the games console.
    appliances=(APPLIANCE_LAMP, APPLIANCE_SCREEN),
)

_KITCHEN = AreaSpec(
    slug="kitchen",
    name="Kitchen",
    purpose="food_prep",
    volume_m3=35.0,
    floor="ground_floor",
    channels={
        "motion": 2,
        "appliance": 3,
        "door": 1,
        "temperature": 1,
        "humidity": 1,
    },
    occupancy=OccupancySpec(
        hourly=_routine(night=0.01, morning=0.45, day=0.15, evening=0.4),
        mean_visit_minutes=20.0,
    ),
    adjacent=("hallway", "living_room"),
    # The dishwasher runs on after dinner, often in an empty kitchen.
    appliances=(APPLIANCE_KETTLE, APPLIANCE_OVEN, APPLIANCE_DISHWASHER),
)

_BATHROOM = AreaSpec(
    slug="bathroom",
    name="Bathroom",
    purpose="bathroom",
    volume_m3=12.0,
    floor="first_floor",
    # mmWave sees through the shower screen that blinds the PIR (#676).
    channels={"motion": 1, "mmwave": 1, "door": 1, "humidity": 1},
    occupancy=OccupancySpec(
        hourly=_routine(night=0.02, morning=0.3, day=0.06, evening=0.18),
        mean_visit_minutes=11.0,
    ),
    adjacent=("hallway",),
)

_BEDROOM = AreaSpec(
    slug="bedroom",
    name="Bedroom",
    purpose="sleeping",
    volume_m3=32.0,
    floor="first_floor",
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
)

_HALLWAY = AreaSpec(
    slug="hallway",
    name="Hallway",
    purpose="passageway",
    volume_m3=30.0,
    floor="ground_floor",
    # The front door (door 1) and its smart lock, a back door, and the
    # landing light switch.
    channels={"motion": 1, "door": 2, "lock": 1, "button": 1},
    occupancy=OccupancySpec(
        hourly=_routine(night=0.01, morning=0.12, day=0.05, evening=0.12),
        mean_visit_minutes=3.0,
    ),
    adjacent=("living_room", "kitchen", "bathroom", "bedroom"),
    entrance=True,
)

# The family's own rooms, which the five-area house has no sensors in.
_SMALL_BEDROOM = AreaSpec(
    slug="small_bedroom",
    name="Small Bedroom",
    purpose="sleeping",
    volume_m3=20.0,
    floor="first_floor",
    channels={"motion": 1, "door": 1, "temperature": 1},
    adjacent=("hallway",),
)

_BACK_BEDROOM = AreaSpec(
    slug="back_bedroom",
    name="Back Bedroom",
    purpose="sleeping",
    volume_m3=25.0,
    floor="first_floor",
    channels={"motion": 1, "media": 1, "door": 1, "co2": 1},
    adjacent=("hallway",),
)

_LOFT_ROOM = AreaSpec(
    slug="loft_room",
    name="Loft Room",
    purpose="sleeping",
    volume_m3=35.0,
    floor="loft",
    channels={
        "motion": 1,
        "media": 1,
        "appliance": 1,
        "door": 1,
        "co2": 1,
        "power": 1,
        "wifi_clients": 1,
    },
    adjacent=("hallway",),
    # The upstairs access point, in the loft.
    wifi_covers=("loft_room", "bedroom", "small_bedroom", "back_bedroom", "bathroom"),
    appliances=(APPLIANCE_SCREEN,),
)

_STUDY = AreaSpec(
    slug="study",
    name="Study",
    purpose="working",
    volume_m3=18.0,
    floor="ground_floor",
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
    adjacent=("hallway",),
    appliances=(APPLIANCE_SCREEN,),
)

# The couple's house (household.COUPLE): laid out and fitted out unlike the
# family's, so what is learned in one can be tested in the other. Two
# passageways, an open-plan room, an en suite reached only through the
# bedroom, a guest room that's nearly always empty, and a different mix of
# sensors: no mmWave downstairs, a PIR-only master bedroom with a day
# sleeper in it, and an mmWave-only en suite.
_COUPLE_AREAS = (
    AreaSpec(
        slug="hall",
        name="Hall",
        purpose="passageway",
        volume_m3=20.0,
        floor="ground_floor",
        channels={"motion": 1, "door": 1},
        adjacent=("living_kitchen", "wc", "landing"),
        entrance=True,
    ),
    AreaSpec(
        slug="living_kitchen",
        name="Living Kitchen",
        purpose="social",
        volume_m3=90.0,
        floor="ground_floor",
        channels={"motion": 2, "media": 1, "appliance": 3, "door": 1, "temperature": 1},
        adjacent=("hall",),
        appliances=(APPLIANCE_KETTLE, APPLIANCE_OVEN, APPLIANCE_DISHWASHER),
    ),
    AreaSpec(
        slug="wc",
        name="WC",
        purpose="bathroom",
        volume_m3=4.0,
        floor="ground_floor",
        channels={"motion": 1, "door": 1},
        adjacent=("hall",),
    ),
    AreaSpec(
        slug="landing",
        name="Landing",
        purpose="passageway",
        volume_m3=15.0,
        floor="first_floor",
        channels={"motion": 1},
        adjacent=("hall", "bedroom", "office", "guest_room"),
    ),
    AreaSpec(
        slug="bedroom",
        name="Bedroom",
        purpose="sleeping",
        volume_m3=36.0,
        floor="first_floor",
        channels={"motion": 1, "media": 1, "door": 1, "temperature": 1},
        adjacent=("landing", "ensuite"),
    ),
    AreaSpec(
        slug="ensuite",
        name="En Suite",
        purpose="bathroom",
        volume_m3=8.0,
        floor="first_floor",
        # Presence only: the PIR was moved out when it kept missing showers.
        channels={"mmwave": 1, "door": 1, "humidity": 1},
        adjacent=("bedroom",),
    ),
    AreaSpec(
        slug="office",
        name="Office",
        purpose="working",
        volume_m3=16.0,
        floor="first_floor",
        channels={"motion": 1, "mmwave": 1, "appliance": 1, "door": 1, "power": 1},
        adjacent=("landing",),
        devices=(("motion:1", "mmwave:1"),),
        appliances=(APPLIANCE_SCREEN,),
    ),
    AreaSpec(
        slug="guest_room",
        name="Guest Room",
        purpose="sleeping",
        volume_m3=22.0,
        floor="first_floor",
        channels={"motion": 1, "door": 1},
        adjacent=("landing",),
    ),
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
            AreaSpec(
                slug="living_room",
                name="Living Room",
                purpose="social",
                channels={"motion": 1},
                occupancy=OccupancySpec(
                    hourly=_routine(night=0.02, morning=0.25, day=0.2, evening=0.7),
                    mean_visit_minutes=60.0,
                ),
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
PROFILES["couple-nosleep"] = replace(
    PROFILES["couple"],
    name="couple-nosleep",
    description="The couple profile with nobody's sleep tracked.",
    household=replace(
        COUPLE,
        people=tuple(replace(person, sleep_sensor=None) for person in COUPLE.people),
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


def _with_area(
    base: str,
    area: AreaSpec,
    name: str,
    description: str,
    *,
    household: Household | None = None,
) -> Profile:
    """Profile ``base`` with the area of ``area``'s slug swapped for ``area``.

    Args:
        base: The profile to start from.
        area: The area that replaces the one with its slug.
        name: The new profile's name.
        description: The new profile's description.
        household: A household to live in it instead of the base's.
    """
    profile = PROFILES[base]
    return replace(
        profile,
        name=name,
        description=description,
        areas=tuple(area if a.slug == area.slug else a for a in profile.areas),
        household=household if household is not None else profile.household,
    )


def _in_bed_awake(household: Household, minutes: float, *slugs: str) -> Household:
    """``household`` with some people lying in bed awake before sleep."""
    return replace(
        household,
        people=tuple(
            replace(p, bed_screen_minutes=minutes) if p.slug in slugs else p
            for p in household.people
        ),
    )


PROFILES["family-desk"] = _with_area(
    "family",
    _STUDY_DESK,
    "family-desk",
    "The family profile with a PC-in-use sensor at the Study desk, on at "
    "72% of work stays' starts and off while they stand or fidget, beside "
    "the PIR and a short-delay mmWave. The parent who works there does so "
    "about two weekdays in five.",
)
PROFILES["family-desk-nopir"] = _with_area(
    "family",
    _STUDY_DESK_NO_PIR,
    "family-desk-nopir",
    "family-desk without the Study's PIR: the PC-in-use sensor and one "
    "room-wide mmWave, as in a real Study.",
)
# The couple's Office, where Tom works every weekday: the same desk beside the
# Office's combined PIR and mmWave, for a dense run of work stays.
PROFILES["couple-desk"] = _with_area(
    "couple",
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
PROFILES["couple-desk-nopir"] = _with_area(
    "couple",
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
PROFILES["couple-desk-nopir-steady"] = _with_area(
    "couple",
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

# Pressure pads under each side of the parents' bed, and the parents lying in
# bed awake on a tablet or the TV before sleep (about 45 minutes): the
# evenings a bedroom PIR sees almost nothing of and a pad sees all of. The
# household's evenings change with it, so unlike the desk variants these
# aren't the base profile's other rooms byte for byte.
PROFILES["family-pads"] = _with_area(
    "family",
    replace(_BEDROOM, channels={**_BEDROOM.channels, "bed_pad": 2}),
    "family-pads",
    "The family profile with a pressure pad under each side of the parents' "
    "bed (bedroom_bed_pad_1 left, _2 right), and the parents lying in bed "
    "awake on a tablet before sleep.",
    household=_in_bed_awake(FAMILY, 45.0, "alex", "sam"),
)
# The couple's bedroom has a PIR and no mmWave, so a sleeper is seen only by
# the pad; and a partner on nights leaves one side empty.
_COUPLE_BEDROOM = PROFILES["couple"].area("bedroom")
PROFILES["couple-pads"] = _with_area(
    "couple",
    replace(_COUPLE_BEDROOM, channels={**_COUPLE_BEDROOM.channels, "bed_pad": 2}),
    "couple-pads",
    "The couple profile with a pressure pad under each side of the bed "
    "(bedroom_bed_pad_1 left, _2 right). The nurse's night shifts leave the "
    "other side to sleep alone; both lie awake on a tablet before sleep.",
    household=_in_bed_awake(COUPLE, 40.0, "priya", "tom"),
)

# The family's bathroom as most homes have it: a PIR and a door, with no
# mmWave to hold the room. Someone washing, bathing or sitting is still, so the
# PIR goes quiet while they are in, and the door is shut behind them (about
# nine stays in ten): the only thing saying someone is there is a closed door.
# Only the bathroom's own sensors change (dropping the mmWave moves the
# bathroom's random stream along), so every other room is `family`'s byte for
# byte.
_FAMILY_BATHROOM = PROFILES["family"].area("bathroom")
PROFILES["family-bathroom-pir"] = _with_area(
    "family",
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
_UTILITY = AreaSpec(
    slug="utility",
    name="Utility Room",
    purpose="working",
    volume_m3=9.0,
    floor="ground_floor",
    channels={"motion": 1, "appliance": 2},
    adjacent=("kitchen",),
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
PROFILES["family-hob"] = _with_area(
    "family",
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
PROFILES["family-mmwave-stuck"] = _with_area(
    "family",
    replace(
        _FAMILY_LIVING_ROOM,
        faults=(*_FAMILY_LIVING_ROOM.faults, Fault("mmwave", 1, FAULT_STUCK)),
    ),
    "family-mmwave-stuck",
    "The family profile with the living room mmWave (living_room_mmwave_1) "
    "stuck on for two to eight hours about every third day, empty room or not.",
)
PROFILES["family-mmwave-drops"] = _with_area(
    "family",
    replace(
        _FAMILY_LIVING_ROOM,
        faults=(*_FAMILY_LIVING_ROOM.faults, Fault("mmwave", 1, FAULT_LOSES_PRESENCE)),
    ),
    "family-mmwave-drops",
    "The family profile with the living room mmWave (living_room_mmwave_1) "
    "reporting nobody there for two to ten minutes, about every other hour "
    "the room is occupied.",
)

DEFAULT_PROFILE = "house"


def get_profile(name: str) -> Profile:
    """Look up a profile by name.

    Args:
        name: Profile name.

    Returns:
        The matching profile.

    Raises:
        SystemExit: If the name is not a known profile, with the list of
            names that are.
    """
    try:
        return PROFILES[name]
    except KeyError:
        known = ", ".join(sorted(PROFILES))
        raise SystemExit(f"unknown profile {name!r}; available: {known}") from None


def entity_id(area: AreaSpec, channel: str, index: int) -> str:
    """Entity id of one mock sensor.

    Args:
        area: The area the sensor belongs to.
        channel: Channel name, a key of ``CHANNELS``.
        index: 1-based index within the channel.

    Returns:
        The full entity id, e.g. ``binary_sensor.living_room_motion_1``.
    """
    spec = CHANNELS[channel]
    return f"{spec.domain}.{area.slug}_{channel}_{index}"


def area_entities(area: AreaSpec) -> dict[str, list[str]]:
    """Every mock entity of an area, grouped by channel name.

    Args:
        area: The area to enumerate.

    Returns:
        Channel name to the entity ids created for it, in index order.
    """
    return {
        channel: [entity_id(area, channel, i + 1) for i in range(count)]
        for channel, count in area.channels.items()
        if count > 0
    }
