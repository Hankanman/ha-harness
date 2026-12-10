"""Lifecycle of a throwaway Home Assistant instance.

An instance is one directory. Everything about it -- generated config, seeded
storage, the installed integrations, logs, and the harness's own notes about
how it was built -- lives inside, so ``destroy`` is a single recursive delete
and a forgotten instance costs nothing but disk.

The harness's notes (``harness.json``) record each installed integration
under its plugin's name: where its code came from (``harness.sources``),
the version that was installed, and whatever the plugin kept when it set
the integration up (its config entry id, say).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
import contextlib
from dataclasses import dataclass
from datetime import datetime
import json
import os
from pathlib import Path
import shutil
import signal
import socket
import subprocess
import sys
import time
from typing import Any

from . import history, mock_config, plugins, sources, storage
from .client import ApiError, Client
from .plugins import BuildContext, LocalIntegration, Plugin, PluginError
from .profiles import DEFAULT_PROFILE, PROFILES, Profile, get_profile
from .sources import Source

#: Marker file identifying a directory as a harness instance. ``destroy``
#: refuses to touch a directory without it.
MARKER = "harness.json"

#: Default credentials for the throwaway owner account. The instance listens
#: on localhost and is meant to be deleted, so these are fixed on purpose.
DEFAULT_USERNAME = "dev"
DEFAULT_PASSWORD = "devpassword"

#: The directory the ``harness`` package is in, put on the path of the
#: processes the harness starts so they import the same harness.
HARNESS_ROOT = Path(__file__).resolve().parent.parent


def child_environment() -> dict[str, str]:
    """The environment for a process the harness starts.

    Unbuffered, so its log keeps up, and with the harness importable
    wherever it is started from.
    """
    path = os.pathsep.join(
        part for part in (str(HARNESS_ROOT), os.environ.get("PYTHONPATH")) if part
    )
    return {**os.environ, "PYTHONUNBUFFERED": "1", "PYTHONPATH": path}


class InstanceError(RuntimeError):
    """The instance could not be built, started, or inspected."""


def _alive(pid: int) -> bool:
    """Whether a process is running, reaping it first if it is our child.

    An instance started by this same process (``verify``, ``upgrade``) is
    our child, and a child that has exited stays a zombie until it is
    waited on -- and ``kill(pid, 0)`` succeeds on a zombie. Without the
    reap, ``stop`` waited out its whole timeout on a process that had
    already exited. A pid that is not our child (an instance started by an
    earlier invocation) raises ``ChildProcessError`` and falls through to
    the signal probe.

    Args:
        pid: Process id to check.

    Returns:
        True if the process exists and has not exited.
    """
    with contextlib.suppress(ChildProcessError):
        reaped, _status = os.waitpid(pid, os.WNOHANG)
        if reaped:
            return False
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def free_port() -> int:
    """Pick a free TCP port on localhost.

    Returns:
        A port number that was free a moment ago.
    """
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


@dataclass(slots=True)
class Instance:
    """A harness instance on disk.

    Attributes:
        path: The instance's configuration directory.
        meta: Contents of the marker file.
    """

    path: Path
    meta: dict[str, Any]

    # -- construction ---------------------------------------------------

    @classmethod
    def create(
        cls,
        path: Path,
        *,
        profile_name: str | None = None,
        integrations: Sequence[tuple[Plugin, Source]] = (),
        options: Mapping[str, Any] | None = None,
        days: int,
        seed: int,
        time_zone: str,
        port: int,
        frontend: bool = True,
        force: bool = False,
        backfill: bool = False,
        until: datetime | None = None,
    ) -> Instance:
        """Build a new instance directory, seeded and ready to start.

        Args:
            path: Directory to create. Must not already exist unless
                ``force``.
            profile_name: Profile to build. Without one the instance is
                plain Home Assistant, unless an integration requires a house,
                which is then the default profile.
            integrations: What to install, and from where. Each plugin
                configures its integration for the profile before the
                instance first starts.
            options: Every parsed command line option, for the plugins.
            days: Days of synthetic history to generate, 0 for none.
            seed: Random seed for history generation.
            time_zone: IANA time zone for the instance.
            port: Port to listen on, or 0 to pick a free one.
            frontend: Whether to load the frontend.
            force: Replace an existing harness instance at this path.
            backfill: Live the days through Home Assistant on a fast clock
                (``harness.backfill``). Otherwise the plugins write the
                generated history straight into their integrations' stores
                (``new --seed-db``), which only some can.
            until: End the history here instead of now. Two instances built
                with the same ``until`` and ``seed`` live identical histories,
                which is what pairs an A/B comparison; without it each build's
                window starts a little later and its sensors differ.

        Returns:
            The created instance.

        Raises:
            InstanceError: If the path exists and cannot be replaced, or an
                integration can't be installed or set up.
        """
        if path.exists():
            if not force:
                raise InstanceError(
                    f"{path} already exists; pass --force to replace it"
                )
            # Stop it first: left running, it writes into its replacement.
            if (path / MARKER).is_file():
                old = cls(path, json.loads((path / MARKER).read_text(encoding="utf-8")))
                old.stop()
            cls._remove_tree(path)

        wanted = ["household"] if profile_name is not None else []
        for plugin, _source in integrations:
            wanted += [plugin.name, *plugin.requires]
        builtins = plugins.parts(wanted)
        integrations = [(p, s) for p, s in integrations if not p.part]
        profile = get_profile(profile_name or DEFAULT_PROFILE) if builtins else None
        port = port or free_port()
        options = dict(options or {})

        path.mkdir(parents=True)
        # Mark the directory as ours before seeding anything: if a step below
        # raises, the half-built instance can still be replaced with --force.
        # The real marker overwrites this once the build completes.
        (path / MARKER).write_text(json.dumps({"building": True}), encoding="utf-8")

        base = BuildContext(
            config_dir=path,
            profile=profile,
            code_dir=path / "custom_components",
            options=options,
            time_zone=time_zone,
            days=days,
            seed=seed,
            until=until,
            backfill=backfill,
        )
        installed: dict[str, dict[str, Any]] = {}
        contexts: dict[str, BuildContext] = {}
        entries: list[dict[str, Any]] = []
        sections: dict[str, Any] = {}
        for builtin in builtins:
            configured = builtin.configure(base)
            entries.extend(configured.entries)
            sections.update(configured.config)
        try:
            for plugin, source in integrations:
                if plugin.name in installed:
                    raise InstanceError(f"{plugin.name} is installed twice")
                version = sources.install(
                    source, plugin.domain, path, plugin.release_asset
                )
                context = BuildContext(
                    config_dir=path,
                    profile=profile,
                    code_dir=path / "custom_components" / plugin.domain,
                    options=options,
                    time_zone=time_zone,
                    days=days,
                    seed=seed,
                    until=until,
                    backfill=backfill,
                )
                configured = plugin.configure(context)
                entries.extend(configured.entries)
                sections.update(configured.config)
                contexts[plugin.name] = context
                installed[plugin.name] = {
                    "domain": plugin.domain,
                    "asset": plugin.release_asset,
                    "source": source.to_meta(),
                    "version": version,
                    "local": isinstance(plugin, LocalIntegration),
                    **configured.meta,
                }
        except PluginError as err:
            raise InstanceError(str(err)) from err

        (path / "configuration.yaml").write_text(
            mock_config.render(
                profile,
                time_zone=time_zone,
                frontend=frontend,
                port=port,
                history_days=days,
                domains=[item["domain"] for item in installed.values()],
                sections=sections,
            ),
            encoding="utf-8",
        )
        storage.write_http_config(path, port)
        storage.write_config_entries(path, entries)

        counts: dict[str, int] = {}
        if profile is not None and days > 0 and not backfill:
            histories = history.generate(
                profile, days=days, time_zone=time_zone, seed=seed, end=until
            )
            seeded = False
            for plugin, _source in integrations:
                rows = plugin.seed_history(
                    contexts[plugin.name], histories, installed[plugin.name]
                )
                if rows is not None:
                    seeded = True
                    counts.update(rows)
            if not seeded:
                raise InstanceError(
                    "--seed-db writes history into an integration's own store, "
                    "and none of those installed can take it; drop --seed-db to "
                    "live the history through Home Assistant"
                )

        meta = {
            "profile": profile.name if profile else None,
            "integrations": installed,
            # No house, no history.
            "days": days if profile else 0,
            "seed": seed,
            "seeding": (
                "backfill" if profile and backfill and days > 0 else "database"
            ),
            "time_zone": time_zone,
            "port": port,
            "frontend": frontend,
            "rows": counts,
            "token": None,
            "refresh_token": None,
            "pid": None,
            "until": until.isoformat() if until is not None else None,
        }
        instance = cls(path=path, meta=meta)
        instance.save()
        for builtin in builtins:
            builtin.after_create(instance, base)
        for plugin, _source in integrations:
            plugin.after_create(instance, contexts[plugin.name])
        return instance

    @classmethod
    def load(cls, path: Path) -> Instance:
        """Open an existing instance directory.

        An instance built before integrations were plugins has no
        ``integrations`` in its notes; the plugins are asked to fill it in.

        Args:
            path: The instance directory.

        Returns:
            The instance.

        Raises:
            InstanceError: If the directory is not a harness instance.
        """
        marker = path / MARKER
        if not marker.is_file():
            raise InstanceError(f"{path} is not a harness instance (no {MARKER})")
        instance = cls(path=path, meta=json.loads(marker.read_text(encoding="utf-8")))
        if "integrations" not in instance.meta and "building" not in instance.meta:
            instance.meta["integrations"] = {}
            for plugin in plugins.available(Path.cwd()).values():
                plugin.migrate_meta(instance.meta)
            instance.save()
        return instance

    def save(self) -> None:
        """Write the marker file back to disk."""
        (self.path / MARKER).write_text(
            json.dumps(self.meta, indent=2), encoding="utf-8"
        )

    @staticmethod
    def _remove_tree(path: Path) -> None:
        """Delete an instance directory, refusing anything unmarked.

        Args:
            path: Directory to delete.

        Raises:
            InstanceError: If the directory has no marker file.
        """
        if not (path / MARKER).is_file():
            raise InstanceError(
                f"refusing to delete {path}: no {MARKER}, so it was not built by the harness"
            )
        shutil.rmtree(path)

    def destroy(self) -> None:
        """Stop the instance if running and delete its directory."""
        self.stop()
        self._remove_tree(self.path)

    # -- integrations ---------------------------------------------------

    @property
    def integrations(self) -> dict[str, dict[str, Any]]:
        """Each installed integration's notes, by plugin name."""
        return dict(self.meta.get("integrations") or {})

    def integration(self, name: str) -> dict[str, Any]:
        """One installed integration's notes.

        Raises:
            InstanceError: If it isn't installed.
        """
        try:
            return self.integrations[name]
        except KeyError:
            raise InstanceError(f"{self.path} has no {name} installed") from None

    def plugins(self) -> list[tuple[Plugin, dict[str, Any]]]:
        """The plugin behind each installed integration, with its notes.

        An integration linked by path has no plugin; it gets a stand-in that
        sets nothing up.

        Raises:
            InstanceError: If an integration's plugin is no longer available.
        """
        available = plugins.available(Path.cwd())
        found: list[tuple[Plugin, dict[str, Any]]] = []
        for name, notes in self.integrations.items():
            if notes.get("local"):
                found.append((LocalIntegration(Path(notes["source"]["value"])), notes))
            elif name in available:
                found.append((available[name], notes))
            else:
                raise InstanceError(
                    f"{self.path} has {name} installed, but no plugin for it"
                )
        return found

    def install_code(self) -> None:
        """Put every integration's code back in place.

        Links the mock devices and reinstalls each integration from the
        source it was built with: a checkout is linked again, a release
        copied again from the cache. A snapshot leaves the code out, so
        restoring one runs today's checkout.

        Raises:
            InstanceError: If an integration can't be reinstalled.
        """
        for builtin in plugins.parts(["household"] if self.meta["profile"] else []):
            builtin.restore_code(self.path)
        for name, notes in self.integrations.items():
            try:
                version = sources.install(
                    Source.from_meta(notes["source"]),
                    notes["domain"],
                    self.path,
                    notes.get("asset"),
                )
            except PluginError as err:
                raise InstanceError(f"{name}: {err}") from err
            self.meta["integrations"][name]["version"] = version
        self.save()

    def wait_until_ready(self) -> dict[str, str]:
        """Block until every installed integration has finished setting up.

        Returns:
            Each integration's status, by name.
        """
        return {
            plugin.name: plugin.wait_until_ready(self, notes)
            for plugin, notes in self.plugins()
        }

    def wait_for_config_entry(
        self, domain: str, entry_id: str | None = None, *, timeout: float = 120.0
    ) -> dict[str, Any]:
        """Block until a config entry finishes setting up.

        Args:
            domain: The integration's domain.
            entry_id: The entry, or ``None`` for the domain's first.
            timeout: Seconds to wait.

        Returns:
            The entry as the API reports it.

        Raises:
            InstanceError: If the entry never leaves a transitional state, or
                is not present at all.
        """
        client = self.client()
        deadline = time.monotonic() + timeout
        last: dict[str, Any] | None = None
        while time.monotonic() < deadline:
            entries = [
                entry
                for entry in client.config_entries(domain)
                if entry_id is None or entry["entry_id"] == entry_id
            ]
            if entries:
                last = entries[0]
                if last.get("state") not in ("setup_in_progress", "not_loaded"):
                    return last
            time.sleep(1.0)
        state = last.get("state") if last else "missing"
        raise InstanceError(
            f"{domain} config entry did not finish setting up (state: {state}):\n"
            f"{self.log_tail()}"
        )

    # -- properties -----------------------------------------------------

    @property
    def profile(self) -> Profile:
        """The profile the instance was built from.

        Raises:
            InstanceError: If it is plain Home Assistant, built from none.
        """
        if self.meta["profile"] is None:
            raise InstanceError(
                f"{self.path} has no house; build one with --profile to use this"
            )
        if self.meta["profile"] not in PROFILES:
            plugins.register_profiles(plugins.available(Path.cwd()))
        return get_profile(self.meta["profile"])

    @property
    def port(self) -> int:
        """The port the instance listens on."""
        return int(self.meta["port"])

    @property
    def base_url(self) -> str:
        """The instance's HTTP root."""
        return f"http://127.0.0.1:{self.port}"

    @property
    def log_path(self) -> Path:
        """Where the launcher's own output is written."""
        return self.path / "harness.log"

    def client(self) -> Client:
        """A client bound to this instance, carrying its saved token.

        Returns:
            The client.
        """
        return Client(
            base_url=self.base_url,
            token=self.meta.get("token"),
            refresh_token=self.meta.get("refresh_token"),
        )

    # -- process --------------------------------------------------------

    def is_running(self) -> bool:
        """Whether the recorded process is still alive.

        Returns:
            True if a pid is recorded and that process exists.
        """
        pid = self.meta.get("pid")
        if not pid:
            return False
        try:
            return _alive(int(pid))
        except ValueError:
            return False

    def start(self, *, timeout: float = 240.0, debug: bool = False) -> Client:
        """Start Home Assistant and return a ready, authenticated client.

        Args:
            timeout: Seconds to wait for the API to answer.
            debug: Pass ``--debug`` to Home Assistant.

        Returns:
            A client with a bearer token for the instance.

        Raises:
            InstanceError: If the instance is already running, the process
                exits during startup, or the API never answers.
        """
        if self.is_running():
            raise InstanceError(f"instance already running (pid {self.meta['pid']})")

        command = [
            sys.executable,
            "-m",
            "harness._launch",
            str(self.path),
            "--log-file",
            str(self.path / "home-assistant.log"),
        ]
        if debug:
            command.append("--debug")

        log = self.log_path.open("w", encoding="utf-8")
        process = subprocess.Popen(
            command,
            stdout=log,
            stderr=subprocess.STDOUT,
            env=child_environment(),
            start_new_session=True,
        )
        self.meta["pid"] = process.pid
        self.save()

        try:
            self._wait_for_api(process, timeout)
            client = self.client()
            needs_token = not client.onboarding_done()
            if needs_token:
                self.meta["token"] = client.onboard(
                    username=DEFAULT_USERNAME, password=DEFAULT_PASSWORD
                )
                self.meta["refresh_token"] = client.refresh_token
                self.save()
        except Exception:
            self.stop()
            raise

        if not needs_token and not self.meta.get("token"):
            self.stop()
            raise InstanceError(
                "instance is already onboarded but the harness has no token; "
                "rebuild it with `new --force`"
            )

        return self.client()

    def _wait_for_api(self, process: subprocess.Popen[bytes], timeout: float) -> None:
        """Block until the HTTP API answers at all.

        Any HTTP response counts as ready, including an error one: what is
        being waited for is the server, not a particular endpoint. Probing a
        specific endpoint would be wrong here -- ``/api/onboarding`` stops
        existing once onboarding is done, so an instance being restarted
        would never look ready.

        Args:
            process: The launched Home Assistant process.
            timeout: Seconds to wait.

        Raises:
            InstanceError: If the process exits first or the wait times out,
                with the tail of the log to explain why.
        """
        client = Client(base_url=self.base_url, timeout=5.0)
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if (code := process.poll()) is not None:
                raise InstanceError(
                    f"Home Assistant exited with code {code} during startup:\n"
                    f"{self.log_tail()}"
                )
            try:
                client.request("GET", "/auth/providers", authenticated=False)
            except ApiError as err:
                if err.status:
                    return
                time.sleep(1.0)
                continue
            return
        raise InstanceError(
            f"Home Assistant did not answer on {self.base_url} within {timeout:.0f}s:\n"
            f"{self.log_tail()}"
        )

    def wait_for_running(self, *, timeout: float = 180.0) -> None:
        """Block until Home Assistant reports that it has finished starting.

        Worth waiting for before reading anything off disk: Home Assistant
        holds back store and registry writes until it is running, so
        ``.storage`` shows pre-startup state until then -- which reads as a
        migration that never happened.

        Args:
            timeout: Seconds to wait.

        Raises:
            InstanceError: If it never reports running.
        """
        client = self.client()
        deadline = time.monotonic() + timeout
        state = "unknown"
        while time.monotonic() < deadline:
            try:
                state = client.get("/api/core/state").get("state", "unknown")
            except ApiError:
                state = "unreachable"
            if state.upper() == "RUNNING":
                # The started event fires the deferred writes; give them a
                # moment to reach disk before anyone reads them.
                time.sleep(2.0)
                return
            time.sleep(1.0)
        raise InstanceError(
            f"Home Assistant stayed in state {state!r} for {timeout:.0f}s:\n{self.log_tail()}"
        )

    # -- the live simulation companion -----------------------------------

    @property
    def simulator_log_path(self) -> Path:
        """Where the companion simulation writes its progress."""
        return self.path / "simulator.log"

    def simulator_running(self) -> bool:
        """Whether the companion simulation's process is alive."""
        pid = self.meta.get("simulator_pid")
        try:
            return bool(pid) and _alive(int(pid))
        except ValueError:
            return False

    def start_simulator(self) -> int:
        """Run the live simulation alongside the instance until it stops.

        ``harness simulate --endless`` in its own session, so it keeps going
        after the command that started it returns; ``stop`` ends it.
        Turning ``input_boolean.harness_pause_simulation`` on in Home
        Assistant pauses it.

        Returns:
            Its pid.
        """
        if self.simulator_running():
            return int(self.meta["simulator_pid"])
        log = self.simulator_log_path.open("a", encoding="utf-8")
        process = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "harness",
                "simulate",
                "--dir",
                str(self.path.absolute()),
                "--endless",
            ],
            stdout=log,
            stderr=subprocess.STDOUT,
            env=child_environment(),
            start_new_session=True,
        )
        self.meta["simulator_pid"] = process.pid
        self.save()
        return process.pid

    def stop_simulator(self, *, timeout: float = 10.0) -> None:
        """End the companion simulation, if one is running."""
        pid = self.meta.get("simulator_pid")
        if pid:
            with contextlib.suppress(OSError, ValueError):
                os.kill(int(pid), signal.SIGTERM)
                deadline = time.monotonic() + timeout
                while time.monotonic() < deadline and _alive(int(pid)):
                    time.sleep(0.2)
                if _alive(int(pid)):
                    os.kill(int(pid), signal.SIGKILL)
        if "simulator_pid" in self.meta:
            self.meta["simulator_pid"] = None
            self.save()

    def stop(self, *, timeout: float = 90.0) -> None:
        """Stop the instance, waiting for a clean shutdown.

        Waiting matters: Home Assistant defers registry and store writes
        while it is still starting, so a killed instance can leave ``.storage``
        showing pre-migration state even though the migration ran. A clean
        shutdown flushes everything. The companion simulation, if any, is
        stopped first.

        Args:
            timeout: Seconds to wait before escalating to SIGKILL.
        """
        self.stop_simulator()
        pid = self.meta.get("pid")
        if not pid:
            return
        pid = int(pid)
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError, ValueError:
            self.meta["pid"] = None
            self.save()
            return

        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if not _alive(pid):
                break
            time.sleep(0.5)
        else:
            with contextlib.suppress(OSError):
                os.kill(pid, signal.SIGKILL)
            with contextlib.suppress(ChildProcessError):
                os.waitpid(pid, 0)

        self.meta["pid"] = None
        self.save()

    def log_tail(self, lines: int = 25) -> str:
        """The tail of the instance's Home Assistant log.

        Args:
            lines: How many lines to return.

        Returns:
            The last lines of the log, or a note if there is none yet.
        """
        for candidate in (self.path / "home-assistant.log", self.log_path):
            if candidate.is_file():
                content = candidate.read_text(encoding="utf-8", errors="replace")
                if tail := content.splitlines()[-lines:]:
                    return "\n".join(tail)
        return "(no log output yet)"
