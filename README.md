# ha-harness

Throwaway Home Assistant instances for integration developers: a house with
mock devices in areas, a family living in it, their history lived through Home
Assistant, and your integration watching.

## Install

Needs Python 3.14.2 or newer, as Home Assistant does. The easiest route is
[uv](https://docs.astral.sh/uv/), which fetches the interpreter for you:

```bash
uvx ha-harness profiles
uvx ha-harness new                          # plain Home Assistant, started
uvx ha-harness new --profile house          # a house, 14 days of history
uvx ha-harness new --with aod@latest        # a house with Area Occupancy Detection's newest release
uvx ha-harness new --profile house --with custom_components/my_thing
```

Instances are created under `instances/` in the directory you run from, so run
it from your integration's repo.

`uvx ha-harness tui` opens a terminal dashboard for them: build, start, stop,
snapshot and score instances, and watch their logs and live entity states.

The harness installs Home Assistant itself, so give it its own environment:
use `uvx` or `pipx install ha-harness` rather than `pip install` into a
project's virtualenv, where the pinned packages will clash with yours.

Two of Home Assistant's voice dependencies (`pymicro-vad`, `pyspeex-noise`) have
no prebuilt wheel for Python 3.14 yet, so installing needs a C++ compiler
(Debian/Ubuntu: `build-essential`; Fedora: `gcc-c++`; macOS:
`xcode-select --install`).

To work on the harness itself, clone it and run `scripts/setup.sh`. It checks
for uv, Python 3.14.2+ and a compiler, offers to install whatever is missing
(it asks first), builds the environment and checks that it works, then offers
to open the terminal UI, or just a shell with the environment activated.
`--check` only reports; `--yes` answers every question for you and never opens
anything. Without activating, use `uv run harness`.

The [guide](https://github.com/Hankanman/ha-harness/blob/main/docs/guide.md)
covers profiles, sources, plugins, backfill, snapshots, live simulation and
scoring.

## Home Assistant version

`pyproject.toml` pins Home Assistant and the companion packages its bundled
components need. Move them together.

The harness is versioned exactly as Home Assistant is: `2026.11.3` pins
`homeassistant==2026.11.3` and `pytest-homeassistant==2026.11.3`. A workflow
(`.github/workflows/release.yml`) checks every six hours for a release both
packages have, moves the pins (and the companions they need, from that
release's `requirements_all.txt`) with `scripts/bump.py`, runs the tests and,
if they pass, commits, tags, releases it on GitHub and publishes it to PyPI.
If they fail the workflow fails and nothing is released, so the harness can
trail Home Assistant by a release or two until the failure is fixed. Pin
`ha-harness==<version>` to match the Home Assistant you target.

## Development

```bash
scripts/setup.sh        # once, on a fresh clone
uv run pytest
uv run ruff check .
uv run basedpyright     # only findings not in .basedpyright/baseline.json fail
```

`harness/` must never import a specific integration; a test enforces it.
