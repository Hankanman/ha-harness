"""The terminal UI: instances on the left, what they are doing on the right."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from pathlib import Path
import shlex
from typing import Any
import webbrowser

from rich.text import Text
from textual import events, on, work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.widgets import (
    Button,
    DataTable,
    Footer,
    Header,
    Input,
    Label,
    RichLog,
    Static,
    TabbedContent,
    TabPane,
)

from .. import plugins, snapshots
from ..client import ApiError
from ..instance import Instance, InstanceError
from ..plugins import PluginError
from ..profiles import DEFAULT_PROFILE, PROFILES
from . import logo, model, operations
from .screens import DIALOG_CSS, ConfirmScreen, NewScreen, PromptScreen

#: How the instance list and the entities table refresh, in seconds.
LIST_EVERY = 2.0
FOLLOW_EVERY = 1.0

STATE_STYLE = {
    "running": "bold green",
    "stopped": "dim",
    "building": "yellow",
    "broken": "bold red",
}

TABS = [
    ("overview", "Overview"),
    ("log", "Log"),
    ("entities", "Entities"),
    ("simulation", "Simulation"),
    ("snapshots", "Snapshots"),
    ("score", "Score"),
    ("activity", "Activity"),
]

#: The log widget each tab's ``l`` key focuses, to scroll it.
TAB_LOGS = {
    "log": "#ha-log",
    "simulation": "#sim-log",
    "score": "#score-out",
    "activity": "#activity-log",
}

CSS = (
    DIALOG_CSS
    + """
#sidebar { width: 44; border-right: tall $primary-background; }
#logo { height: auto; width: 100%; content-align: center middle; padding: 1 0; }
#sidebar-title { padding: 0 1; text-style: bold; background: $primary-background; }
#instances { height: 1fr; }
#empty-hint { height: auto; padding: 1; color: $text-muted; }
TabbedContent { width: 1fr; }
#overview-text, #sim-status { padding: 1 2; }
.toolbar { height: auto; padding: 0 1; }
.toolbar Button { margin-right: 1; }
#entity-filter, #score-hours, #score-entity { margin: 0 1; }
#score-hours { width: 18; }
#entity-table, #snapshot-table { height: 1fr; }
RichLog { height: 1fr; padding: 0 1; }
#score-out { height: 1fr; }
.titled { border: round $primary-background; border-title-color: $text-muted; }
.titled:focus { border: round $accent; border-title-color: $accent; }
"""
)


class HarnessApp(App[None]):
    """Build, run, watch and score instances from one screen."""

    TITLE = "ha-harness"
    CSS = CSS
    BINDINGS = [
        Binding("n", "new", "New"),
        Binding("s", "start", "Start"),
        Binding("x", "stop", "Stop"),
        Binding("R", "restart", "Restart"),
        Binding("d", "destroy", "Destroy"),
        Binding("p", "simulation", "Sim on/off"),
        Binding("t", "snapshot", "Snapshot"),
        Binding("u", "restore", "Restore"),
        Binding("c", "score", "Score"),
        Binding("o", "open", "Open"),
        Binding("colon", "command", "Command"),
        Binding("r", "refresh", "Refresh"),
        Binding("q", "quit", "Quit"),
        *(
            Binding(str(number), f"tab('{tab_id}')", label, show=False)
            for number, (tab_id, label) in enumerate(TABS, start=1)
        ),
        # Where the keyboard goes; each widget says its key in its own title.
        # Escape leaves a field (or a log or table) for the instance list.
        Binding("escape", "focus_on('#instances')", "Back"),
        Binding("i", "focus_on('#instances')", "Instances", show=False),
        Binding(
            "slash", "focus_on('#entity-filter', 'entities')", "Filter", show=False
        ),
        Binding("e", "focus_on('#entity-table', 'entities')", "Entities", show=False),
        Binding(
            "g", "focus_on('#snapshot-table', 'snapshots')", "Snapshots", show=False
        ),
        Binding("h", "focus_on('#score-hours', 'score')", "Hours", show=False),
        Binding("m", "focus_on('#score-entity', 'score')", "Entity", show=False),
        Binding("l", "focus_log", "Scroll the log", show=False),
    ]

    def __init__(self, root: Path | None = None) -> None:
        """Create the app.

        Args:
            root: The directory instances live in; ``instances`` in the
                current directory if omitted. Snapshots and commands run
                relative to its parent.
        """
        super().__init__()
        self.root = root or Path("instances")
        self.cwd = self.root.parent
        self.rows: dict[str, model.InstanceRow] = {}
        self.selected: str | None = None
        self.busy: set[str] = set()
        self._followers: dict[str, model.LogFollower] = {}
        self._states: list[dict[str, Any]] = []
        self._states_for: str | None = None

    def get_key_display(self, binding: Binding) -> str:
        """Spell control keys out: ``ctrl+p``, not Textual's ``^p``.

        Returns:
            The key as the footer shows it.
        """
        shown = super().get_key_display(binding)
        return f"ctrl+{shown[1:]}" if shown.startswith("^") else shown

    # -- layout ---------------------------------------------------------

    def compose(self) -> ComposeResult:
        """Lay out the instance list and its tabs."""
        yield Header(show_clock=True)
        with Horizontal():
            with Vertical(id="sidebar"):
                yield Static(logo.banner(), id="logo")
                yield Label("Instances (i)", id="sidebar-title")
                yield DataTable(id="instances", cursor_type="row", zebra_stripes=True)
                yield Static("", id="empty-hint")
            with TabbedContent(id="tabs", initial="overview"):
                for number, (tab_id, title) in enumerate(TABS, start=1):
                    with TabPane(f"{number} {title}", id=tab_id):
                        yield from self._tab(tab_id)
        yield Footer()

    def _tab(self, tab_id: str) -> ComposeResult:
        """The widgets of one tab."""
        if tab_id == "overview":
            yield Static(id="overview-text")
        elif tab_id == "log":
            yield RichLog(
                id="ha-log", max_lines=5000, wrap=False, markup=False, classes="titled"
            )
        elif tab_id == "entities":
            yield Input(
                placeholder="filter by id, name or state (/; Esc to leave)",
                id="entity-filter",
            )
            yield DataTable(
                id="entity-table",
                cursor_type="row",
                zebra_stripes=True,
                classes="titled",
            )
        elif tab_id == "simulation":
            yield Static(id="sim-status")
            with Horizontal(classes="toolbar"):
                yield Button("Start simulation (p)", id="sim-toggle", variant="success")
            yield RichLog(
                id="sim-log",
                max_lines=5000,
                wrap=False,
                markup=False,
                classes="titled",
            )
        elif tab_id == "snapshots":
            with Horizontal(classes="toolbar"):
                yield Button("Snapshot instance (t)", id="snap-take", variant="primary")
                yield Button("Restore snapshot (u)", id="snap-restore")
            yield DataTable(
                id="snapshot-table",
                cursor_type="row",
                zebra_stripes=True,
                classes="titled",
            )
        elif tab_id == "score":
            with Horizontal(classes="toolbar"):
                yield Input(
                    placeholder="last N hours (h; Esc to leave)",
                    id="score-hours",
                    type="number",
                )
                yield Input(
                    placeholder="entity, e.g. binary_sensor.{area}_occupied "
                    "(m; Esc to leave; blank: the plugin's)",
                    id="score-entity",
                )
                yield Button("Score (c)", id="score-run", variant="primary")
            yield RichLog(id="score-out", wrap=False, markup=False, classes="titled")
        else:
            yield RichLog(
                id="activity-log",
                max_lines=5000,
                wrap=True,
                markup=False,
                classes="titled",
            )

    def on_mount(self) -> None:
        """Set up the tables and start refreshing."""
        table = self.query_one("#instances", DataTable)
        table.add_column("name", key="name")
        table.add_column("state", key="state")
        table.add_column("profile", key="profile")
        table.add_column("sim", key="sim")
        entities = self.query_one("#entity-table", DataTable)
        for key, label in (
            ("id", "entity"),
            ("state", "state"),
            ("at", "changed"),
            ("name", "name"),
        ):
            entities.add_column(label, key=key)
        snaps = self.query_one("#snapshot-table", DataTable)
        for key, label in (
            ("label", "label"),
            ("profile", "profile"),
            ("lived", "lived until"),
            ("size", "size"),
        ):
            snaps.add_column(label, key=key)
        for widget_id, title in (
            ("ha-log", "Home Assistant log (l to scroll)"),
            ("entity-table", "Entities (e)"),
            ("sim-log", "Simulator log (l to scroll)"),
            ("snapshot-table", "Snapshots (g)"),
            ("score-out", "Score (l to scroll)"),
            ("activity-log", "Activity (l to scroll)"),
        ):
            self.query_one(f"#{widget_id}").border_title = title
        self.refresh_instances()
        self.refresh_snapshots()
        self.set_interval(LIST_EVERY, self.refresh_instances)
        self.set_interval(LIST_EVERY, self.refresh_entities)
        self.set_interval(FOLLOW_EVERY, self.follow_logs)
        table.focus()

    def on_resize(self, event: events.Resize) -> None:
        """Drop the banner on a short terminal, where the list needs the room."""
        self.query_one("#logo").display = event.size.height >= logo.MIN_ROWS

    # -- what is selected -----------------------------------------------

    @property
    def row(self) -> model.InstanceRow | None:
        """The highlighted instance, if there is one."""
        return self.rows.get(self.selected) if self.selected else None

    @property
    def active_tab(self) -> str:
        """Which tab is showing."""
        return self.query_one("#tabs", TabbedContent).active

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        """Grey out what can't be done to the highlighted instance."""
        del parameters
        row = self.row
        if action in {
            "start",
            "stop",
            "restart",
            "destroy",
            "simulation",
            "snapshot",
            "open",
        }:
            if row is None or (
                row.state in {"building", "broken"} and action != "destroy"
            ):
                return False
            if row.name in self.busy:
                return False
            if action == "start":
                return row.state == "stopped"
            if action in {"stop", "restart", "open", "simulation"}:
                return row.state == "running"
        return True

    @on(DataTable.RowHighlighted, "#instances")
    def _highlighted(self, event: DataTable.RowHighlighted) -> None:
        name = event.row_key.value if event.row_key else None
        if name != self.selected:
            self.selected = name
            self.refresh_bindings()
            self.show_active_tab()

    @on(TabbedContent.TabActivated)
    def _tab_activated(self, event: TabbedContent.TabActivated) -> None:
        del event
        self.show_active_tab()

    def show_active_tab(self) -> None:
        """Bring the visible tab up to date for the highlighted instance."""
        tab = self.active_tab
        if tab == "overview":
            self.show_overview()
        elif tab == "log":
            self.follow_logs()
        elif tab == "entities":
            self.refresh_entities()
        elif tab == "simulation":
            self.show_simulation()
            self.follow_logs()
        elif tab == "snapshots":
            self.refresh_snapshots()

    # -- the instance list ----------------------------------------------

    def refresh_instances(self) -> None:
        """Re-read the instances on disk and update the list in place."""
        rows = {row.name: row for row in model.discover(self.root)}
        self.rows = rows
        table = self.query_one("#instances", DataTable)
        names = list(rows)
        if names != [key.value for key in table.rows]:
            table.clear()
            for name in names:
                table.add_row(*self._cells(rows[name]), key=name)
            if self.selected in rows:
                table.move_cursor(row=names.index(self.selected))
            elif names:
                table.move_cursor(row=0)
        else:
            for name in names:
                for column, cell in zip(
                    ("name", "state", "profile", "sim"),
                    self._cells(rows[name]),
                    strict=True,
                ):
                    table.update_cell(name, column, cell)
        hint = self.query_one("#empty-hint", Static)
        hint.update(f"No instances in {self.root}. Press n to build one.")
        hint.display = not names
        if self.selected is None and names:
            self.selected = names[0]
        elif self.selected not in rows:
            self.selected = names[0] if names else None
        self.refresh_bindings()
        if self.active_tab == "overview":
            self.show_overview()

    def _cells(self, row: model.InstanceRow) -> list[Text]:
        """An instance's cells in the list."""
        state = "working..." if row.name in self.busy else row.state
        style = "yellow" if row.name in self.busy else STATE_STYLE.get(row.state, "")
        return [
            Text(row.name),
            Text(state, style=style),
            Text(row.profile or "-"),
            Text("on" if row.simulating else "", style="cyan"),
        ]

    # -- tabs -----------------------------------------------------------

    def show_overview(self) -> None:
        """Describe the highlighted instance."""
        out = Text()
        row = self.row
        if row is None:
            out.append("No instance selected.\n", style="dim")
        elif row.state == "broken":
            out.append(f"{row.name} can't be read\n", style="bold red")
            out.append(f"{row.problem}\n")
        else:
            try:
                pairs = model.overview(Instance.load(row.path))
            except (InstanceError, OSError, ValueError, KeyError) as err:
                pairs = [("error", str(err))]
            out.append(f"{row.name}\n\n", style="bold")
            for label, value in pairs:
                out.append(f"{label:<14}", style="dim")
                out.append(f"{value}\n")
        out.append("\nPlugins\n", style="bold")
        for name, plugin in self._plugins().items():
            out.append(f"{name:<14}", style="dim")
            out.append(f"{plugin.title} ({plugin.domain})\n")
        self.query_one("#overview-text", Static).update(out)

    def _plugins(self) -> dict[str, plugins.Plugin]:
        """The plugins of the project the UI runs in."""
        try:
            return plugins.available(self.cwd.resolve())
        except PluginError:
            return {}

    def follow_logs(self) -> None:
        """Show what the visible log tab's file has gained."""
        row = self.row
        tab = self.active_tab
        if tab == "log":
            self._follow("ha-log", row.path / "home-assistant.log" if row else None)
        elif tab == "simulation":
            self._follow("sim-log", row.path / "simulator.log" if row else None)
            self.show_simulation()

    def _follow(self, widget_id: str, path: Path | None) -> None:
        """Keep a log widget showing the end of one file."""
        widget = self.query_one(f"#{widget_id}", RichLog)
        follower = self._followers.get(widget_id)
        if path is None:
            self._followers.pop(widget_id, None)
            widget.clear()
            return
        if follower is None or follower.path != path:
            follower = self._followers[widget_id] = model.LogFollower(path)
            widget.clear()
        lines = follower.poll()
        if follower.restarted:
            widget.clear()
        for line in lines:
            widget.write(Text(line))

    def refresh_entities(self) -> None:
        """Fetch the highlighted instance's entity states, if it is running."""
        row = self.row
        if self.active_tab != "entities":
            return
        if row is None or row.state != "running":
            self._states, self._states_for = [], None
            self.render_entities()
            return
        self.fetch_entities(row.name, row.path)

    @work(thread=True, exclusive=True, group="entities")
    def fetch_entities(self, name: str, path: Path) -> None:
        """Ask Home Assistant for every state (off the UI thread)."""
        try:
            states = Instance.load(path).client().states()
        except InstanceError, ApiError, OSError, ValueError, KeyError:
            return
        self.call_from_thread(self._entities_arrived, name, states)

    def _entities_arrived(self, name: str, states: list[dict[str, Any]]) -> None:
        if name == self.selected:
            self._states, self._states_for = states, name
            self.render_entities()

    @on(Input.Changed, "#entity-filter")
    def _filter_changed(self) -> None:
        self.render_entities()

    def render_entities(self) -> None:
        """Fill the entities table from the latest states and the filter."""
        table = self.query_one("#entity-table", DataTable)
        needle = self.query_one("#entity-filter", Input).value
        rows = (
            model.entity_rows(self._states, needle)
            if self._states_for == self.selected
            else []
        )
        keep: str | None = None
        if table.row_count:
            keep = table.coordinate_to_cell_key(table.cursor_coordinate).row_key.value
        table.clear()
        for entity_id, state, name, changed in rows:
            table.add_row(entity_id, state, changed, name, key=entity_id)
        if keep is not None and keep in {row[0] for row in rows}:
            table.move_cursor(row=table.get_row_index(keep))

    def show_simulation(self) -> None:
        """Say whether the highlighted instance is being simulated."""
        row = self.row
        if row is None:
            text = "No instance selected."
        elif row.state != "running":
            text = f"{row.name} is not running, so nothing is simulated."
        elif row.simulating:
            text = (
                f"{row.name} is simulating: the mock sensors follow the profile's "
                "routine in real time.\nTurn input_boolean.harness_pause_simulation "
                "on in Home Assistant to pause it."
            )
        else:
            text = f"{row.name} is running without the live simulation."
        self.query_one("#sim-status", Static).update(text)
        button = self.query_one("#sim-toggle", Button)
        button.label = f"{'Stop' if row and row.simulating else 'Start'} simulation (p)"
        button.variant = "warning" if row and row.simulating else "success"
        button.disabled = not self.check_action("simulation", ())

    def refresh_snapshots(self) -> None:
        """List the snapshots on disk."""
        table = self.query_one("#snapshot-table", DataTable)
        table.clear()
        try:
            found = snapshots.all_snapshots(self.cwd / snapshots.SNAPSHOT_DIR)
        except (OSError, ValueError, KeyError) as err:
            self.notify(f"can't read the snapshots: {err}", severity="error")
            return
        for snapshot in found:
            until = snapshot.lived_until
            lived = f"{until.astimezone():%a %d %b %H:%M}" if until else "no history"
            size = f"{snapshot.path.stat().st_size / 1e6:.0f} MB"
            table.add_row(
                snapshot.label,
                str(snapshot.manifest.get("profile") or "?"),
                lived,
                size,
                key=snapshot.label,
            )

    # -- running things -------------------------------------------------

    def operate(
        self,
        label: str,
        argv: Sequence[str],
        *,
        subject: str,
        tee: str | None = None,
    ) -> None:
        """Run a harness command in the background, logging it on the Activity tab.

        Args:
            label: What it is ("starting dev").
            argv: The arguments after ``harness``.
            subject: The instance it concerns; one operation at a time on it.
            tee: A log widget that also gets the output, cleared first.
        """
        self.operate_steps(label, [argv], subject=subject, tee=tee)

    def operate_steps(
        self,
        label: str,
        steps: Sequence[Sequence[str]],
        *,
        subject: str,
        tee: str | None = None,
    ) -> None:
        """Run harness commands one after another, as one operation.

        It stops at the first that fails. Arguments as for ``operate``, with
        a list of commands in place of one.
        """
        if subject in self.busy:
            self.notify(f"{subject} is busy", severity="warning")
            return
        self.busy.add(subject)
        if tee:
            self.query_one(f"#{tee}", RichLog).clear()
        self.refresh_instances()
        self.write_activity(f"-- {label}", tee=None)
        self._run(label, [list(argv) for argv in steps], subject, tee)

    @work(thread=True, group="operations")
    def _run(
        self, label: str, steps: list[list[str]], subject: str, tee: str | None
    ) -> None:
        def log(line: str) -> None:
            self.call_from_thread(self.write_activity, line, tee)

        ok = operations.run_steps(label, steps, log, cwd=self.cwd)
        self.call_from_thread(self._finished, label, subject, ok)

    def _finished(self, label: str, subject: str, ok: bool) -> None:
        self.busy.discard(subject)
        self.notify(
            f"{label}: {'done' if ok else 'failed, see Activity'}",
            severity="information" if ok else "error",
        )
        self.refresh_instances()
        self.refresh_snapshots()
        self.show_active_tab()

    def write_activity(self, line: str, tee: str | None = None) -> None:
        """Add a line to the Activity tab (and a second log, if asked)."""
        stamp = datetime.now().strftime("%H:%M:%S")
        self.query_one("#activity-log", RichLog).write(Text(f"{stamp}  {line}"))
        if tee:
            self.query_one(f"#{tee}", RichLog).write(Text(line))

    # -- actions --------------------------------------------------------

    def action_tab(self, tab_id: str) -> None:
        """Show a tab."""
        self.query_one("#tabs", TabbedContent).active = tab_id

    def action_refresh(self) -> None:
        """Re-read everything now."""
        self.refresh_instances()
        self.show_active_tab()

    def action_new(self) -> None:
        """Ask what to build, then build it."""
        try:
            defaults = (
                ", ".join(plugins.default_integrations(self.cwd.resolve())) or "none"
            )
        except PluginError:
            defaults = "none"
        name = "dev"
        count = 2
        while name in self.rows:
            name, count = f"dev{count}", count + 1
        screen = NewScreen(
            profiles=[
                (f"{key}: {PROFILES[key].description[:50]}", key)
                for key in sorted(PROFILES)
            ],
            default_profile=DEFAULT_PROFILE,
            default_integrations=defaults,
            plugin_names=sorted(self._plugins()),
            taken=set(self.rows),
            name=name,
        )

        def build(spec: operations.NewInstance | None) -> None:
            if spec is not None:
                self.selected = spec.name
                self.operate(
                    f"building {spec.name}",
                    operations.new_argv(spec),
                    subject=spec.name,
                )

        self.push_screen(screen, build)

    def action_start(self) -> None:
        """Start the highlighted instance."""
        if (row := self.row) and self.check_action("start", ()):
            self.operate(
                f"starting {row.name}",
                operations.start_argv(row.path),
                subject=row.name,
            )

    def action_stop(self) -> None:
        """Stop the highlighted instance."""
        if (row := self.row) and self.check_action("stop", ()):
            self.operate(
                f"stopping {row.name}", operations.stop_argv(row.path), subject=row.name
            )

    def action_restart(self) -> None:
        """Stop the highlighted instance and start it again, keeping its simulation."""
        if (row := self.row) and self.check_action("restart", ()):
            self.operate_steps(
                f"restarting {row.name}",
                [
                    operations.stop_argv(row.path),
                    operations.start_argv(row.path, simulate=row.simulating),
                ],
                subject=row.name,
            )

    def action_focus_on(self, selector: str, tab: str | None = None) -> None:
        """Move the keyboard to a widget, showing its tab first.

        Args:
            selector: The widget's CSS selector.
            tab: The tab it is on, if it isn't always showing.
        """
        if tab:
            self.action_tab(tab)
        self.call_after_refresh(self.query_one(selector).focus)

    def action_focus_log(self) -> None:
        """Move the keyboard to the visible tab's log, to scroll it."""
        if selector := TAB_LOGS.get(self.active_tab):
            self.call_after_refresh(self.query_one(selector).focus)

    def action_destroy(self) -> None:
        """Delete the highlighted instance, after asking."""
        if not (row := self.row) or row.name in self.busy:
            return

        def destroy(sure: bool | None) -> None:
            if sure:
                self.operate(
                    f"destroying {row.name}",
                    operations.destroy_argv(row.path),
                    subject=row.name,
                )

        self.push_screen(
            ConfirmScreen(
                f"Destroy {row.name}? This deletes its directory.",
                yes="Destroy",
                danger=True,
            ),
            destroy,
        )

    def action_snapshot(self) -> None:
        """Snapshot the highlighted instance (stopping it for the copy), asking its name."""
        if not (row := self.row) or not self.check_action("snapshot", ()):
            return

        def take(label: str | None) -> None:
            if label:
                self.operate(
                    f"snapshotting {row.name}",
                    operations.snapshot_argv(row.path, label),
                    subject=row.name,
                )

        self.push_screen(
            PromptScreen(
                f"Snapshot {row.name} as", value=row.name, placeholder="a label"
            ),
            take,
        )

    def action_simulation(self) -> None:
        """Turn the live simulation on or off for the highlighted instance."""
        if (row := self.row) and self.check_action("simulation", ()):
            self.set_simulation(row.name, row.path, not row.simulating)

    @work(thread=True, group="simulation")
    def set_simulation(self, name: str, path: Path, on: bool) -> None:
        """Start or stop the simulation companion (off the UI thread)."""
        try:
            instance = Instance.load(path)
            if on:
                instance.start_simulator()
            else:
                instance.stop_simulator()
        except (InstanceError, OSError, ValueError) as err:
            self.call_from_thread(self.notify, f"{name}: {err}", severity="error")
            return
        self.call_from_thread(
            self.notify, f"{name}: simulation {'on' if on else 'off'}"
        )
        self.call_from_thread(self.refresh_instances)
        self.call_from_thread(self.show_active_tab)

    def action_open(self) -> None:
        """Open the highlighted instance in the browser."""
        if (row := self.row) and row.url and self.check_action("open", ()):
            webbrowser.open(row.url)
            self.notify(f"opened {row.url} (login dev / devpassword)")

    def action_command(self) -> None:
        """Run any harness command, such as one a plugin adds."""
        suggestion = f"--dir {shlex.quote(str(self.row.path))}" if self.row else ""

        def run(text: str | None) -> None:
            if not text:
                return
            try:
                argv = shlex.split(text)
            except ValueError as err:
                self.notify(f"can't read that command: {err}", severity="error")
                return
            self.operate(
                f"harness {argv[0]}",
                argv,
                subject=f"command:{argv[0]}",
                tee="activity-log",
            )

        self.push_screen(
            PromptScreen(
                "harness (any command, such as one a plugin adds)",
                placeholder=f"e.g. score {suggestion}".strip(),
            ),
            run,
        )

    def action_quit(self) -> None:
        """Quit, asking first if something is still running."""
        if not self.busy:
            self.exit()
            return

        def leave(sure: bool | None) -> None:
            if sure:
                self.exit()

        self.push_screen(
            ConfirmScreen(
                f"Still running: {', '.join(sorted(self.busy))}. Quit anyway? "
                "Instances keep running; unfinished builds may be left half-made.",
                yes="Quit",
                danger=True,
            ),
            leave,
        )

    # -- buttons --------------------------------------------------------

    @on(Button.Pressed, "#sim-toggle")
    def _sim_toggle(self) -> None:
        self.action_simulation()

    @on(Button.Pressed, "#snap-take")
    def _snap_take(self) -> None:
        self.action_snapshot()

    @on(Button.Pressed, "#snap-restore")
    def _snap_restore(self) -> None:
        self.action_restore()

    def action_restore(self) -> None:
        """Restore the highlighted snapshot into a new instance, asking its name."""
        self.action_tab("snapshots")
        table = self.query_one("#snapshot-table", DataTable)
        if not table.row_count:
            self.notify("no snapshots to restore", severity="warning")
            return
        label = (
            table.coordinate_to_cell_key(table.cursor_coordinate).row_key.value or ""
        )
        name = label
        while name in self.rows:
            name += "-2"

        def restore(answer: str | None) -> None:
            if answer:
                self.selected = answer
                self.operate(
                    f"restoring {label}",
                    operations.restore_argv(label, answer),
                    subject=answer,
                )

        self.push_screen(
            PromptScreen(
                f"Restore {label} into a new instance",
                value=name,
                taken=set(self.rows),
                taken_message="an instance with that name exists",
            ),
            restore,
        )

    @on(Button.Pressed, "#score-run")
    @on(Input.Submitted, "#score-hours")
    @on(Input.Submitted, "#score-entity")
    def _score(self) -> None:
        self.action_score()

    def action_score(self) -> None:
        """Score the highlighted instance with what the Score tab's fields say."""
        self.action_tab("score")
        row = self.row
        if row is None or row.state == "broken":
            self.notify("select an instance to score", severity="warning")
            return
        hours_text = self.query_one("#score-hours", Input).value.strip()
        try:
            hours = float(hours_text) if hours_text else None
        except ValueError:
            self.notify("hours must be a number", severity="error")
            return
        entity = self.query_one("#score-entity", Input).value.strip() or None
        self.operate(
            f"scoring {row.name}",
            operations.score_argv(row.path, hours=hours, entity=entity),
            subject=row.name,
            tee="score-out",
        )
