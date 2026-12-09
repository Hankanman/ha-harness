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


_check_spec = importlib.util.spec_from_file_location(
    "check_bump", ROOT / "scripts" / "check_bump.py"
)
assert _check_spec and _check_spec.loader
check_bump = importlib.util.module_from_spec(_check_spec)
_check_spec.loader.exec_module(check_bump)


class TestCheckBump:
    """The release job takes only what ``bump.py`` changes from the handoff."""

    OLD = PYPROJECT.read_text(encoding="utf-8")

    def _bumped(self) -> str:
        return bump.bump(self.OLD, "2027.1.0", {"gtts": "3.0"})

    def test_a_real_bump_passes(self) -> None:
        new = self._bumped()
        assert new != self.OLD
        assert check_bump.problems(self.OLD, new) == []

    def test_an_unpinned_companion_passes(self) -> None:
        assert check_bump.problems(self.OLD, self._bumped()) == []
        assert check_bump.problems(self.OLD, bump.bump(self.OLD, "2027.1.0", {})) == []

    def test_the_build_backend_cannot_change(self) -> None:
        new = self._bumped().replace("hatchling==1.33.0", "hatchling==9.9.9")
        assert new != self._bumped()
        assert check_bump.problems(self.OLD, new)

    def test_a_new_section_or_line_cannot_be_added(self) -> None:
        new = self._bumped() + '\n[tool.hatch.build.hooks.custom]\npath = "x.py"\n'
        assert check_bump.problems(self.OLD, new)

    def test_a_pin_cannot_become_another_package_or_a_url(self) -> None:
        for line in ('  "evil==1.0",', '  "gTTS @ https://example.com/x.whl",'):
            new = self._bumped().replace('  "gTTS==3.0",', line)
            assert new != self._bumped()
            assert check_bump.problems(self.OLD, new), line

    def test_a_pin_cannot_carry_extra_text(self) -> None:
        new = self._bumped().replace('"gTTS==3.0"', "\"gTTS==3.0; python_version<'0'\"")
        assert check_bump.problems(self.OLD, new)
