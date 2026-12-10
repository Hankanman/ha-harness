"""Command line interface for the test harness.

``harness --help`` lists the commands; each one takes ``--help`` of its own. Plugins add
commands and options of their own (``harness.plugins``), so what is listed
depends on the project the harness runs in.

The helpers here (building from arguments, starting, colour) are what a
plugin's own commands are written with.
"""

from __future__ import annotations

import argparse
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
import math
import os
from pathlib import Path
import socket
import sys
import time
from typing import Any

from . import backfill, plugins, score, simulate, snapshots, sources, storage
from .instance import (
    DEFAULT_PASSWORD,
    DEFAULT_USERNAME,
    Instance,
    InstanceError,
    free_port,
)
from .plugins import Plugin, PluginError
from .profiles import DEFAULT_PROFILE, PROFILES

#: What the harness is run as, for the commands it suggests.
PROG = os.environ.get("HARNESS_PROG", "harness")

#: Where instances live unless ``--dir`` says otherwise.
DEFAULT_ROOT = Path("instances")

#: ``--with none``: install no integration.
NONE = "none"

GREEN = "\033[0;32m"
RED = "\033[0;31m"
DIM = "\033[2m"
BOLD = "\033[1m"
RESET = "\033[0m"


def colour(text: str, code: str) -> str:
    """Colour text when stdout is a terminal.

    Args:
        text: The text to colour.
        code: The ANSI escape to wrap it in.

    Returns:
        The text, wrapped only if colour will be rendered.
    """
    if not sys.stdout.isatty():
        return text
    return f"{code}{text}{RESET}"


def project() -> Path:
    """The directory the harness runs in, whose ``pyproject.toml`` it reads."""
    return Path.cwd()


def instance_path(args: argparse.Namespace) -> Path:
    """Resolve the instance directory an invocation refers to.

    Args:
        args: Parsed arguments.

    Returns:
        The directory path.
    """
    if args.dir:
        return Path(args.dir)
    return DEFAULT_ROOT / args.name


def add_target_arguments(parser: argparse.ArgumentParser) -> None:
    """Add the arguments identifying which instance to act on.

    Args:
        parser: The subcommand parser to extend.
    """
    parser.add_argument(
        "--name",
        default="dev",
        help="instance name under ./instances (default: dev)",
    )
    parser.add_argument(
        "--dir",
        default=None,
        help="explicit instance directory, overriding --name",
    )


def _add_simulate_argument(parser: argparse.ArgumentParser) -> None:
    """Add ``--no-simulate`` to a command that starts an instance."""
    parser.add_argument(
        "--no-simulate",
        action="store_true",
        help=(
            "don't run the live simulation alongside it (by default the mock "
            "sensors follow the profile's routine for as long as it runs)"
        ),
    )


def positive_float(text: str) -> float:
    """An argparse type: a finite number above zero.

    Raises:
        argparse.ArgumentTypeError: If the text isn't one.
    """
    try:
        value = float(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"{text!r} is not a number") from None
    if not math.isfinite(value) or value <= 0:
        raise argparse.ArgumentTypeError(f"must be a finite number above 0, not {text}")
    return value


def add_build_arguments(
    parser: argparse.ArgumentParser, available: dict[str, Plugin]
) -> None:
    """Add the arguments describing how to build an instance.

    Args:
        parser: The subcommand parser to extend.
        available: The plugins, which add options of their own.
    """
    defaults = plugins.default_integrations(project())
    names = ", ".join(sorted(available)) or "none"
    parser.add_argument(
        "--with",
        dest="integrations",
        action="append",
        default=None,
        metavar="INTEGRATION",
        help=(
            "an integration to install: a plugin name with an optional "
            "@source (@local, @latest, @pre, @<release tag>, @ref:<git ref>, "
            "@<path>), or a path to any custom integration; repeat for more, "
            f"or 'none' for a bare house. Plugins: {names}. Default: "
            f"{', '.join(defaults) or NONE} (from pyproject.toml)"
        ),
    )
    parser.add_argument(
        "--profile",
        default=None,
        choices=sorted(PROFILES),
        help=(
            "the house to build; without it plain Home Assistant, or the "
            f"{DEFAULT_PROFILE} profile if an integration needs a house"
        ),
    )
    parser.add_argument(
        "--days",
        type=int,
        default=14,
        help="days of synthetic history to seed, 0 for none (default: 14)",
    )
    parser.add_argument(
        "--seed", type=int, default=1234, help="random seed for history (default: 1234)"
    )
    parser.add_argument(
        "--until",
        type=backfill.aware_time,
        default=None,
        help=(
            "end the history here (ISO time with offset) instead of now; builds "
            "with the same --until and --seed live identical histories, for A/B"
        ),
    )
    parser.add_argument(
        "--time-zone",
        default="Europe/London",
        help=(
            "instance time zone; routines run on local time, so a zone with "
            "DST is the more honest default (default: Europe/London)"
        ),
    )
    parser.add_argument(
        "--port",
        type=int,
        default=0,
        help="port to listen on, 0 picks a free one (default: 0)",
    )
    parser.add_argument(
        "--no-frontend",
        action="store_true",
        help="skip the frontend for a faster boot (no clicking, API only)",
    )
    parser.add_argument(
        "--force", action="store_true", help="replace an existing instance"
    )
    for plugin in available.values():
        plugin.add_build_arguments(parser)


def chosen_integrations(
    args: argparse.Namespace, available: dict[str, Plugin]
) -> list[tuple[Plugin, sources.Source]]:
    """What ``--with`` (or the project's default) asks to install, resolved.

    Raises:
        PluginError: If a plugin or source can't be found.
    """
    specs = args.integrations
    if specs is None:
        specs = plugins.default_integrations(project())
    if specs == [NONE]:
        return []
    chosen = []
    for spec in specs:
        plugin, text = plugins.resolve(spec, available)
        chosen.append((plugin, sources.resolve(plugin, text, project())))
    return chosen


def build(args: argparse.Namespace, available: dict[str, Plugin]) -> Instance:
    """Create an instance from build arguments.

    Args:
        args: Parsed arguments.
        available: The plugins.

    Returns:
        The created instance.
    """
    path = instance_path(args)
    chosen = chosen_integrations(args, available)
    for plugin, source in chosen:
        print(f"installing    {plugin.name} from {source.describe()}")
    instance = Instance.create(
        path,
        profile_name=args.profile,
        integrations=chosen,
        options=vars(args),
        days=args.days,
        seed=args.seed,
        time_zone=args.time_zone,
        port=args.port,
        frontend=not args.no_frontend,
        force=args.force,
        backfill=not getattr(args, "seed_db", False),
        until=args.until,
    )
    rows = instance.meta["rows"]
    print(f"{colour('created', GREEN)} {path}")
    if instance.meta["profile"] is None:
        print("  profile       none (plain Home Assistant)")
    else:
        print(
            f"  profile       {instance.meta['profile']} "
            f"({len(instance.profile.areas)} areas)"
        )
    for name, notes in instance.integrations.items():
        print(f"  integration   {name} {notes['version']}")
    if not instance.integrations:
        print("  integration   none")
    print(f"  time zone     {args.time_zone}")
    if instance.meta.get("seeding") == "backfill":
        print(f"  backfilled    {args.days} days, lived through Home Assistant")
    elif rows:
        summary = ", ".join(
            f"{count} {table}" for table, count in rows.items() if count
        )
        print(f"  seeded        {args.days} days -- {summary}")
    else:
        print("  seeded        no history")
    return instance


def start(instance: Instance, *, follow: bool, simulating: bool = True) -> int:
    """Start an instance and report how to reach it.

    Args:
        instance: The instance to start.
        follow: Stay in the foreground and stop the instance on Ctrl-C.
        simulating: Run the live simulation alongside it, moving the mock
            sensors through the profile's routine until it stops.

    Returns:
        Process exit code.
    """
    print(f"\nstarting {instance.path} ...")
    instance.start()
    statuses = instance.wait_until_ready()
    instance.wait_for_running()
    print(f"{colour('running', GREEN)} {instance.base_url}")
    print(f"  login         {DEFAULT_USERNAME} / {DEFAULT_PASSWORD}")
    print(f"  token         {instance.meta['token']}")
    for name, status in statuses.items():
        print(f"  {name:13s} {status}")
    print(f"  log           {instance.path / 'home-assistant.log'}")
    if simulating and instance.meta["profile"] is not None:
        pid = instance.start_simulator()
        print(
            f"  simulating    pid {pid}, log {instance.simulator_log_path}; "
            f"{simulate.PAUSE_SWITCH} on pauses it"
        )

    if not follow:
        print(f"\nstop it with:  {PROG} stop --dir {instance.path}")
        return 0

    print("\nCtrl-C to stop the instance.")
    try:
        while instance.is_running():
            time.sleep(1.0)
    except KeyboardInterrupt:
        print("\nstopping ...")
    instance.stop()
    print("stopped")
    return 0


def ensure_running(instance: Instance) -> None:
    """Start an instance if it isn't running, and wait until it is ready."""
    if not instance.is_running():
        print(f"starting {instance.path} ...")
        instance.start()
    instance.wait_until_ready()
    instance.wait_for_running()


def _after(command: str, args: argparse.Namespace, instance: Instance) -> int:
    """Run every installed integration's plugin after a command.

    Returns:
        The first non-zero exit code, else 0.
    """
    for plugin, _notes in instance.plugins():
        if code := plugin.after_command(command, args, instance):
            return code
    return 0


def cmd_new(args: argparse.Namespace) -> int:
    """Create an instance and, unless told not to, start it."""
    instance = build(args, args.available)
    if args.no_start:
        print(f"\nstart it with: {PROG} start --dir {instance.path}")
        return 0
    return start(instance, follow=not args.detach, simulating=not args.no_simulate)


def cmd_start(args: argparse.Namespace) -> int:
    """Start an existing instance."""
    instance = Instance.load(instance_path(args))
    return start(instance, follow=not args.detach, simulating=not args.no_simulate)


def cmd_stop(args: argparse.Namespace) -> int:
    """Stop a running instance."""
    instance = Instance.load(instance_path(args))
    instance.stop()
    print(f"stopped {instance.path}")
    return 0


def cmd_destroy(args: argparse.Namespace) -> int:
    """Stop and delete an instance."""
    instance = Instance.load(instance_path(args))
    path = instance.path
    instance.destroy()
    print(f"destroyed {path}")
    return 0


def _port_free(port: int) -> bool:
    """Whether a localhost port can be listened on now."""
    with socket.socket() as sock:
        try:
            sock.bind(("127.0.0.1", port))
        except OSError:
            return False
    return True


def cmd_snapshot(args: argparse.Namespace) -> int:
    """Snapshot an instance, stopping it for the copy if it is running."""
    instance = Instance.load(instance_path(args))
    was_running = instance.is_running()
    was_simulating = instance.simulator_running()
    if was_running:
        print(f"stopping {instance.path} for the snapshot ...")
        instance.stop()
    label = args.label or instance.path.name
    # A running instance is started again whatever happens to the copy (a
    # full disk, say), simulating if it was; the copy's own error still
    # carries on.
    try:
        snapshot = snapshots.create(instance, label)
    finally:
        if was_running:
            start(instance, follow=False, simulating=was_simulating)
    size = snapshot.path.stat().st_size / 1e6
    until = snapshot.lived_until
    print(f"{colour('saved', GREEN)} {snapshot.path} ({size:.0f} MB)")
    if until:
        print(f"  lived until   {until.astimezone():%a %d %b %Y %H:%M}")
    print(f"  restore with: {PROG} restore {label} --name <instance>")
    return 0


def cmd_snapshots(_args: argparse.Namespace) -> int:
    """List the snapshots."""
    found = snapshots.all_snapshots()
    if not found:
        print(f"no snapshots in {snapshots.SNAPSHOT_DIR}")
        return 0
    for snapshot in found:
        until = snapshot.lived_until
        manifest = snapshot.manifest
        lived = (
            f"lived until {until.astimezone():%a %d %b %H:%M}"
            if until
            else "no recorder history"
        )
        print(
            f"{snapshot.label:20s} {manifest.get('profile') or '?':10s} {lived}  "
            f"{snapshot.path.stat().st_size / 1e6:6.0f} MB  "
            f"from {manifest.get('source')} at {manifest.get('commit')}"
        )
    return 0


def cmd_restore(args: argparse.Namespace) -> int:
    """Restore a snapshot, backfill the time since it last lived, and start it."""
    try:
        snapshot = snapshots.find(args.snapshot)
        path = instance_path(args)
        instance = snapshots.unpack(snapshot, path, force=args.force)
    except snapshots.SnapshotError as err:
        print(err, file=sys.stderr)
        return 1
    print(f"{colour('restored', GREEN)} {snapshot.label} into {path}")

    port = args.port if args.port is not None else instance.port
    if not port or not _port_free(port):
        port = free_port()
    if port != instance.port:
        storage.write_http_config(path, port)
        instance.meta["port"] = port
        instance.save()
        print(f"  port          {port} (the snapshot's was taken)")

    until = snapshot.lived_until
    if until is not None and not args.no_catch_up:
        gap = datetime.now(UTC) - until
        if gap > timedelta(minutes=1):
            print(f"  catching up   {gap} since it last lived")
            backfill.run(path, days=0, seed=datetime.now(UTC).isoformat(), since=until)
    if args.no_start:
        print(f"\nstart it with: {PROG} start --dir {path}")
        return 0
    return start(instance, follow=not args.detach, simulating=not args.no_simulate)


def _entity_for(
    args: argparse.Namespace, instance: Instance
) -> Callable[[str], str] | None:
    """Which entity ``score`` grades per area: ``--entity``, else a plugin's."""
    if args.entity:
        return score.entity_template(args.entity)
    for plugin, _notes in instance.plugins():
        if plugin.occupancy_entity("area") is not None:
            return lambda slug, plugin=plugin: str(plugin.occupancy_entity(slug))
    return None


def cmd_score(args: argparse.Namespace) -> int:
    """Grade an instance's occupancy against the truth it was driven with."""
    instance = Instance.load(instance_path(args))
    areas = [(area.slug, area.name) for area in instance.profile.areas]
    try:
        entity_for = _entity_for(args, instance)
    except ValueError as err:
        print(err, file=sys.stderr)
        return 1
    if entity_for is None:
        print(
            "nothing installed names an occupancy entity per area; pass "
            "--entity, e.g. --entity 'binary_sensor.{area}_occupied'",
            file=sys.stderr,
        )
        return 1
    try:
        scores = score.score_instance(
            instance.path,
            areas,
            entity_for,
            last_hours=args.hours,
            min_visit_seconds=args.min_visit,
        )
    except FileNotFoundError as err:
        print(
            f"nothing to score in {instance.path}: no {err.filename}. Scoring "
            "needs an instance that lived through backfill or the real-time "
            "simulation (not --seed-db).",
            file=sys.stderr,
        )
        return 1
    if (lost := score.missing_history(instance.path)) is not None:
        print(
            f"warning: the recorder holds nothing for the last "
            f"{lost.total_seconds() / 3600:.1f} h of the truth. Its last writes "
            "were lost, so each area is scored at its last recorded state for "
            "that stretch. Rebuild the instance.",
            file=sys.stderr,
        )
    print(score.scores_json(scores) if args.json else score.format_scores(scores))
    return _after("score", args, instance)


def cmd_simulate(args: argparse.Namespace) -> int:
    """Drive a running instance's sensors in real time."""
    instance = Instance.load(instance_path(args))
    if not instance.is_running():
        print(f"{instance.path} is not running; start it first", file=sys.stderr)
        return 1
    # --endless is the companion itself; a second replay beside it would
    # fight it for the same helpers.
    if not args.endless and instance.simulator_running():
        print(
            f"{instance.path} already simulates (pid {instance.meta['simulator_pid']}); "
            "restart it with --no-simulate to drive it from here, or turn "
            f"{simulate.PAUSE_SWITCH} on to pause it",
            file=sys.stderr,
        )
        return 1
    simulate.run(
        instance,
        hours=None if args.endless else args.hours,
        speed=args.speed,
        seed=args.seed,
    )
    return 0


def cmd_info(args: argparse.Namespace) -> int:
    """Print what an instance is and whether it is running."""
    instance = Instance.load(instance_path(args))
    running = instance.is_running()
    print(f"{colour(str(instance.path), BOLD)}")
    print(f"  state         {'running' if running else 'stopped'}")
    print(f"  url           {instance.base_url}")
    for key in ("profile", "days", "seed", "time_zone"):
        print(f"  {key:13s} {instance.meta[key]}")
    for name, notes in instance.integrations.items():
        source = sources.Source.from_meta(notes["source"]).describe()
        print(f"  {name:13s} {notes.get('version')} ({source})")
    if rows := instance.meta.get("rows"):
        for table, count in rows.items():
            if count:
                print(f"  {table:13s} {count} rows")
    return 0


def cmd_profiles(args: argparse.Namespace) -> int:
    """List the available profiles."""
    del args
    for name in sorted(PROFILES):
        profile = PROFILES[name]
        marker = " (default)" if name == DEFAULT_PROFILE else ""
        print(f"{colour(name, BOLD)}{marker}")
        print(f"  {profile.description}")
        for area in profile.areas:
            channels = ", ".join(
                f"{channel}x{count}" for channel, count in area.channels.items()
            )
            print(f"    {area.name:14s} {area.purpose:12s} {channels}")
    return 0


def cmd_plugins(args: argparse.Namespace) -> int:
    """List the plugins and where each finds its integration."""
    defaults = plugins.default_integrations(project())
    for name, plugin in sorted(args.available.items()):
        marker = (
            " (default)" if name in {plugins.split_spec(s)[0] for s in defaults} else ""
        )
        local = plugin.local_path(project())
        print(f"{colour(name, BOLD)}{marker}  {plugin.title} ({plugin.domain})")
        print(f"  local         {local or 'no checkout here'}")
        print(f"  releases      {plugin.github or 'none'}")
    return 0


def cmd_tui(args: argparse.Namespace) -> int:
    """Open the terminal UI."""
    from . import tui  # noqa: PLC0415 - Textual is slow to import

    return tui.run(Path(args.root) if args.root else None)


def build_parser(available: dict[str, Plugin] | None = None) -> argparse.ArgumentParser:
    """Build the argument parser.

    Args:
        available: The plugins, loaded from the project when omitted.

    Returns:
        The configured parser.
    """
    if available is None:
        available = plugins.available(project())
    plugins.register_profiles(available)
    parser = argparse.ArgumentParser(
        prog=PROG,
        description=(
            "Build, run and score throwaway Home Assistant instances: a house "
            "lived in by a family, its history lived through Home Assistant, "
            "and whatever integration you are building watching it."
        ),
    )
    parser.set_defaults(available=available)
    subparsers = parser.add_subparsers(dest="command", required=True)
    commands: dict[str, argparse.ArgumentParser] = {}

    new = subparsers.add_parser("new", help="create an instance and start it")
    add_target_arguments(new)
    add_build_arguments(new, available)
    new.add_argument(
        "--no-start", action="store_true", help="create it but do not start"
    )
    new.add_argument(
        "--detach", action="store_true", help="leave it running in the background"
    )
    new.add_argument(
        "--seed-db",
        action="store_true",
        help=(
            "write the history straight into the integration's own store "
            "(fast, if its plugin can) instead of living it through Home "
            "Assistant (the default, minutes)"
        ),
    )
    _add_simulate_argument(new)
    new.set_defaults(func=cmd_new)
    commands["new"] = new

    start_parser = subparsers.add_parser("start", help="start an existing instance")
    add_target_arguments(start_parser)
    start_parser.add_argument(
        "--detach", action="store_true", help="leave it running in the background"
    )
    _add_simulate_argument(start_parser)
    start_parser.set_defaults(func=cmd_start)
    commands["start"] = start_parser

    stop = subparsers.add_parser("stop", help="stop a running instance")
    add_target_arguments(stop)
    stop.set_defaults(func=cmd_stop)

    destroy = subparsers.add_parser("destroy", help="stop and delete an instance")
    add_target_arguments(destroy)
    destroy.set_defaults(func=cmd_destroy)

    sim = subparsers.add_parser(
        "simulate",
        help="drive a running instance's sensors in real time, following each "
        "area's routine",
    )
    add_target_arguments(sim)
    sim.add_argument(
        "--hours", type=float, default=24.0, help="simulated hours (default 24)"
    )
    sim.add_argument(
        "--endless",
        action="store_true",
        help="run until stopped (what start launches alongside an instance)",
    )
    sim.add_argument(
        "--speed",
        type=positive_float,
        default=1.0,
        help="simulated seconds per real second (default 1, real time)",
    )
    sim.add_argument("--seed", default=None, help="random seed (default: fresh)")
    sim.set_defaults(func=cmd_simulate)

    grade = subparsers.add_parser(
        "score",
        help="grade each area's occupancy against the truth the harness drove",
    )
    add_target_arguments(grade)
    grade.add_argument(
        "--entity",
        default=None,
        help=(
            "the entity to grade per area, with {area} for its slug (default: "
            "the installed integration's, from its plugin)"
        ),
    )
    grade.add_argument(
        "--hours",
        type=positive_float,
        default=None,
        help="score only the last N hours (default: everything covered)",
    )
    grade.add_argument(
        "--min-visit",
        type=float,
        default=0.0,
        help="leave out visits shorter than this many seconds (walks through)",
    )
    grade.add_argument("--json", action="store_true", help="print JSON")
    grade.set_defaults(func=cmd_score)
    commands["score"] = grade

    snap = subparsers.add_parser(
        "snapshot",
        help="save an instance's lived history to instances/snapshots/ "
        "(stops it for the copy, then starts it again)",
    )
    add_target_arguments(snap)
    snap.add_argument(
        "--label", default=None, help="the snapshot's name (default: the instance's)"
    )
    snap.set_defaults(func=cmd_snapshot)

    snaps = subparsers.add_parser("snapshots", help="list the saved snapshots")
    snaps.set_defaults(func=cmd_snapshots)

    restore = subparsers.add_parser(
        "restore",
        help="restore a snapshot, backfill the time since it last lived, and start it",
    )
    restore.add_argument("snapshot", help="snapshot label, or path to its archive")
    add_target_arguments(restore)
    restore.add_argument(
        "--force", action="store_true", help="replace an existing instance"
    )
    restore.add_argument(
        "--port",
        type=int,
        default=None,
        help="port to listen on (default: the snapshot's, or a free one if taken)",
    )
    restore.add_argument(
        "--no-catch-up",
        action="store_true",
        help="start from the snapshot as it was, without backfilling the gap",
    )
    restore.add_argument(
        "--no-start", action="store_true", help="restore it but do not start"
    )
    restore.add_argument(
        "--detach", action="store_true", help="leave it running in the background"
    )
    _add_simulate_argument(restore)
    restore.set_defaults(func=cmd_restore)

    info = subparsers.add_parser("info", help="describe an instance")
    add_target_arguments(info)
    info.set_defaults(func=cmd_info)

    profiles = subparsers.add_parser("profiles", help="list the available profiles")
    profiles.set_defaults(func=cmd_profiles)

    tui_parser = subparsers.add_parser(
        "tui", help="open the terminal UI: build, run, watch and score instances"
    )
    tui_parser.add_argument(
        "--root",
        default=None,
        help="directory instances live in (default: ./instances)",
    )
    tui_parser.set_defaults(func=cmd_tui)

    plugin_list = subparsers.add_parser(
        "plugins", help="list the integrations the harness can set up"
    )
    plugin_list.set_defaults(func=cmd_plugins)

    for plugin in available.values():
        for name, command in commands.items():
            plugin.add_command_arguments(name, command)
        plugin.add_commands(subparsers, available)

    return parser


def main(argv: list[str] | None = None) -> int:
    """Run the CLI.

    Args:
        argv: Argument list, defaulting to ``sys.argv``.

    Returns:
        Process exit code.
    """
    try:
        args = build_parser().parse_args(argv)
        return int(args.func(args))
    except (InstanceError, PluginError) as err:
        print(f"{colour('error', RED)}: {err}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130


def run_checks(results: list[Any], *, verbose: bool) -> list[Any]:
    """Print check results (``.passed``, ``.name``, ``.detail``, ``.notes``).

    Returns:
        The failures.
    """
    failures = [result for result in results if not result.passed]
    for result in results:
        mark = colour("PASS", GREEN) if result.passed else colour("FAIL", RED)
        print(f"{mark}  {result.name}: {result.detail}")
        if result.notes and (not result.passed or verbose):
            for note in result.notes:
                if note:
                    print(f"      {colour(note, DIM)}")
    return failures
