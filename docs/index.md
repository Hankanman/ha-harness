# ha-harness documentation

`harness` builds throwaway Home Assistant instances for testing an integration
against a real Home Assistant, rather than against the mocks a unit test
provides. It builds a house (mock devices in areas, a household living in it,
their history lived through Home Assistant), installs whichever integrations
it is asked to, keeps the house living while it runs, and grades how an
integration saw it.

Each instance is one directory under `instances/` in the directory you run
from, holding a generated `configuration.yaml`, a seeded `.storage`, the logs
and a `harness.json` recording how it was built. Destroying it is one
recursive delete.

![The terminal UI's Entities tab: a running house's mock sensors and the helpers that drive them](images/tui/entities.png)

## Using it

- [Getting started](getting-started.md): installing, a first instance, a house
  with history, your integration in it.
- [Command reference](commands.md): every command and option, what is in an
  instance, and what to watch out for.
- [Terminal UI](tui.md): the `harness tui` dashboard.
- [Houses](houses.md): the bundled houses, and writing your own as a YAML file
  in the routine language.
- [The simulated house](house-model.md): what the people do and how each kind
  of sensor responds, faults, and the entities a house gets.
- [History](history.md): backfill, snapshots and the live simulation.
- [Scoring](scoring.md): grading an integration against the truth, and the
  truth file's format.
- [Plugins](plugins.md): teaching the harness to set up your integration.

## Working on it

- [Working on the harness](development.md): setting up, checks, how the code
  fits together, its rules, Home Assistant bumps and releases.

## Quick start

```bash
uv tool install ha-harness
harness new                                         # plain Home Assistant, started
harness new --name mine --profile family            # nine rooms, 14 days lived
harness new --name rel --with aod@latest            # an occupancy source, and a house for it
harness new --name mine --profile family --with path/to/custom_components/my_thing
harness profiles
```
