"""The harness is versioned exactly as the Home Assistant it targets."""

from __future__ import annotations

import importlib.util
from pathlib import Path
import re
import tomllib

ROOT = Path(__file__).resolve().parent.parent
PYPROJECT = ROOT / "pyproject.toml"

_spec = importlib.util.spec_from_file_location("bump", ROOT / "scripts" / "bump.py")
assert _spec and _spec.loader
bump = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(bump)


def _project() -> dict:
    return tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))["project"]


def test_the_version_is_the_pinned_home_assistant_release() -> None:
    project = _project()
    pins = {
        match.group(1): match.group(2)
        for dep in project["dependencies"]
        if (match := re.fullmatch(r"(homeassistant|pytest-homeassistant)==(.+)", dep))
    }
    assert pins == {
        "homeassistant": project["version"],
        "pytest-homeassistant": project["version"],
    }
    assert bump.FINAL.fullmatch(project["version"])


class TestBump:
    TEXT = (
        '[project]\nversion = "2026.11.3"\ndependencies = [\n'
        '  "homeassistant==2026.11.3",\n  "home-assistant-frontend==1",\n'
        '  "gTTS==2.5.4",\n  "PyTurboJPEG",\n  "pytest-homeassistant==2026.11.3",\n]\n'
    )

    def test_it_moves_the_release_and_the_companions(self) -> None:
        pins = bump.requirement_pins("home-assistant-frontend==2\ngtts==3.0\n")
        text = bump.bump(self.TEXT, "2026.12.0", pins)
        assert 'version = "2026.12.0"' in text
        assert '"homeassistant==2026.12.0"' in text
        assert '"pytest-homeassistant==2026.12.0"' in text
        assert '"home-assistant-frontend==2"' in text
        assert '"gTTS==3.0"' in text
        assert '"PyTurboJPEG"' in text

    def test_a_companion_the_release_does_not_pin_is_unpinned(self) -> None:
        # A stale pin can contradict the new release's own requirements
        # (unicode-rbnf under hassil did, in 2026.12.0).
        text = bump.bump(self.TEXT, "2026.12.0", {})
        assert '"gTTS"' in text
        assert "gTTS==" not in text

    def test_versions_compare_as_numbers(self) -> None:
        assert bump.parse("2026.11.10") > bump.parse("2026.11.9")
        assert bump.parse("2027.1.0") > bump.parse("2026.12.4")
