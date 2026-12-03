"""Seeding of a throwaway instance's ``.storage`` files.

Writing the registries and config entries directly, before Home Assistant
starts, skips the click path entirely, so an instance comes up already set
up -- and lets a plugin fabricate a config entry no config flow can make (an
old version's, to test its migration).

Four stores are written: the area and floor registries, the config entries
(the harness's own mock devices, plus whatever plugins add) and the HTTP
config. All are small, stable formats, and the version stamps are imported
from Home Assistant rather than hardcoded so they track the pinned core.
"""

from __future__ import annotations

from collections.abc import Iterable
import json
from pathlib import Path
from typing import Any

from homeassistant import config_entries as ha_config_entries
from homeassistant.components.http import config as ha_http_config
from homeassistant.helpers import (
    area_registry as ha_area_registry,
    floor_registry as ha_floor_registry,
)
from homeassistant.util import dt as dt_util, ulid as ulid_util

from . import mock_config
from .profiles import FLOORS, Profile


def now() -> str:
    """Current UTC time in the ISO form the stores use.

    Returns:
        An ISO 8601 timestamp with offset.
    """
    return dt_util.utcnow().isoformat()


def new_id() -> str:
    """A fresh id of the kind Home Assistant gives entries and subentries."""
    return ulid_util.ulid_now()


def store(key: str, version: int, minor: int, data: dict[str, Any]) -> dict[str, Any]:
    """Wrap payload data in the envelope ``Store`` expects on disk.

    Args:
        key: Storage key, which is also the file name.
        version: Major storage version.
        minor: Minor storage version.
        data: The payload.

    Returns:
        The full document to serialise.
    """
    return {"version": version, "minor_version": minor, "key": key, "data": data}


def write(path: Path, document: dict[str, Any]) -> None:
    """Write a storage document, creating ``.storage`` if needed.

    Args:
        path: Destination file.
        document: The document to serialise.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(document, indent=2), encoding="utf-8")


def write_area_registry(config_dir: Path, profile: Profile) -> None:
    """Create one HA area per profile area, keyed by its slug, and its floors.

    An integration resolves an area's name and floor through the
    registries, so these are what make the profile's areas real to it.

    Args:
        config_dir: The instance's configuration directory.
        profile: The profile being seeded.
    """
    timestamp = now()
    floors = sorted({area.floor for area in profile.areas if area.floor})
    if floors:
        write(
            config_dir / ".storage" / ha_floor_registry.STORAGE_KEY,
            store(
                ha_floor_registry.STORAGE_KEY,
                ha_floor_registry.STORAGE_VERSION_MAJOR,
                ha_floor_registry.STORAGE_VERSION_MINOR,
                {
                    "floors": [
                        {
                            "aliases": [],
                            "floor_id": floor,
                            "icon": None,
                            "labels": [],
                            "level": FLOORS[floor][1],
                            "name": FLOORS[floor][0],
                            "created_at": timestamp,
                            "modified_at": timestamp,
                        }
                        for floor in floors
                    ]
                },
            ),
        )
    areas = [
        {
            "aliases": [],
            "floor_id": area.floor,
            "humidity_entity_id": None,
            "icon": None,
            "id": area.slug,
            "labels": [],
            "name": area.name,
            "picture": None,
            "temperature_entity_id": None,
            "created_at": timestamp,
            "modified_at": timestamp,
        }
        for area in profile.areas
    ]
    write(
        config_dir / ".storage" / ha_area_registry.STORAGE_KEY,
        store(
            ha_area_registry.STORAGE_KEY,
            ha_area_registry.STORAGE_VERSION_MAJOR,
            ha_area_registry.STORAGE_VERSION_MINOR,
            {"areas": areas},
        ),
    )


def config_entry(
    domain: str,
    *,
    title: str,
    data: dict[str, Any] | None = None,
    options: dict[str, Any] | None = None,
    subentries: Iterable[dict[str, Any]] = (),
    version: int = 1,
    minor_version: int = 1,
    entry_id: str | None = None,
) -> dict[str, Any]:
    """A config entry as ``core.config_entries`` stores it.

    Args:
        domain: The integration's domain.
        title: The entry's title.
        data: Its data.
        options: Its options.
        subentries: Its subentries, as :func:`subentry` builds them.
        version: The entry version.
        minor_version: The entry minor version.
        entry_id: Its id, generated when omitted.

    Returns:
        The entry.
    """
    timestamp = now()
    return {
        "created_at": timestamp,
        "data": data or {},
        "disabled_by": None,
        "discovery_keys": {},
        "domain": domain,
        "entry_id": entry_id or new_id(),
        "minor_version": minor_version,
        "modified_at": timestamp,
        "options": options or {},
        "pref_disable_new_entities": False,
        "pref_disable_polling": False,
        "source": "user",
        "subentries": list(subentries),
        "title": title,
        "unique_id": None,
        "version": version,
    }


def subentry(
    subentry_type: str, *, title: str, data: dict[str, Any], unique_id: str | None
) -> dict[str, Any]:
    """A config subentry as ``core.config_entries`` stores it."""
    return {
        "data": data,
        "subentry_id": new_id(),
        "subentry_type": subentry_type,
        "title": title,
        "unique_id": unique_id,
    }


def devices_entry(profile: Profile) -> dict[str, Any]:
    """The mock devices' config entry, which the sensors live on."""
    return config_entry(
        mock_config.DEVICES_DOMAIN,
        title="Harness devices",
        data=mock_config.device_spec(profile),
    )


def write_config_entries(config_dir: Path, entries: Iterable[dict[str, Any]]) -> None:
    """Write the config entries store, replacing any there was.

    Args:
        config_dir: The instance's configuration directory.
        entries: Every entry the instance starts with.
    """
    write(
        config_dir / ".storage" / ha_config_entries.STORAGE_KEY,
        store(
            ha_config_entries.STORAGE_KEY,
            ha_config_entries.STORAGE_VERSION,
            ha_config_entries.STORAGE_VERSION_MINOR,
            {"entries": list(entries)},
        ),
    )


def read_config_entries(config_dir: Path, domain: str) -> list[dict[str, Any]]:
    """An integration's config entries, read back from disk.

    Home Assistant saves the store on a delay and only once it is running,
    so what is on disk can lag the API.

    Args:
        config_dir: The instance's configuration directory.
        domain: The integration's domain.

    Returns:
        Its entries, empty if there is no store.
    """
    path = config_dir / ".storage" / ha_config_entries.STORAGE_KEY
    if not path.is_file():
        return []
    document = json.loads(path.read_text(encoding="utf-8"))
    return [
        entry
        for entry in document.get("data", {}).get("entries", [])
        if entry.get("domain") == domain
    ]


def write_http_config(config_dir: Path, port: int) -> None:
    """Pin the instance's port as Home Assistant's confirmed HTTP config.

    Since 2026.9 the HTTP config is a user-managed store with a confirmed
    ``stable`` config and an unconfirmed ``pending`` one. A port that arrives
    any other way -- in YAML, or as a changed built-in default -- is staged as
    a pending *trial*: if nothing promotes it within five minutes Home
    Assistant reverts to stable and restarts itself to do it. For a harness
    instance that means the process exits five minutes in, and the next start
    looks for a port nothing is listening on.

    Writing the port straight into ``stable`` with no pending config, and
    marking the YAML migration done so a stray ``http:`` block cannot restage
    it, is what makes an instance's port survive as long as the instance
    does.

    Args:
        config_dir: The instance's configuration directory.
        port: Port the instance should listen on.
    """
    stable = {
        **ha_http_config.HTTP_STORAGE_SCHEMA(
            # Loopback only: the login is fixed and public.
            {"server_port": port, "server_host": ["127.0.0.1"]}
        ),
        "created_at": now(),
        "error": None,
        "error_message": None,
    }
    write(
        config_dir / ".storage" / ha_http_config.STORAGE_KEY,
        store(
            ha_http_config.STORAGE_KEY,
            ha_http_config.STORAGE_VERSION,
            ha_http_config.STORAGE_MINOR_VERSION,
            {
                ha_http_config.KEY_STABLE: stable,
                ha_http_config.KEY_PENDING: None,
                ha_http_config.KEY_YAML_MIGRATION_DONE: True,
            },
        ),
    )
