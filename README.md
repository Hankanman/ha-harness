# ha-harness

Throwaway Home Assistant instances for integration developers: a house with
mock devices in areas, a family living in it, their history lived through Home
Assistant, and your integration watching.

## Install

Needs [uv](https://docs.astral.sh/uv/) and Python 3.14.

```bash
uv sync
uv run harness profiles
uv run harness new                          # a bare house, 14 days of history, started
uv run harness new --with aod@latest        # with Area Occupancy Detection's newest release
uv run harness new --with /path/to/custom_components/my_thing
```

Instances are created under `instances/` in the directory you run from. To use
the harness from your integration's repo:

```bash
uv run --project /path/to/ha-harness harness new --with custom_components/my_thing
```

The [guide](docs/guide.md) covers profiles, sources, plugins, backfill,
snapshots, live simulation and scoring.

## Home Assistant version

`pyproject.toml` pins Home Assistant and the companion packages its bundled
components need. Move them together.

## Development

```bash
uv run pytest
uv run ruff check .
```

`harness/` must never import a specific integration; a test enforces it.
