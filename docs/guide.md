# Guide

`harness` builds throwaway Home Assistant instances for testing an
integration against a real Home Assistant, rather than against the mocks a
unit test provides.

It builds a house (mock devices in areas, a family living in it, their
history lived through Home Assistant) and installs whichever integrations it
is asked to.

Each instance is one directory under `instances/`, in the directory you run
from, containing a generated `configuration.yaml`, a seeded `.storage`, the
logs and a `harness.json` recording how it was built. Destroying it is a
single recursive delete.

## Quick start

```bash
uv run harness new                                  # plain Home Assistant, started
uv run harness new --name home --profile house      # five areas, 14 days lived
uv run harness new --name rel --with aod@latest     # an occupancy source, and a house for it
uv run harness new --name mine --profile house --with path/to/custom_components/my_thing
uv run harness profiles
```

`new` and `start` print the instance's URL, its login and a bearer token.
The instance listens on a free port, so several can run at once.

## Integrations, sources and plugins

### Choosing what to install

`--with` picks an integration and where its code comes from. Repeat it for
more than one:

| `--with` | Installs |
| --- | --- |
| `<plugin>` | The checkout you are running from if it holds the integration, else the newest release. |
| `<plugin>@local` | That checkout, linked: edits show on the next restart. |
| `<plugin>@latest` / `@pre` | The newest release / the newest release of any kind, pinned to its tag. |
| `<plugin>@<tag>` | That release. |
| `<plugin>@ref:<git ref>` | A git ref of the checkout, extracted. |
| `<plugin>@/path` | That directory, linked. |
| `path/to/custom_components/my_thing` | Any integration, linked as it is. The harness doesn't configure it: add it through the UI. |
| `none` | No integration. |

On its own the harness builds plain Home Assistant. The house is made of
parts, installed when asked for: `household` (the people, and what `--profile`
chooses), which is built on `devices` (rooms and mock sensors), which is built
on `backfill` (the days of history). `--profile` installs them, as does a
plugin that requires a house, like `aod`, which then gets the `house` profile.
A path to an integration gets no house unless `--profile` is given.

Without `--with`, `new` installs what the `pyproject.toml` in the directory
you run from lists under `[tool.harness] integrations`, if anything.
Releases come from the GitHub API (set `GITHUB_TOKEN` to lift its hourly
limit), from the plugin's release asset when there is one, and are cached
under `~/.cache/harness/releases/`. Each instance records every
integration's source and version, so `restore` reinstalls the same code.

### Plugins

A plugin tells the harness how to set an integration up for a profile: which
config entries to write before the first start, how to tell it has finished
setting up, which entity `score` grades per area, and any options or
commands of its own. Its `requires` names the parts it is built on, by default
`("household",)`. It is a `harness.plugins.Plugin` subclass, found by name
in this order (later wins):

1. the bundled ones (`aod`, and the parts above);
2. the `harness.plugins` entry-point group of installed packages;
3. `[tool.harness.plugins]` in the project's `pyproject.toml`.

A reference is `module:attribute`, or `path/to/file.py:attribute` for a file
that isn't an installed package, relative to the project.

Running `harness` in a project runs its plugins, as running its tests would,
so only run it in a project you trust.

### Your own houses

A plugin's `profiles()` adds houses to `new --profile` and `harness profiles`.
Keep a description of a real home outside any public repository: it says when
the house is empty.

```toml
[tool.harness.plugins]
home = "~/harness/home.py:plugin"
```

```python
from dataclasses import replace

from harness.plugins import Plugin
from harness.profiles import PROFILES, Profile


class Home(Plugin):
    name = "home"

    def profiles(self) -> list[Profile]:
        return [replace(PROFILES["couple"], name="home", description="Our house")]


plugin = Home
```

A house can also have its own people. `Person.plan` gives someone their own
day in place of a role's (the plan is the whole day: no routine is added to
it), `Person.weights` says where they spend their time, and a pet with
`follows` keeps company with whoever is at home, staying out of the
household's `shut_to_pets` rooms. An `Out` labelled `WITH_PETS` (a night at
friends) takes those pets along.

A profile's name must not be one the harness already has. The `aod` plugin and
the rest work with it as with any other.

### The bundled `aod` plugin

[Area Occupancy Detection](https://github.com/Hankanman/Area-Occupancy-Detection),
configured for the profile: one area per room pointed at its mock sensors,
and the household's people set up for sleep detection. Installed next to your
integration (`--with aod@latest --with path/to/yours`), the house comes with
`binary_sensor.<area>_occupancy_status` for each room. It writes entry
versions 20 and 21 (releases from 2026.11 on) and refuses others.

## Commands

| Command | What it does |
| --- | --- |
| `new` | Create an instance, [backfill](#backfill) its history through Home Assistant, and start it. `--with` to choose what to install, `--no-start` to only build it, `--detach` to leave it running in the background. |
| `start` | Start an existing instance. |
| `stop` | Stop it, waiting for a clean shutdown. |
| `simulate` | Drive a running instance's sensors in real time. `--hours`, `--speed`, `--seed`. See [Live simulation](#live-simulation). |
| `score` | Grade an occupancy entity per area against the truth. See [Scoring](#scoring). |
| `snapshot` | Save an instance's lived history as one file. See [Snapshots](#snapshots). |
| `restore` | Restore a snapshot, backfill the time since it last lived, and start it. `--force`, `--port`, `--no-catch-up`, `--no-start`, `--detach`. |
| `snapshots` | List the saved snapshots. |
| `info` | Print what an instance is and whether it is running. |
| `destroy` | Stop and delete it. |
| `profiles` | List the available profiles. |
| `plugins` | List the integrations the harness can set up. |
| `tui` | Open the [terminal UI](#terminal-ui). `--root` to look for instances somewhere other than `./instances`. |

Build options for `new`: `--with`, `--profile`, `--days`, `--seed`,
`--until`, `--time-zone`, `--port`, `--no-frontend`, `--force`, `--seed-db`
(only with a plugin that can write history into its integration's store).

## Terminal UI

`harness tui` is a dashboard over the commands above, for the instances under
`./instances`. The list on the left shows each one's state, profile and whether
its live simulation is running; the tabs on the right follow the highlighted one:

| Tab (key) | Shows |
| --- | --- |
| Overview (`1`) | What the instance is, and the plugins available. |
| Log (`2`) | Home Assistant's log, following as it grows. |
| Entities (`3`) | Every entity's state, live, with a filter for id, name or state. |
| Simulation (`4`) | Whether it is simulating, with start and stop, and the simulator's log. |
| Snapshots (`5`) | The saved snapshots; take one of the highlighted instance or restore one into a new instance. |
| Score (`6`) | Run `score` (optionally the last N hours, or an `--entity` template) and read the table. |
| Activity (`7`) | The output of everything the UI has run. |

| Key | Does |
| --- | --- |
| `n` | Build a new instance (a form: name, profile, days, time zone, integrations). |
| `s` / `x` | Start / stop the highlighted instance. |
| `R` | Restart it (stop, then start), keeping its live simulation if it had one. |
| `p` | Turn its live simulation on or off. |
| `t` | Snapshot it (it is stopped for the copy, then started again). |
| `u` | Restore the highlighted snapshot into a new instance. |
| `c` | Score it, with what the Score tab's fields say. |
| `d` | Destroy it, after confirming. |
| `o` | Open it in the browser (login `dev` / `devpassword`). |
| `:` | Run any harness command, such as one a plugin adds. |
| `r` / `q` | Refresh / quit. Instances keep running when you quit. |

Every control shows its key in its own label: the tab numbers, the button and
dialog labels, the field placeholders and the titles of the lists and logs. The
keys that move the keyboard to a widget are `i` (the instance list), `/` (the
entity filter), `e` (the entities), `g` (the snapshots), `h` and `m` (the score
tab's hours and entity), and `l` (the visible tab's log, to scroll it). `Esc`
leaves any of them for the instance list; typing in a field never triggers the
action keys.

Every action runs the same command you would type (`harness start --dir ...`) in
a child process, so it behaves exactly as the command line does, and its output
is on the Activity tab. Keys that can't apply to the highlighted instance are
greyed out in the footer.

## Profiles

A profile declares which areas exist, which mock sensors each has, and how
those sensors behave relative to occupancy. It is the single source of truth
for an instance: the generated YAML, the seeded config entry and the
synthesised history are all derived from it, so adding a channel to a profile
adds it in all three places.

| Profile | Contents |
| --- | --- |
| `minimal` | One social area, motion only. Fastest to boot. |
| `single` | One area with every channel. For sensor-group and preview work. |
| `house` | Five adjacent areas covering every purpose, lived in by the [household](#the-household). The default. |
| `showcase` | The house with misbehaving sensors, for the Occupancy page (see [Faults](#faults)): one never fires, one is offline (turn on `input_boolean.mock_bedroom_window_1_online` to bring it back), one drops out, one sticks on and one flaps. Pair with `--days 30` and `simulate`. |
| `family` | Nine areas, one for every room the household uses (the three children's bedrooms and the study as well), with away mode pointed at the household's vacation switch. |
| `family-desk` | `family` with a [PC-in-use sensor](#what-the-sensors-do) (`binary_sensor.study_desk_1`) at the Study desk, beside the PIR and a 30 s mmWave (`study_mmwave_1`) in place of the slow one. Every other room is `family`'s, byte for byte. The parent who works there does so about two weekdays in five. |
| `family-desk-nopir` | `family-desk` without the Study's PIR: the desk and one room-wide mmWave, as in a real Study. About a quarter of the mmWave's onsets in a work stay have nothing else on, the case that a partial-coverage sensor vetoing a lone onset (#798) fails. |
| `couple-desk` | `couple` with the same desk in the Office (`binary_sensor.office_desk_1`), where the partner works from home every weekday: a dense run of work stays. |
| `couple-desk-nopir` | `couple-desk` without the Office's PIR: the desk (`binary_sensor.office_desk_1`) and one room-wide mmWave (`office_mmwave_1`), so no PIR-kind channel exists. The mmWave's phantom detections in the empty room (about 650 in 180 days) are most of its onsets, so the desk is on at about one in five of them. |
| `couple-desk-nopir-steady` | `couple-desk-nopir` with a phantom-free mmWave (`office_mmwave_steady_1`, channel `mmwave_steady`): the desk is on at about half of the mmWave's onsets (three in four of the work stays', the rest being the dog, which it still sees, and the Office used outside work). |
| `family-pads` | `family` with a pressure pad under each side of the parents' bed (`binary_sensor.bedroom_bed_pad_1` left, `_2` right), and the parents lying in bed awake on a tablet for about 45 minutes before sleep. The household's evenings change with it, so the other rooms are not `family`'s byte for byte. |
| `family-bathroom-pir` | `family` with the bathroom's mmWave removed, leaving a PIR (`binary_sensor.bathroom_motion_1`), a door (`bathroom_door_1`) and humidity. Someone washing or sitting is still, so the PIR goes quiet while they are in, and the door is shut behind them (about nine stays in ten) and never left shut in an empty bathroom: a closed door is the only evidence of someone in a quiet room, about 60% of the time the bathroom is occupied. Every other room is `family`'s byte for byte. |
| `family-laundry` | `family` with a utility room off the kitchen (`utility`): a PIR (`binary_sensor.utility_motion_1`), a washing machine (`utility_appliance_1`) and a dryer (`utility_appliance_2`), device class power. A parent washes on their days at home (the school-run parent Monday, Wednesday and Friday, the other on Saturday): loads the washer mid-morning, moves the wash to the dryer an hour and a half later and takes it out an hour and three quarters after that, six minutes a visit. The machines run (55-85 min and 70-100 min) with nobody in the room. The parents' days change with it, so the rooms they use and the study are not `family`'s byte for byte; the children's bedrooms and the loft are. |
| `family-seats` | `family` with pressure sensors on seats: the living room sofa (`binary_sensor.living_room_sofa_1`), the bathroom's toilet seat (`bathroom_toilet_seat_1`) and the kitchen's dining chair (`kitchen_chair_1`). Each is on for a few minutes at a time while someone sits and covers only part of a stay. Every other sensor and room is `family`'s byte for byte. |
| `family-damp-bathroom` | `family` with a bathroom that is always damp: its humidity sits 16 points above a dry room's (about 68% with nobody in, higher with someone), so high humidity says nothing about a shower. Its truth records each shower and bath (`showering`, `bathing`), and everything else is a short visit, so you can see whether an integration mistakes a visit for a wash (`score --washing`). Only the bathroom's humidity changes: every other room is `family`'s byte for byte. |
| `family-hob` | `family` with a hob in the kitchen (`binary_sensor.kitchen_appliance_4`, device class power): its element cycles on for 20 s to 2 min and off for 10 to 60 s through the forty minutes of cooking before dinner, while the cook (Alex on weekends, Sam on weekdays) steps out to the living room once or twice for five to nine minutes, leaving it going. The cooks' evenings change with it, so the rooms they use (kitchen, living room, hallway, bathroom, bedroom) are not `family`'s byte for byte; the children's rooms and the study are. |
| `family-mmwave-stuck` | `family` with the living room mmWave (`binary_sensor.living_room_mmwave_1`) stuck on for two to eight hours about every third day, empty room or not. Everything else is `family` byte for byte. |
| `family-mmwave-drops` | `family` with the same mmWave reporting nobody there for two to ten minutes, about every other hour the room is occupied. Everything else is `family` byte for byte. |
| `couple-pads` | `couple` with the same pair of pads. The bedroom has a PIR and no mmWave, so only the pad sees a sleeper, and the nurse's night shifts leave the other side to sleep alone. |

Each household's people, rooms and profiles are in one file under
`harness/house/families/`; what they are made of is in `harness/house/`, and
`harness.profiles` offers both. A room is a `Room`, fitted with sensors by
`Room.fitted`. Adding a profile is a `Profile` entry in a household's
`PROFILES`; adding a sensor class is a `ChannelSpec` in `CHANNELS`; a
misbehaving sensor is a `Fault` on its area (`silent` or `offline`). Faults
live in their own profile so `house` stays a clean baseline.

### The household

`house`, `showcase` and `family` are lived in by a family of five
(`harness/house/families/family.py`): two working parents, a five-year-old at primary
school, an eleven-year-old at secondary school, and a nineteen-year-old at
university with a part-time job. The harness models the people, not the rooms:

- **Their days.** One parent commutes three days a week and works from home
  in the study on the other two. The other does the school run, works school
  hours three days a week and collects the five-year-old on the way home.
  The eleven-year-old takes the bus, with football club on Wednesdays and
  Saturday mornings. The student's lectures move around the week; they work
  Friday-evening and Saturday shifts, go out on Friday and Saturday nights,
  and sometimes stay over at a friend's.
- **Things done together.** The school run, family dinner, the
  five-year-old's bath and story (with whichever grown-up is in), a
  Sunday afternoon out, a visit to the grandparents, the parents' night out
  with the student babysitting.
- **The calendar.** English school terms and half terms, university terms,
  Christmas and Boxing Day, the odd sick day, and a weekend away about
  one week in six, which the student joins about a third of the time.
- **The house empty.** Most Monday, Tuesday and Thursday daytimes, whenever the
  family goes out together, and a weekend away. On a weekend away vacation
  mode goes on only when everyone has gone. If the student stays behind, it
  stays off, and the house can still end up empty overnight if they stay out.
- **Time at home.** Between fixed points (getting up, breakfast, dinner,
  bed) people move between rooms weighted by who they are and the time of
  day, through the hallway. The student lives in the loft room, the
  eleven-year-old in their bedroom; the five-year-old sometimes climbs into
  the parents' bed before dawn, and the parents get up in the night.

- **Visitors.** A cleaner on Thursday mornings, while the house is
  otherwise empty; grandparents some Sunday afternoons; the children's
  friends. They occupy rooms and trip sensors like anyone, but have no
  phone on the household's trackers, no person entity and no sleep sensor,
  so a cleaner is a house full of evidence with every phone saying nobody's
  home (#735).
- **A cat.** Asleep on a bed or the sofa most of the day, in the kitchen at
  feeding times, out some nights. It is never occupancy, but a PIR catches it
  walking in and while it prowls, and an mmWave sometimes sees it.

An area is occupied by whoever's place matches its slug. A room the profile
has no area for (the children's rooms in `house`) is still home, just
unseen, as in a real house where not every room has a sensor.

### What the sensors do

Sensors respond to what the people in their area are doing, as the hardware
would:

- **Doors** rest where a household leaves them, which matters because open
  counts as evidence: the bathroom door is shut while someone's in and open
  otherwise, bedroom doors are shut while someone sleeps (and some days left
  shut), the study door is shut for calls, and the front door is shut except
  at comings and goings. A shut door opens for a moment as anyone passes.
- **Appliances** are what they are: a kettle at breakfast, the oven for the
  forty minutes the cook spends before dinner, a dishwasher that runs on
  for two hours after dinner (often in an empty kitchen), a lamp while
  someone's up after dark, a console or monitor while someone's at it.
- **Media** follows visits, likelier in the evening, paused for a quick trip
  out, now and then left playing to an empty room, sometimes fallen asleep
  to in a bedroom.
- **The front door lock** is unlocked while someone's up in the day, locked
  overnight and whenever the house empties, and unlocked for a moment at
  every coming and going.
- **Blinds** open once someone's up (or with the daylight, downstairs) and
  close when someone goes up for the night, or at dusk. Moving takes twenty
  seconds, which is all the integration counts.
- **A light switch button** (an `event` entity) is pressed on walking into a
  dark room whose light is off.
- **Power** is a smart plug under a desk: about 110 W while the PC is in use,
  2.5 W on standby, reported as it changes.
- **Wi-Fi clients** count the phones within reach of an access point (one
  downstairs, one in the loft).
- **The environment** is physics, a minute at a time (`harness/history/environment.py`):
  CO2 breathed into the room's volume and cleared by air changes (a shut
  bedroom with two sleepers passes 2000 ppm), temperature led by the heating
  schedule and the weather, humidity spiking with a shower and decaying over
  half an hour, and light from the sun's height, the day's cloud and the
  blinds, plus the room light.

### Motion: PIR and mmWave

### Motion: PIR and mmWave

The two kinds of motion sensor behave differently, and the integration
treats them differently: it gives the motion timeout only to sensors whose
"on" stretches are short (a median under 120 s), and treats the rest as
presence sensors. The harness models each as the hardware behaves:

- **PIR** (`motion`): people in a room alternate between moving about and
  sitting still, busier with more people awake, almost still when asleep.
  While someone moves, the PIR is triggered at random. Like most Zigbee
  PIRs, each detection holds it on for 45 s, then it is blind for 15 s. It
  also fires as someone walks in. Its "on" stretches are all 45 s, and it
  catches someone in the room only a third of the time (5-9% in a
  bedroom at night), which is the gap the motion timeout bridges.
- **mmWave** (`mmwave`, device class `occupancy`): on for as long as anyone
  is in the room, sitting still or asleep, and clears 30 s after they go.
  It has the odd phantom detection in an empty room (a fan, a curtain) and
  the odd dropout on a sleeper.
- **mmWave without phantoms** (`mmwave_steady`): the same sensor with no
  phantom detections in an empty room, so nearly every on-run is someone (or
  the dog) really there. `couple-desk-nopir-steady` uses it.
- **mmWave with a long unoccupied delay** (`mmwave_slow`): the same, holding
  the room for ten minutes after it empties, as users set to stop lights
  going off on them (#697).
- **PC in use** (`desk`, device class `occupancy`): a presence channel that
  covers only part of a stay. Only during stays labelled "work", it is on at
  the start of 72% of them (within 15 s) and otherwise comes on at least five
  minutes in, if at all. While on-task it alternates seated blocks (about 30
  minutes) with time off the desk, standing or fidgeting or on a call, about
  25% of the time, and it clears two minutes after they leave. The room's
  PIR and mmWave see them throughout, which is the point: it is on while the
  room is occupied only some of the time. Tune it with `onset_share`,
  `p_active_occupied`, `mean_active_minutes` and `release_seconds` on its
  `ChannelSpec`. `family-desk`, `family-desk-nopir` and `couple-desk` carry it.
- **Seat pressure sensors** (`sofa`, `chair`, `toilet_seat`, device class
  `occupancy`): on in short bursts while someone sits (about six minutes on
  the sofa, ten on a chair, two and a half on the toilet seat), off whenever
  they get up or shift, so each covers part of a stay: roughly half the
  occupied time of a living room, a third of a kitchen's, 60% of a
  bathroom's. Each is used in a share of the stays long enough to sit through
  (85% for the sofa, 50% for the chair, 70% for the toilet seat), clears
  within seconds of the weight going, and ignores a pet. `family-seats`
  carries them.
- **Bed pads** (`bed_pad`, two per bed, device class `occupancy`): index 1 is
  the left side, 2 the right, in the order the household lists the people who
  sleep there. Each is on only while the person on its side is in bed, asleep
  or lying awake (`Person.bed_screen_minutes`, on a tablet or the TV). A
  partner on nights leaves their side off while the other's is on; a child
  who climbs in presses neither. A pad notices someone settling within a
  minute, clears a minute after they get up, and now and then loses a sleeper
  who turns over, for a few minutes. Someone lying awake barely moves, so the
  room's PIR sees almost none of it (it fires once as they walk in), while the
  mmWave and the pad see all of it. `family-pads` and `couple-pads` carry it.

mmWave is where real homes put it: the living room (alongside its PIRs),
the bathroom (where a shower screen blinds the PIR, #676), the parents'
bedroom (sleepers, #734) and, slow, the study. The children's rooms have
PIRs only. `tests/test_harness_household.py` holds every motion sensor to
the integration's own PIR-or-presence rule.

The living room's first PIR and its mmWave are one device, a multisensor,
which the integration counts once.

Every decision is a function of the seed and the date alone, so any window of
the timeline agrees with any other. That keeps the backfill, a snapshot's
catch-up and each day of the live simulation continuous.

The household also gets the devices a real family has:

| Entity | Over | What it says |
| --- | --- | --- |
| `person.<name>` | their phone's tracker | Home Assistant's own person. The five-year-old has no phone, so theirs stays `unknown`. |
| `device_tracker.<name>_phone` (template) | `input_boolean.mock_person_<name>_phone_home` | Home or away, a few minutes late: a departure is noticed 2-6 minutes after it happens, an arrival 0-2 minutes after, and a trip shorter than that not at all. |
| `binary_sensor.<name>_asleep` (template) | `input_boolean.mock_person_<name>_asleep` | A bed sensor or watch: on 5-20 minutes after they fall asleep, off a few minutes after they wake, and still on through a short wake in the night, so someone on their way to the loo is still "asleep" in bed. Sam, Mia and Leo. |
| `sensor.<name>_sleep_confidence` (template) | `input_number.mock_person_<name>_sleep_confidence` | A phone sleep app: the same view, as a 0-100 reading every ten minutes. Alex and Jordan. |
| `binary_sensor.<name>_home` | `input_boolean.mock_person_<name>_home` | Where they really are: the harness's own ground truth, for comparison. |
| `binary_sensor.anyone_home` | the above | Whether anyone really is. |
| `binary_sensor.vacation_mode` | `input_boolean.mock_household_vacation` | The switch the family flips for a weekend away. |
| `sensor.<name>_area` (template) | `input_select.mock_person_<name>_area` | Which area their phone is in, as Bermuda's BLE sensors give it (#503): 10-45 s late, blind to stays under half a minute, `Unknown` somewhere with no area, `Away` out, and now and then the room next door for a minute. Not read by the integration yet. |

The entry's people option sets everyone up for sleep detection whose
bedroom the profile has an area for, with their person entity and sleep
sensor: Alex and Sam in `house` and `showcase`, all five in `family`. That
covers both sleep sensor kinds, and Mia's `unknown` person exercises the
path where presence can't be told and the sleep sensor is trusted alone.
`family` also points away mode at `binary_sensor.vacation_mode`.

## What gets seeded

### Mock devices

Every configured sensor is a real entity on a real device, provided by the
harness's own integration, `harness_devices` (`harness/integration/`, never
shipped). Each device sits in its area, and sensors can share one (the
living room's multisensor). Each entity mirrors an `input_*` helper: moving
the helper moves what the integration sees, which is how an instance is
driven by hand or from a script:

```yaml
input_boolean.mock_living_room_motion_1   ->   binary_sensor.living_room_motion_1
input_select.mock_living_room_media_1     ->   media_player.living_room_media_1
input_number.mock_living_room_co2_1       ->   sensor.living_room_co2_1
input_select.mock_hallway_lock_1          ->   lock.hallway_lock_1
input_select.mock_living_room_cover_1     ->   cover.living_room_cover_1
input_button.mock_hallway_button_1        ->   event.hallway_button_1
```

The mock devices and entities are its config entry's data, written
by the harness from the profile (`mock_config.device_spec`). Templates did this
job until devices mattered: a template entity can't belong to a device, so a
combined sensor, an `event` button, a lock or a cover couldn't be built. The
household's own sensors (presence, phones, sleep, room trackers) are still
templates, because they describe people, not devices in rooms.

An instance's `custom_components/` holds each integration from its
[source](#choosing-what-to-install) and a link to `harness_devices`. Areas
are on floors (ground, first, loft).

### Faults

`showcase` has sensors that misbehave, as real ones do:

| Fault | What it does | Where |
| --- | --- | --- |
| `silent` | Never fires; seeded idle all along. | hallway door 2 |
| `offline` | Unavailable from the start; turn on its `_online` helper to bring it back. | bedroom window |
| `dropouts` | Drops off the network for half a minute to ten minutes, a couple of times a day. | kitchen motion 2 (and in `family`) |
| `stuck` | Sticks on for hours every few days. | living room appliance 2; in `family`, the kitchen dishwasher (appliance 3); `family-mmwave-stuck`: living room mmWave |
| `flapping` | Bursts of on/off every few seconds for a few minutes, a couple of times a day. | bathroom door |
| `loses_presence` | Reports nobody there for two to ten minutes at a time, about every other hour the room is occupied. It only removes what the sensor reported, so it never comes on in an empty room. | `family-mmwave-drops`: living room mmWave |
| `timer` | Also comes on by itself 09:30–11:00 and 13:30–15:00 every day, whoever is home: a TV on a timer, for away mode to see through. | `family` only: living room media |

A fault draws from its own random stream, so faulting a sensor leaves every
other sensor's history as it was.

Only the components the harness needs are configured -- no `default_config`
-- so an instance boots in seconds and its log is not buried in
missing-dependency errors for integrations nobody is testing.

### Config entries

Each plugin's entries are written straight into
`.storage/core.config_entries` before Home Assistant starts, along with one
Home Assistant area per profile area.

### Learned history

An instance with no history is only half an instance. `--days N` gives it N
days of past by [backfill](#backfill): the harness only decides when each
mock sensor's helper changes, and Home Assistant and the integration do
everything else with their real code. (A plugin may instead offer
`--seed-db`, writing the history straight into its integration's store.)

With a household, occupancy comes from the people (see
[The household](#the-household)). Without one (`minimal`, `single`), it is
generated per area as a two-state Markov chain from the profile's routine.
Either way, every sensor is a second chain conditioned on that occupancy,
with its own dwell time.

## Backfill

Backfill lives an instance's past through its own Home Assistant before the
first real start (`harness/backfill.py`, run in its own process):

1. Boot Home Assistant from the instance directory (its configuration,
   recorder and the integration) on a clock set `--days` in the past.
2. Switch each mock sensor's helper through Home Assistant's own services
   when the generated plan says, and move the clock from one due timer to
   the next in between, so the integration's refresh and decay timers, its
   hourly analysis, the recorder's statistics and the daily accuracy all
   run as if the time had passed.
3. Catch up to the present, stop cleanly so everything is saved, and start
   the instance normally on top of it.

The harness writes nothing but helper states. Everything the integration
holds, and Home Assistant's own history and statistics, come from the real
code reacting to those helpers.

The clock is freezegun with `tick=True` (Home Assistant's own test tooling
uses freezegun the same way), which moves wall time and the event loop's
monotonic clock together. Fast interval timers (the recorder's one-second
commit) are not stopped at one by one; they run whenever the clock passes
them. Installed integrations' debug logging is turned down to warnings for the
backfill only.

Home Assistant's log for the backfill is the instance's
`home-assistant.log`; the terminal shows progress. The recorder keeps a week
longer than `--days`, so the first night's purge leaves it all.

How long it takes depends on what is installed. With Area Occupancy
Detection on the five-room house, a week takes about 15 minutes and a month
about three hours, which is what snapshots are for.

## Snapshots

A long backfill is worth keeping. A snapshot is one zstd-compressed tar of
the whole stopped instance: its configuration, `.storage` (integrations'
stores, Home Assistant's registries and auth)
and the recorder's database. A month of the house is about 250 MB. Logs,
lock files and the `custom_components` link are left out: restoring
reinstalls each integration from its recorded source, so a local
integration runs today's code and a snapshot can be copied between machines.

```bash
uv run harness snapshot --name lived --label showcase-month   # ~10 s
uv run harness snapshots                                      # what's saved
uv run harness restore showcase-month --name showcase --detach
```

Restoring unpacks the snapshot, then backfills only the gap from when its
house last lived up to now, so a snapshot from weeks ago comes back
current; `--no-catch-up` restores it exactly as saved. "Last lived" is read
from the recorder's latest state, so a snapshot of an instance that sat
stopped catches up from the right place. If the snapshot's port is taken
(the instance it came from is still running), a free one is picked.

The backfill module itself also takes `--since` and `--until`. `--until`
ahead of now runs a throwaway copy into the future, which is how to look
at a late-history day without waiting for one:

```bash
uv run harness restore showcase-month --name prof --no-catch-up --no-start
python -m cProfile -o day.prof -m harness.backfill instances/prof 1 \
    --since <lived until> --until <a day later>
uv run harness destroy --name prof
```

## Live simulation

A running instance keeps living. `new`, `start` and `restore` launch the
simulation alongside it: a companion process that carries the same
generator forward from now and does one thing, moving the mock sensors'
`input_*` helpers as each change falls due, as a person flipping them by
hand would. Everything else is the
integration's real code reacting to those sensors.

- It plans a day at a time and runs until the instance stops (`stop` ends
  it first). Its log is the instance's `simulator.log`.
- Turning `input_boolean.harness_pause_simulation` on in Home Assistant
  pauses it, to move the sensors by hand; off resumes. A pause survives
  restarts.
- `--no-simulate` starts an instance without it.
- It gives up if Home Assistant has been unreachable for five minutes.

`simulate` runs the same replay in the foreground, for a set time or at
speed. It refuses while a companion runs (they would fight over the same
helpers), so start the instance with `--no-simulate` for that:

```bash
uv run harness new --name showcase --profile showcase --days 30 --detach   # simulating
uv run harness start --name showcase --no-simulate --detach
uv run harness simulate --name showcase --speed 30   # 30x, for a quick look
```

Each run uses a fresh seed (or `--seed` to repeat one) and stops cleanly on
Ctrl-C. Faulty sensors are left alone. With a household it logs people
leaving and coming home, and why (`07:55  Leo leaves (school)`), and vacation
mode going on and off. Without one it logs each area's visits starting and
ending. Either way, only the sensors and the household's devices reach the
integration.

`--speed` only packs the sensor changes closer together. Home Assistant's
clock is not sped up, so timers still run in real time: at 30x the house is simply very busy. Use real time
to judge behaviour; use speed to see the page move.

## Scoring

The harness knows, to the second, when each area really was occupied: it
generated it. `score` grades an entity per area against that. A plugin names
the entity; otherwise give a template:

```bash
uv run harness score --name family                 # everything it has lived
uv run harness score --name family --hours 24      # the last day
uv run harness score --name family --json          # to compare two runs
uv run harness score --name family --min-visit 60  # leave out walks through
uv run harness score --name mine --entity 'binary_sensor.{area}_occupied'
```

| Column | Meaning |
| --- | --- |
| `acc` | Share of the time the entity agreed with the truth. |
| `recall` | Share of the occupied time it said occupied. |
| `prec` | Share of the time it said occupied that someone was. |
| `clears/d` | Times a day it cleared for a minute or more on someone still there. |
| `phantom h` | Hours it said occupied with nobody there, more than ten minutes after the last person left. |
| `clear lag`, `p90` | Median and 90th percentile time it stayed on after someone left. |
| `detect` | Median time to come on after someone walked into an empty room. |

To compare two versions of an integration, build each with the same `--seed`
and `--until`, so they live identical histories.

The truth is written as it is driven, to the instance's `truth.jsonl`: by the
backfill, and by the real-time simulation (not at `--speed`). The other side
comes from the recorder. Only time both cover is scored.

One line per record: `{"window": [...]}` (the time covered), `{"gap": [...]}`
(time not driven), `{"area": "Study", "span": [...]}` (occupied), and, for an
area with a partial-coverage sensor, `{"activity": {"kind": "work", "area":
"Study", "span": [...]}}`: when someone was doing the activity the sensor is
tied to. The kinds so far are `work` (a desk), and for bed pads `in_bed_left`
and `in_bed_right` (each side's time in bed, asleep or awake) and
`in_bed_awake` (anyone lying awake, the evenings a PIR can't see); and for a
hob `cooking` (the cook in the kitchen) and `cooking_spell` (each dinner's
whole spell, steps out included, so the kitchen is empty for part of it); and
for seats `on_sofa`, `in_chair` and `on_toilet` (the whole stays the seat was
used in, not just the bursts it was on for); and for a washer or dryer
`laundry` (when someone was in the utility room, which is not when a machine
was running: that is with nobody there); and, in any room with a household, `showering` and `bathing` (a stay labelled
`getting ready` or `shower`, or `bath`: the same stays that steam the room). Read them with `harness.score.read_truth`, which returns
`Truth.covered`, `.occupied` (by area name) and `.activities` (by
`(area name, kind)`), and skips any record type it doesn't know. A sensor's own
on-spans are not in the truth; they are in the recorder. A grader works out
"sensor off while occupied" and "sensor on while empty" from the two.

### Showers and baths

An integration that names what someone is doing (`sensor.<area>_detected_activity`)
can be wrong at a bathroom two ways: call a short visit a shower because the room
is damp, or miss a real shower. `score --washing` grades that, from the
`showering` and `bathing` truth and the entity's state, which is the activity's name:

```bash
uv run harness new --name damp --profile family-damp-bathroom --with aod
uv run harness score --name damp --washing 'sensor.{area}_detected_activity'
```

| Column | Meaning |
| --- | --- |
| `washes`, `named`, `missed` | Showers and baths there were, how many it named by their own name while they went on, and the rest. |
| `delay` | Median time from a wash starting to being named. |
| `visits`, `mistaken`, `share` | Short visits (20 minutes or less) that were not a wash, how many it named a shower or a bath, and that as a share. |

A room is damp by `AreaSpec.damp` (or `Room.damp`): percentage points its humidity
sits above a dry room's all day. It is only humidity; a damp room's temperature is
not modelled.

## Things worth knowing

**A pinned port has to be the confirmed HTTP config.** Since Home Assistant
2026.9, a port arriving any other way is a trial that reverts after five
minutes, restarting Home Assistant. The harness seeds it as confirmed.

**Home Assistant defers writes while it is starting.** Reading `.storage`
before it reaches `RUNNING` shows pre-startup state. The harness waits for
`RUNNING`, and `stop` waits for a clean shutdown.

**Entity ids vary across Home Assistant versions.** Check what an instance
actually created before relying on one.
