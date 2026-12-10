"""Tests for houses a project adds from its own plugin file."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

from harness import cli, instance as instance_module, plugins
from harness.profiles import PROFILES

PLUGIN = """
from dataclasses import replace

from harness.plugins import Plugin
from harness.profiles import PROFILES


class Home(Plugin):
    name = "home"

    def profiles(self):
        return [replace(PROFILES["couple"], name="{name}", description="Ours")]


plugin = Home
"""


@pytest.fixture
def project(tmp_path, monkeypatch) -> Iterator[Path]:
    """A project whose plugin is a file beside its pyproject.toml."""
    monkeypatch.chdir(tmp_path)
    (tmp_path / "pyproject.toml").write_text(
        '[tool.harness.plugins]\nhome = "home.py:plugin"\n'
    )
    (tmp_path / "home.py").write_text(PLUGIN.format(name="our-home"))
    before = dict(PROFILES)
    yield tmp_path
    PROFILES.clear()
    PROFILES.update(before)


def test_its_house_can_be_chosen(project) -> None:
    plugins.register_profiles(plugins.available(project))

    assert PROFILES["our-home"].description == "Ours"
    # Loading the plugins again is not a clash with itself.
    plugins.register_profiles(plugins.available(project))


def test_the_command_line_offers_it(project) -> None:
    args = cli.build_parser().parse_args(["new", "--profile", "our-home"])

    assert args.profile == "our-home"


def test_an_instance_finds_it_again(project) -> None:
    built = instance_module.Instance(project, {"profile": "our-home"})

    assert built.profile.name == "our-home"


def test_it_cannot_take_a_name_the_harness_uses(project) -> None:
    (project / "home.py").write_text(PLUGIN.format(name="family"))

    with pytest.raises(plugins.PluginError, match="already a profile 'family'"):
        plugins.register_profiles(plugins.available(project))
