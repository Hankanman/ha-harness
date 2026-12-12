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
uv run harness new --name mine --profile family     # nine rooms, 14 days lived
uv run harness new --name rel --with aod@latest     # an occupancy source, and a house for it
uv run harness new --name mine --profile family --with path/to/custom_components/my_thing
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
plugin that requires a house, like `aod`, which then gets the `family` profile.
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

The simplest way to describe a house is a YAML file, which anyone can share
(see [Profile files](#profile-files)). A house can also be code: a plugin's
`profiles()` adds houses to `new --profile` and `harness profiles`. Keep a
description of a real home that says when it is empty out of any public
repository.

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

## Profile files

A house is a YAML file. `harness/house/profiles/home.yaml` is a complete,
worked example: two adults, three dogs and a dog walker.

```bash
uv run harness new --name mine --profile ./my-house.yaml   # a file
uv run harness new --name mine --profile home              # a bundled one
```

Every `.yaml` or `.yml` file in a `profiles/` folder of the project (where you
run `harness`) is offered by name, next to the bundled ones. A name is
lower-case letters, digits and `-`, and can't reuse another profile's. An
instance built from a file keeps its own copy (`profile.yaml`), so it still
opens if the file moves.

```yaml
name: my-house
description: Sam and a dog
rooms:
  lounge:                       # the key is the room's slug
    purpose: social             # what it is for
    floor: ground               # ground, first or loft
    volume: 40                  # m³, for the air
    sensors: {motion: 1, temperature: 1}
    adjacent: [hall]            # optional; entrance: true marks the front door
    appliances: [oven]          # optional; damp: 16 for a bathroom that stays humid
layout:
  unsensored: [utility]         # rooms people use that have no sensors
  places: {living_room: lounge} # generic names a profile may use
  doors: [[hall, lounge]]       # [a, b]; "elsewhere" is the garden or street
  shut_to_pets: [utility]
week: {}                        # draws shared by everyone, below
people: [...]                   # residents
visitors: [...]                 # optional: come and go (a dog walker)
pets: [...]                     # optional
```

A resident has `id`, `name`, `bedroom`, `routine`, and optionally `sleep`
(`confidence`, `binary` or `none`), `phone`, `does_laundry`, `age` and
`weights` (how likely they are to be in each room when at home, one set, or
one each for `morning`, `day`, `evening` and `late`). A pet has `id`, `name`,
`follows` (who it keeps company with), `bedroom` and `weights`.

### Routines

A routine is a list of blocks, applied in the order written. Every key of a
block is read in order too:

| Key | Meaning |
|---|---|
| `when` | Conditions, all of which must hold: `weekday` (`mon-fri`, `[sat, sun]`), `weekend` (true on bank holidays), `school`, `week` (a name from `week`), `not`, `any`. |
| `chance` | A probability, 0 to 1. |
| `let` | Names for times: `{up: "07:45 ±10m"}`. |
| `wake`, `bed` | When they get up and fall asleep. A resident must set both every day. |
| `out` | Time away: `{label: London, from: "07:12 ±20m", until: "18:54 ±30m"}`; `with_pets: true` takes the pets. |
| `stays` | Time at home: `{room: study, label: work, from: "08:48", until: "12:24"}` or `for: 20m`, with an optional `chance`. |
| `present`, `absent` | For visitors: when they are about, or `absent: elsewhere`. |
| `first` | A list of blocks; only the first whose `when` and `chance` hold applies. It is the way to write "otherwise". |

A time is a clock time (`"06:24"`, in quotes), or a name set by `let`, `wake`
or `bed`, with minutes added or taken off (`"wake + 3m"`, `"up - 1h30m"`), then
`±` the jitter's standard deviation (`"19:00 ±8m"`). Past `"24:00"` is after
midnight; days run from 4:00 to 28:00. Labels in `stays` and `out` appear in
the simulation's truth (`in bed`, `shower`, `bath`, `tv`...), and the harness
treats `shower` and `bath` as wet.

The `week` section is drawn once a week and shared by everyone who uses the
name: `{london: {pick: mon-fri, count: {1: 4, 2: 4, 3: 2}}}` for some days of
the week, `{early: {one_of: [wed, thu]}}` for one day, `{away: {chance: 0.17}}`
for a week that is or isn't. Read one with `when: {week: london}`.

Every day of the routine is drawn from the seed and the date alone, like the
rest of the simulation, so a history is repeatable. A mistake in a file is
reported with where it is (`people[0].routine[2].stays[1].room: no room
'attic'`), and every routine is tried on 400 days when it is loaded, to catch
one that leaves a resident without a wake or bed time.

## Profiles

A profile declares which areas exist, which mock sensors each has, and how
those sensors behave relative to occupancy. It is the single source of truth
for an instance: the generated YAML, the seeded config entry and the
synthesised history are all derived from it, so adding a channel to a profile
adds it in all three places.

Four houses ship with the harness, each a [YAML file](#profile-files) in
`harness/house/profiles/` that doubles as a worked example:

| Profile | Contents |
| --- | --- |
| `family` | Nine rooms, one for each the [household](#the-household) uses, lived in by a family of five on the harness's built-in roles. The default; away mode is pointed at the household's vacation switch. A TV comes on by itself twice a day, a kitchen sensor drops out and the dishwasher sticks on now and then (see [Faults](#faults)). |
| `couple` | Eight rooms on two floors, laid out and fitted unlike the family's (no mmWave downstairs, a PIR-only bedroom, an mmWave-only en suite): a nurse on rotating shifts, a partner working from home and a dog. |
| `home` | A real two-storey house, with three dogs, a dog walker and two adults whose weeks are written out in the file's own [routine language](#routines). |
| `minimal` | One social room, motion only, and nobody living there. Fastest to boot. |

Anything else is a file of your own. A single change to a house (a desk sensor,
a pressure pad, a hob, a flaky mmWave, a damp bathroom) is a few lines on one
room; the harness's tests build their variants of the shipped houses that
way (`tests/variants.py`), one change at a time.

A room is fitted with sensors from `CHANNELS`, and a misbehaving sensor is a
`faults` entry on its room (`silent`, `offline`, `dropouts`, `stuck`,
`flapping`, `loses_presence` or `timer`).

### The household

`family` is lived in by a family of five
(`harness/house/profiles/family.yaml`): two working parents, a five-year-old at primary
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
has no area for (the children's rooms in a house that doesn't list them) is still home, just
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
  the dog) really there. A room that has it is a few lines of YAML.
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
  `ChannelSpec`. The desk variants in `tests/variants.py` carry it.
- **Seat pressure sensors** (`sofa`, `chair`, `toilet_seat`, device class
  `occupancy`): on in short bursts while someone sits (about six minutes on
  the sofa, ten on a chair, two and a half on the toilet seat), off whenever
  they get up or shift, so each covers part of a stay: roughly half the
  occupied time of a living room, a third of a kitchen's, 60% of a
  bathroom's. Each is used in a share of the stays long enough to sit through
  (85% for the sofa, 50% for the chair, 70% for the toilet seat), clears
  within seconds of the weight going, and ignores a pet. The seats variant
  in `tests/variants.py` carries them.
- **Bed pads** (`bed_pad`, two per bed, device class `occupancy`): index 1 is
  the left side, 2 the right, in the order the household lists the people who
  sleep there. Each is on only while the person on its side is in bed, asleep
  or lying awake (`Person.bed_screen_minutes`, on a tablet or the TV). A
  partner on nights leaves their side off while the other's is on; a child
  who climbs in presses neither. A pad notices someone settling within a
  minute, clears a minute after they get up, and now and then loses a sleeper
  who turns over, for a few minutes. Someone lying awake barely moves, so the
  room's PIR sees almost none of it (it fires once as they walk in), while the
  mmWave and the pad see all of it. The pads variants in `tests/variants.py` carry it.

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
sensor: all five in `family`, Priya in `couple`. That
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

`family` has a few sensors that misbehave, as real ones do, and any room
can be given more with `faults` (the tests' showcase house has one of each):

| Fault | What it does | Where |
| --- | --- | --- |
| `silent` | Never fires; seeded idle all along. | the tests' showcase house: hallway door 2 |
| `offline` | Unavailable from the start; turn on its `_online` helper to bring it back. | the tests' showcase house: bedroom window |
| `dropouts` | Drops off the network for half a minute to ten minutes, a couple of times a day. | kitchen motion 2 (and in `family`) |
| `stuck` | Sticks on for hours every few days. | `family`: the kitchen dishwasher (appliance 3) |
| `flapping` | Bursts of on/off every few seconds for a few minutes, a couple of times a day. | the tests' showcase house: bathroom door |
| `loses_presence` | Reports nobody there for two to ten minutes at a time, about every other hour the room is occupied. It only removes what the sensor reported, so it never comes on in an empty room. | none shipped; the tests' mmWave variant puts it on the living room |
| `timer` | Also comes on by itself 09:30–11:00 and 13:30–15:00 every day, whoever is home: a TV on a timer, for away mode to see through. | `family`: living room media |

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
[The household](#the-household)). Without one (`minimal`), it is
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
uv run harness new --name lived --profile family --days 30 --detach   # simulating
uv run harness start --name lived --no-simulate --detach
uv run harness simulate --name lived --speed 30   # 30x, for a quick look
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
uv run harness new --name damp --profile ./damp-family.yaml --with aod   # a family file whose bathroom has damp: 16
uv run harness score --name damp --washing 'sensor.{area}_detected_activity'
```

| Column | Meaning |
| --- | --- |
| `washes`, `named`, `missed` | Showers and baths there were, how many it named by their own name while they went on, and the rest. |
| `delay` | Median time from a wash starting to being named. |
| `visits`, `mistaken`, `share` | Short visits (20 minutes or less) that were not a wash, how many it named a shower or a bath, and that as a share. |

A room is damp by `damp:` in its file (`AreaSpec.damp`): percentage points its humidity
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
