"""Move the harness to the newest Home Assistant release that is fully out.

The harness is versioned exactly as Home Assistant is (``2026.11.3``). A
release is out when both ``homeassistant`` and ``pytest-homeassistant`` have
it on PyPI as a final version; this then sets ``pyproject.toml`` to it:

- the ``homeassistant`` and ``pytest-homeassistant`` pins and the project
  version, all the one number;
- every companion pin (the frontend, intents and so on), to what that
  release's ``requirements_all.txt`` pins, so an instance still boots with
  ``--skip-pip``. One that release doesn't pin is left unpinned.

Prints the new version, or nothing if there is no newer release. Standard
library only, so CI can run it before anything is installed.
"""

from __future__ import annotations

import json
from pathlib import Path
import re
import sys
import urllib.request

PYPROJECT = Path(__file__).resolve().parent.parent / "pyproject.toml"
CORE = "https://raw.githubusercontent.com/home-assistant/core"
FINAL = re.compile(r"\d{4}\.\d{1,2}\.\d+")

#: Pins that are the release itself, not companions.
RELEASE_PINS = ("homeassistant", "pytest-homeassistant")


def parse(version: str) -> tuple[int, ...]:
    """A version as a tuple, for comparing."""
    return tuple(int(part) for part in version.split("."))


def normalise(name: str) -> str:
    """A package name as PyPI compares them."""
    return re.sub(r"[-_.]+", "-", name).lower()


def fetch(url: str) -> bytes:
    """Fetch a URL."""
    request = urllib.request.Request(url, headers={"User-Agent": "ha-harness"})
    with urllib.request.urlopen(request, timeout=60) as response:
        return bytes(response.read())


def final_versions(package: str) -> set[str]:
    """The final (not pre-) releases of a package on PyPI."""
    data = json.loads(fetch(f"https://pypi.org/pypi/{package}/json"))
    return {v for v, files in data["releases"].items() if files and FINAL.fullmatch(v)}


def newest_release() -> str:
    """The newest version both release packages have."""
    both = final_versions("homeassistant") & final_versions("pytest-homeassistant")
    return max(both, key=parse)


def current_version(text: str) -> str:
    """The version ``pyproject.toml`` says."""
    match = re.search(r'^version = "([^"]+)"', text, re.MULTILINE)
    assert match, "no version in pyproject.toml"
    return match.group(1)


def requirement_pins(requirements: str) -> dict[str, str]:
    """``name==version`` lines of a requirements file, by normalised name."""
    return {
        normalise(match.group(1)): match.group(2)
        for line in requirements.splitlines()
        if (match := re.match(r"([A-Za-z0-9_.-]+)==([^\s;#]+)", line))
    }


def bump(text: str, version: str, pins: dict[str, str]) -> str:
    """``pyproject.toml`` text moved to a release.

    Args:
        text: The current text.
        version: The release.
        pins: What the release pins, by normalised package name.

    Returns:
        The new text.
    """
    text = re.sub(
        r'^version = "[^"]+"',
        f'version = "{version}"',
        text,
        count=1,
        flags=re.MULTILINE,
    )

    def pin(match: re.Match[str]) -> str:
        name = normalise(match.group(1))
        if name in RELEASE_PINS:
            new = version
        elif name in pins:
            new = pins[name]
        else:
            # Not pinned by this release (a transitive requirement of one that
            # is, like unicode-rbnf under hassil): a pin kept from the last
            # release can contradict the new one, so let the resolver choose.
            print(
                f"unpinned {match.group(1)}: {version} does not pin it",
                file=sys.stderr,
            )
            return f'"{match.group(1)}"'
        return f'"{match.group(1)}=={new}"'

    # Only the runtime dependencies: the dev tools are pinned on their own.
    start = text.index("dependencies = [")
    end = text.index("\n]", start)
    return (
        text[:start]
        + re.sub(r'"([A-Za-z0-9_.-]+)==([^"]+)"', pin, text[start:end])
        + text[end:]
    )


def main() -> int:
    """Bump ``pyproject.toml`` if there is a newer release."""
    text = PYPROJECT.read_text(encoding="utf-8")
    latest = newest_release()
    if parse(latest) <= parse(current_version(text)):
        return 0
    pins = requirement_pins(fetch(f"{CORE}/{latest}/requirements_all.txt").decode())
    PYPROJECT.write_text(bump(text, latest, pins), encoding="utf-8")
    print(latest)
    return 0


if __name__ == "__main__":
    sys.exit(main())
