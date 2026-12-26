"""The main screen."""

from __future__ import annotations

import asyncio
import gzip
import json
import os
import re
import time
import uuid
import webbrowser
from pathlib import Path

import psutil
from rich.text import Text
from textual import events, on, work
from textual.app import App, ComposeResult, ScreenStackError
from textual.binding import Binding
from textual.containers import Center, Horizontal, Vertical, VerticalScroll
from textual.content import Content
from textual.css.query import NoMatches
from textual.message import Message
from textual.suggester import SuggestFromList
from textual.widgets import (
    Button, Collapsible, ContentSwitcher, DataTable, Footer, Input, ListView, RichLog, Select, Static, Switch,
    TabbedContent, TabPane,
)
from textual.widgets._toast import Toast, ToastHolder, ToastRack

from .. import CopperError, __version__, backup, content, loaders, models, process, setup, supervisor
from ..models import KINDS, Server
from ..process import LogTail, Status
from .browse import Browse
from .modals import Confirm, FileViewer, ShortcutsModal, ThemePicker, open_path
from .theme import COPPER, STATES, THEMES
from .widgets import Activity, ClosableToast, Field, Meter, ServerCard, ago, explain, size, when
from .wizard import Wizard

COMMANDS = ["help", "list", "say ", "op ", "deop ", "whitelist add ", "whitelist on", "kick ", "ban ", "pardon ", "save-all",
            "time set day", "time set night", "weather clear", "weather rain", "gamemode creative ", "gamemode survival ",
            "difficulty peaceful", "difficulty easy", "difficulty normal", "difficulty hard", "tp ", "give ", "seed"]

# key -> label, hint, default, choices ("bool" for a switch, None for text)
COMMON = {
    "motd": ("Motd", "Shown in the multiplayer list", "A Minecraft Server", None),
    "server-port": ("Port", "What players connect to", "25565", None),
    "max-players": ("Player limit", "", "20", None),
    "gamemode": ("Game mode", "For new players", "survival", ("survival", "creative", "adventure", "spectator")),
    "difficulty": ("Difficulty", "", "easy", ("peaceful", "easy", "normal", "hard")),
    "hardcore": ("Hardcore", "Players get one life", "false", "bool"),
    "white-list": ("Whitelist", "Only let in players you add", "false", "bool"),
    "online-mode": ("Offline mode", "Lets anyone join under any name without checking accounts", "true", "bool"),
    "view-distance": ("View distance", "In chunks; lower it if the server lags", "10", None),
    "simulation-distance": ("Simulation distance", "In chunks", "10", None),
}
SECRET = re.compile("password|secret")
PLAYER_NAME = re.compile(r"[A-Za-z0-9_]{1,16}")
TEXT_EXTS = {
    ".properties", ".yml", ".yaml", ".json", ".toml", ".txt", ".log", ".cfg",
    ".conf", ".ini", ".mcmeta", ".sh", ".bat", ".cmd", ".md", ".xml", ".csv",
}
MAX_PREVIEW_BYTES = 512 * 1024
MAX_LOG_LINES = 2000


def _read_json_names(path: Path) -> list[str]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, list):
            return [str(entry["name"]) for entry in data if isinstance(entry, dict) and entry.get("name")]
    except (OSError, ValueError):
        pass
    return []


class FilesTable(DataTable):
    """Open folders and files on a single click as well as Enter."""

    class Opened(Message):
        def __init__(self, table: FilesTable, row_index: int) -> None:
            super().__init__()
            self.table = table
            self.row_index = row_index

        @property
        def control(self) -> FilesTable:
            return self.table

    def _on_click(self, event: events.Click) -> None:
        meta = event.style.meta
        row = meta.get("row")
        if row is not None and "column" in meta and row >= 0 and row < self.row_count and row != self.cursor_row:
            self.post_message(self.Opened(self, row))


class ConsoleInput(Input):
    """Remembers what you typed: up and down walk through it."""

    BINDINGS = [Binding("up", "older", show=False), Binding("down", "newer", show=False)]

    def __init__(self, **kwargs) -> None:
        super().__init__(**kwargs)
        self.past: list[str] = []
        self.at = 0

    def remember(self, line: str) -> None:
        if not self.past or self.past[-1] != line:
            self.past.append(line)
        self.at = len(self.past)

    def _step(self, by: int) -> None:
        self.at = max(0, min(len(self.past), self.at + by))
        self.value = self.past[self.at] if self.at < len(self.past) else ""
        self.cursor_position = len(self.value)

    def action_older(self) -> None:
        self._step(-1)

    def action_newer(self) -> None:
        self._step(1)


class CopperApp(App):
    TITLE = "copper"
    CSS_PATH = "copper.tcss"
    HORIZONTAL_BREAKPOINTS = [(0, "-narrow"), (100, "-wide")]
    VERTICAL_BREAKPOINTS = [(0, "-short"), (30, "-tall")]
    BINDINGS = [
        Binding("n", "new", "New"),
        Binding("s", "power", "Start/stop"),
        Binding("r", "restart", "Restart"),
        Binding("k", "kill_key", "Kill", show=False),
        Binding("a", "browse", "Content"),
        Binding("b", "backup_key", "Back up", show=False),
        Binding("u", "update_key", "Update all", show=False),
        Binding("o", "open_folder_key", "Open folder", show=False),
        Binding("slash", "command", "Command"),
        Binding("l", "tab('logs')", "Logs", show=False),
        Binding("p", "tab('players-tab')", "Players", show=False),
        Binding("f", "tab('files')", "Files", show=False),
        Binding("left_square_bracket", "prev_tab", "Previous tab", show=False),
        Binding("right_square_bracket", "next_tab", "Next tab", show=False),
        Binding("ctrl+s", "save_settings_key", "Save settings", show=False),
        Binding("ctrl+f", "find", "Find", priority=True, show=False),
        Binding("t", "choose_theme", "Theme"),
        Binding("x", "dismiss_toasts", "Dismiss notices", show=False),
        Binding("question_mark", "shortcuts", "Shortcuts"),
        *(Binding(str(i), f"tab('{t}')", show=False) for i, t in enumerate(("console", "logs", "players-tab", "content", "files", "backups", "settings"), 1)),
        Binding("ctrl+q", "quit", "Quit"),
    ]

    def __init__(self) -> None:
        super().__init__()
        self.server: Server | None = None
        self.status = Status()
        self.tail: LogTail | None = None
        self.proc: psutil.Process | None = None
        self.items: list[models.Content] = []
        self.saved: list[backup.Backup] = []
        self.file_entries: list[tuple[str, Path | None, bool]] = []  # (label, path, is_dir)
        self.files_dir: Path | None = None
        self.files_snapshot: tuple | None = None
        self.log_paths: dict[str, Path] = {}
        self.active_log_lines: list[str] = []
        self.console_filter: str = ""
        self.log_filter: str = ""
        self.file_filter: str = ""
        self.active_players: list[str] = []
        self.players_snapshot: tuple | None = None
        self.revealed_ips: set[str] = set()
        self.fields: dict[str, Input | Select | Switch] = {}
        self.busy: set[str] = set()  # slugs with a long job running
        self.address = process.lan_address()

    def compose(self) -> ComposeResult:
        with Horizontal(id="top"):
            yield Static(f"[b $primary]▟▙ copper[/] [$muted]v{__version__}[/]", id="brand")
            yield Static("", id="summary")
        with Horizontal(id="body"):
            with Vertical(id="sidebar"):
                yield ListView(id="servers")
                yield Button("New server", id="new", variant="primary")
            with ContentSwitcher(initial="empty", id="main"):
                with Vertical(id="empty"):
                    yield Static("[$primary]▟██▙\n██[/][$secondary]██\n[/][$primary]▜█[/][$secondary]█▛[/]", id="ingot")
                    yield Static("[b]Run a Minecraft server on this computer[/b]\n[$muted]Pick Paper, Fabric, NeoForge or another, choose a version,\nand copper sets up the rest, Java included.[/]", id="pitch")
                    with Center():
                        yield Button("Create your first server", id="new-first", variant="primary")
                with Vertical(id="detail"):
                    with Horizontal(id="head"):
                        with Vertical(id="heading"):
                            yield Static(id="title")
                            yield Static(id="subtitle")
                        yield Button("Start", id="power", variant="success")
                        yield Button("Restart", id="restart")
                        yield Button("Kill", id="kill", variant="error")
                    with Vertical(id="access-row"):
                        yield Button("Reveal IP", id="ip-spoiler")
                        with Horizontal(id="lan-row"):
                            yield Static(
                                "[$warning]⚠[/] [$muted]LAN only — to allow players over the internet use[/]",
                                id="lan-note",
                            )
                            yield Button("Playit.gg", id="playit-btn")
                    with Horizontal(id="meters"):
                        yield Meter("CPU", id="cpu")
                        yield Meter("Memory", id="ram")
                        yield Meter("Players", history=False, id="players")
                    yield Activity()
                    with TabbedContent(id="tabs", initial="console"):
                        with TabPane("Console", id="console"):
                            yield Input(placeholder="Filter console output (Esc to clear)", id="console-find", classes="find-bar")
                            yield RichLog(id="log", wrap=True, min_width=20, max_lines=5000)
                            yield ConsoleInput(placeholder="Type a server command, e.g. whitelist add Steve", id="command", suggester=SuggestFromList(COMMANDS))
                        with TabPane("Logs", id="logs"):
                            with Horizontal(id="logs-bar"):
                                yield Select([], allow_blank=True, prompt="No logs yet", id="log-select")
                                yield Button("Refresh", id="logs-refresh")
                                yield Button("Open folder", id="logs-open-dir")
                            yield Input(placeholder="Filter log lines (Esc to clear)", id="log-find", classes="find-bar")
                            yield RichLog(id="log-view", wrap=True, min_width=20, max_lines=MAX_LOG_LINES)
                            yield Static("No logs yet. Start the server to generate logs.", id="no-logs", classes="blank")
                        with TabPane("Players", id="players-tab"):
                            with Horizontal(classes="buttons tab-buttons"):
                                yield Button("Refresh", id="player-refresh")
                                yield Button("Deop", id="player-deop")
                                yield Button("Make op", id="player-op")
                                yield Button("Kick", id="player-kick", variant="warning")
                                yield Button("Ban", id="player-ban", variant="error")
                            yield DataTable(id="player-list", cursor_type="row", zebra_stripes=True)
                            yield Static("Start the server to see active players.", id="no-players", classes="blank")
                        with TabPane("Content", id="content"):
                            with Horizontal(classes="buttons tab-buttons"):
                                yield Button("Remove", id="remove")
                                yield Button("On/off", id="toggle")
                                yield Button("Update all", id="update")
                                yield Button("Add content", id="add-content", variant="primary")
                            yield DataTable(id="items", cursor_type="row", zebra_stripes=True)
                            yield Static("Nothing installed yet.", id="no-items", classes="blank")
                        with TabPane("Files", id="files"):
                            with Horizontal(id="files-bar"):
                                yield Button("Up", id="files-up")
                                yield Static("/", id="files-path", markup=False)
                                yield Button("Refresh", id="files-refresh")
                                yield Button("Open folder", id="files-open-dir")
                            yield Input(placeholder="Filter files (Esc to clear)", id="file-find", classes="find-bar")
                            yield FilesTable(id="file-list", cursor_type="row", zebra_stripes=True)
                            yield Static("This folder is empty.", id="no-files", classes="blank")
                        with TabPane("Backups", id="backups"):
                            with Horizontal(classes="buttons tab-buttons"):
                                yield Button("Delete", id="drop-backup")
                                yield Button("Restore", id="restore")
                                yield Button("Back up now", id="backup", variant="primary")
                            yield DataTable(id="saved", cursor_type="row", zebra_stripes=True)
                            yield Static("No backups yet. A backup is a copy of the world you can go back to.", id="no-saved", classes="blank")
                        with TabPane("Settings", id="settings"):
                            with Horizontal(classes="buttons tab-buttons"):
                                yield Button("Delete server", id="delete", variant="error")
                                yield Button("Open folder", id="folder")
                                yield Button("Save changes", id="save", variant="primary")
                            yield VerticalScroll(id="form")
        yield Footer(show_command_palette=False)

    async def on_mount(self) -> None:
        for theme in THEMES:
            self.register_theme(theme)
        self.theme = "copper"
        self.query_one("#items", DataTable).add_columns("", "Name", "Type", "Version", "Notes")
        self.query_one("#saved", DataTable).add_columns("Made", "Size", "Name")
        self.query_one("#player-list", DataTable).add_columns("Player", "Role")
        self.query_one("#file-list", DataTable).add_columns("Name", "Type", "Size")
        await self.reload_servers()
        self.set_interval(1, self.poll)
        self.set_interval(0.2, self.follow_log)

    # --- Servers --------------------------------------------------------------

    async def reload_servers(self, select: str | None = None) -> None:
        servers = models.all_servers()
        view = self.query_one("#servers", ListView)
        await view.clear()
        cards = [ServerCard(s) for s in servers]
        await view.extend(cards)
        wanted = select or (self.server.slug if self.server else None)
        index = next((i for i, s in enumerate(servers) if s.slug == wanted), 0)
        self.query_one("#main", ContentSwitcher).current = "detail" if servers else "empty"
        self.query_one("#sidebar").display = bool(servers)
        if servers:
            view.index = index
            view.focus()
            await self.open_server(servers[index])
        else:
            self.server = None
            self.query_one("#new-first").focus()
        self.refresh_bindings()
        self.poll()

    @on(ListView.Highlighted, "#servers")
    async def highlighted(self, event: ListView.Highlighted) -> None:
        if isinstance(event.item, ServerCard) and event.item.server is not self.server and event.item.is_attached:
            await self.open_server(event.item.server)
            self.poll()

    async def open_server(self, server: Server) -> None:
        self.server = server
        self.status = Status()
        self.proc = None
        self.tail = LogTail(server.log_file)
        self.files_dir = server.dir.resolve()
        self.files_snapshot = None
        self.players_snapshot = None
        self.query_one("#log", RichLog).clear()
        for meter in self.query(Meter):
            meter.reset()
        self.query_one(Activity).clear_report()
        self.show_status()
        self.follow_log()
        self.show_items()
        self.show_backups()
        self.show_players(force=True)
        self.show_files()
        self.show_logs()
        await self.build_form()

    @work(exclusive=True, group="poll")
    async def poll(self) -> None:
        cards = list(self.query(ServerCard))
        states = await asyncio.gather(*(process.status(c.server) for c in cards))
        try:
            self.show_poll(cards, states)
        except NoMatches:
            pass  # quitting: the widgets go before the timers do

    def show_poll(self, cards: list[ServerCard], states: list[Status]) -> None:
        for card, status in zip(cards, states):
            if card.is_attached:
                card.show(status)
            if card.server is self.server:
                if status.state == "crashed" and self.status.alive:
                    self.notify("The console shows what went wrong.", title=f"{card.server.name} crashed", severity="error", markup=False)
                self.status = status
        up = sum(s.state == "running" for s in states)
        self.query_one("#summary", Static).update(f"[$muted]{len(cards)} server{'' if len(cards) == 1 else 's'}, {up} running[/]" if cards else "")
        if self.server:
            self.show_status()
            self.measure()
            self.show_players()
            self._auto_refresh_files()

    def show_status(self) -> None:
        s, st = self.server, self.status
        glyph, colour, words = STATES[st.state]
        facts = [f"{loaders.get(s.loader).name} {s.mc_version}"]
        spoiler = self.query_one("#ip-spoiler", Button)
        access_row = self.query_one("#access-row")
        if st.state == "running":
            facts.append(f"up {ago(time.time() - st.started)}")
            access_row.display = True
            if s.slug in self.revealed_ips:
                spoiler.label = f"{self.address}:{s.port}"
                spoiler.tooltip = "Click to hide IP"
            else:
                spoiler.label = "Reveal IP"
                spoiler.tooltip = "Click to show your local IP address"
            spoiler.refresh(layout=True)
        else:
            self.revealed_ips.discard(s.slug)
            facts.append(f"port {s.port}")
            access_row.display = False
        self.query_one("#title", Static).update(Content.from_markup(f"[b]$name[/b]  [{colour}]{glyph} {words}[/]", name=s.name))
        self.query_one("#subtitle", Static).update(Content.from_markup("[$muted]$facts[/]", facts="  ·  ".join(facts)))
        power = self.query_one("#power", Button)
        power.label = "Stop" if st.alive else "Start"
        power.variant = "default" if st.alive else "success"
        power.disabled = st.state == "stopping" or s.slug in self.busy
        can_kill = st.state in ("stopping", "detached")
        restart_btn = self.query_one("#restart", Button)
        kill_btn = self.query_one("#kill", Button)
        restart_btn.display = not can_kill
        restart_btn.disabled = st.state != "running" or s.slug in self.busy
        kill_btn.display = can_kill
        command = self.query_one("#command", Input)
        command.disabled = st.state not in ("running", "starting")

    def measure(self) -> None:
        s, st = self.server, self.status
        cpu, ram, players = (self.query_one(i, Meter) for i in ("#cpu", "#ram", "#players"))
        if not st.java_pid:
            self.proc = None
            for meter in (cpu, ram, players):
                meter.reset()
            return
        try:
            if self.proc is None or self.proc.pid != st.java_pid:
                self.proc = psutil.Process(st.java_pid)
                self.proc.cpu_percent()
            percent = self.proc.cpu_percent() / (psutil.cpu_count() or 1)
            used = self.proc.memory_info().rss
        except psutil.Error:
            self.proc = None
            return
        cpu.push(f"{percent:.0f}%", percent / 100)
        ram.push(f"{used / 2**30:.1f} of {s.memory_mb / 1024:g} GB", used / (s.memory_mb * 2**20))
        limit = s.properties.get("max-players", "20")
        online = self.current_players()
        players.push(f"{len(online)} of {limit}", detail=", ".join(online))

    # --- Long jobs --------------------------------------------------------------

    def job(self, server: Server, coro, done: str = "", after=None) -> None:
        """Run one long task per server, with its progress shown above the tabs."""
        if server.slug in self.busy:
            coro.close()
            self.notify(f"{server.name} is busy. Wait for the current task to finish.", severity="warning", markup=False)
            return
        self.busy.add(server.slug)
        self.run_worker(self._job(server, coro, done, after), exit_on_error=False)

    async def _job(self, server: Server, coro, done: str, after) -> None:
        try:
            result = await coro
            if done:
                self.notify(done, markup=False)
        except Exception as e:  # nothing above this would report it
            self.notify(explain(e), severity="error", title=server.name, markup=False, timeout=10)
            result = None
        finally:
            self.busy.discard(server.slug)
        if self.server is server:
            self.query_one(Activity).clear_report()
        if after:
            after(result)
        self.poll()

    def reporter(self, server: Server):
        activity = self.query_one(Activity)

        def report(message: str, done: int = 0, total: int = 0) -> None:
            if self.server is server:
                activity.report(message, done, total)

        return report

    # --- Power --------------------------------------------------------------------

    @on(Button.Pressed, "#ip-spoiler")
    @work
    async def toggle_ip_spoiler(self) -> None:
        if not (s := self.server) or self.status.state != "running":
            return
        if s.slug in self.revealed_ips:
            self.revealed_ips.discard(s.slug)
            self.show_status()
            return
        ok = await self.push_screen_wait(Confirm(
            "Reveal local IP address?",
            "This uncovers your local network IP on screen (be careful when sharing screenshots or streams).\n\n"
            "Players over the internet cannot join this server directly. "
            "If you want friends over the internet to join, use Playit.gg.",
            "Reveal IP",
            danger=False,
        ))
        if ok and self.server is s:
            self.revealed_ips.add(s.slug)
            self.show_status()

    @on(Button.Pressed, "#playit-btn")
    def open_playit(self) -> None:
        url = "https://playit.gg"
        try:
            opened = webbrowser.open(url)
        except Exception:
            opened = False
        if opened:
            self.notify(url, title="Opened Playit.gg", timeout=3, markup=False)
        else:
            self.notify(f"Visit {url} in your browser.", title="Playit.gg", timeout=5, markup=False)

    @on(Button.Pressed, "#power")
    @work
    async def action_power(self) -> None:
        if not (s := self.server) or self.status.state == "stopping":
            return
        if not self.status.alive:
            self.job(s, process.start(s, self.reporter(s)))
        elif not self.status.players or await self.push_screen_wait(
                Confirm(f"Stop {s.name}?", f"{', '.join(self.status.players)} will be disconnected. The world is saved first.", "Stop server")):
            self.job(s, process.stop(s))

    @on(Button.Pressed, "#restart")
    @work
    async def action_restart(self) -> None:
        if not (s := self.server) or self.status.state != "running":
            return
        if not self.status.players or await self.push_screen_wait(
                Confirm(f"Restart {s.name}?", f"{', '.join(self.status.players)} will be disconnected for a moment.", "Restart", danger=False)):
            self.job(s, process.restart(s, self.reporter(s)))

    @on(Button.Pressed, "#kill")
    @work
    async def kill_server(self) -> None:
        if not (s := self.server) or self.status.state not in ("stopping", "detached"):
            return
        if await self.push_screen_wait(
                Confirm(f"Force kill {s.name}?", "This stops the server immediately. Recent unsaved world changes may be lost.", "Kill server")):
            try:
                await process.kill(s)
                self.notify(f"Killed {s.name}.", markup=False)
            except CopperError as e:
                self.notify(str(e), severity="error", markup=False)
            self.poll()

    # --- Console ------------------------------------------------------------------

    def follow_log(self) -> None:
        if not self.tail:
            return
        try:
            log = self.query_one("#log", RichLog)
        except NoMatches:  # quitting: the widgets go before the timers do
            return
        fresh, lines = self.tail.read()
        if fresh:
            log.clear()
        for line in lines:
            if not self.console_filter or self.console_filter in line.lower():
                log.write(self.paint(line))

    def on_resize(self) -> None:
        if self.server:  # RichLog can't rewrap, so read the log again at the new width
            self.tail = LogTail(self.server.log_file)
            self.call_after_refresh(self.follow_log)

    def paint(self, line: str) -> Text:
        theme = self.current_theme
        text = Text(line)
        if line.startswith("[copper]"):
            text.stylize(theme.primary)
            return text
        head = re.match(r"(?:\[[^\]]*\] ?)+:", line)
        prefix = head.group() if head else ""
        if re.search(r"\b(ERROR|FATAL)\b", prefix) or re.match(r"(\s+at |Caused by|[\w.]+(Exception|Error)\b)", line):
            text.stylize(theme.error)
        elif re.search(r"\bWARN\b", prefix):
            text.stylize(theme.warning)
        elif re.search(r"(joined|left) the game$|: Done \(", line):
            text.stylize(theme.success, len(prefix))
        if prefix:
            text.stylize("dim", 0, len(prefix))
        return text

    @on(Input.Submitted, "#command")
    async def run_command(self, event: Input.Submitted) -> None:
        line = event.value.strip()
        if not line or not self.server:
            return
        event.input.remember(line)
        event.input.value = ""
        self.query_one("#log", RichLog).write(Text(f"> {line}", style=self.current_theme.primary))
        try:
            await process.command(self.server, line)
        except CopperError as e:
            self.notify(str(e), severity="error", markup=False)

    def action_command(self) -> None:
        self.action_tab("console")
        self.query_one("#command").focus()

    TAB_ORDER = ("console", "logs", "players-tab", "content", "files", "backups", "settings")

    def action_tab(self, name: str) -> None:
        self.query_one("#servers").focus()  # a focused widget would pull its own tab back
        self.query_one("#tabs", TabbedContent).active = name

    def _step_tab(self, delta: int) -> None:
        tabs = self.query_one("#tabs", TabbedContent)
        cur = tabs.active if tabs.active in self.TAB_ORDER else self.TAB_ORDER[0]
        idx = self.TAB_ORDER.index(cur)
        self.action_tab(self.TAB_ORDER[(idx + delta) % len(self.TAB_ORDER)])

    def action_prev_tab(self) -> None:
        self._step_tab(-1)

    def action_next_tab(self) -> None:
        self._step_tab(1)

    def action_kill_key(self) -> None:
        self.kill_server()

    def action_backup_key(self) -> None:
        self.make_backup()

    def action_update_key(self) -> None:
        self.update_items()

    def action_open_folder_key(self) -> None:
        self.open_folder()

    def action_save_settings_key(self) -> None:
        self.save_settings()

    @work
    async def action_choose_theme(self) -> None:
        if len(self.screen_stack) > 1:
            return
        if chosen := await self.push_screen_wait(ThemePicker(self.theme)):
            self.notify(f"Theme: {chosen}", timeout=2, markup=False)

    def action_find(self) -> None:
        if len(self.screen_stack) > 1 or not self.server:
            return
        active = self.query_one("#tabs", TabbedContent).active
        target = {"console": "#console-find", "logs": "#log-find", "files": "#file-find"}.get(active)
        if target:
            bar = self.query_one(target, Input)
            bar.add_class("-on")
            bar.focus()
            bar.select_all()
        elif active == "content":
            self.action_browse()
        else:
            self.notify("Press Ctrl+F on Console, Logs, Content, or Files to search.", timeout=2, markup=False)

    @on(Input.Changed, "#console-find")
    def console_find_changed(self, event: Input.Changed) -> None:
        self.console_filter = event.value.strip().lower()
        if self.server:
            self.tail = LogTail(self.server.log_file)
            self.follow_log()

    @on(Input.Changed, "#log-find")
    def log_find_changed(self, event: Input.Changed) -> None:
        self.log_filter = event.value.strip().lower()
        self._draw_active_log()

    @on(Input.Changed, "#file-find")
    def file_find_changed(self, event: Input.Changed) -> None:
        self.file_filter = event.value.strip().lower()
        self.show_files()

    @on(events.Key)
    def close_find_bar(self, event: events.Key) -> None:
        if event.key != "escape":
            return
        focused = self.focused
        if isinstance(focused, Input) and focused.id in ("console-find", "log-find", "file-find"):
            event.stop()
            focused.value = ""
            focused.remove_class("-on")
            self.query_one("#servers").focus()

    def action_dismiss_toasts(self) -> None:
        for toast in list(self.screen.query(Toast)):
            toast._expire()

    def action_shortcuts(self) -> None:
        if len(self.screen_stack) == 1:
            self.push_screen(ShortcutsModal())

    @on(TabbedContent.TabActivated, "#tabs")
    def tab_activated(self, event: TabbedContent.TabActivated) -> None:
        if not self.server:
            return
        if event.pane.id == "logs":
            self.show_logs()
        elif event.pane.id == "files":
            self.show_files(keep_cursor=True)
        elif event.pane.id == "players-tab":
            self.show_players()

    # --- Logs ---------------------------------------------------------------------

    def show_logs(self) -> None:
        if not self.server:
            return
        select = self.query_one("#log-select", Select)
        log_view = self.query_one("#log-view", RichLog)
        empty = self.query_one("#no-logs", Static)
        prev = select.value if isinstance(select.value, str) else None
        candidates: list[Path] = []
        logs_dir = self.server.dir / "logs"
        latest = logs_dir / "latest.log"
        if latest.is_file():
            candidates.append(latest)
        if logs_dir.is_dir():
            previous = [p for p in logs_dir.iterdir() if p.is_file() and p != latest and (p.suffix == ".log" or p.name.endswith(".log.gz"))]
            previous.sort(key=lambda p: p.stat().st_mtime if p.exists() else 0, reverse=True)
            candidates.extend(previous)
        if not candidates and self.server.log_file.is_file():
            candidates.append(self.server.log_file)
        self.log_paths = {str(i): p for i, p in enumerate(candidates)}
        options = []
        for key, p in self.log_paths.items():
            label = f"{p.name} (latest)" if p == latest else f"{p.name} (console)" if p == self.server.log_file else p.name
            options.append((label, key))
        select.set_options(options)
        has_logs = bool(options)
        log_view.display = has_logs
        empty.display = not has_logs
        if not has_logs:
            log_view.clear()
            return
        chosen = prev if prev in self.log_paths else next(iter(self.log_paths))
        select.value = chosen
        self.render_selected_log(chosen)

    def render_selected_log(self, key: str) -> None:
        path = self.log_paths.get(key)
        log_view = self.query_one("#log-view", RichLog)
        if not path or not path.is_file():
            self.active_log_lines = []
            log_view.clear()
            return
        try:
            opener = gzip.open if path.name.endswith(".gz") else open
            with opener(path, "rt", encoding="utf-8", errors="replace") as f:
                self.active_log_lines = f.read().splitlines()[-MAX_LOG_LINES:]
        except OSError as e:
            self.active_log_lines = []
            log_view.clear()
            log_view.write(Text(f"Couldn't read log: {e}", style=self.current_theme.error))
            return
        self._draw_active_log()

    def _draw_active_log(self) -> None:
        log_view = self.query_one("#log-view", RichLog)
        log_view.clear()
        needle = self.log_filter
        shown = [line for line in self.active_log_lines if not needle or needle in line.lower()]
        if needle and not shown:
            log_view.write(Text(f"No lines matching '{needle}'.", style=self.current_theme.muted if hasattr(self.current_theme, "muted") else "dim"))
            return
        for line in shown:
            log_view.write(self.paint(line))

    @on(Select.Changed, "#log-select")
    def log_selected(self, event: Select.Changed) -> None:
        if isinstance(event.value, str) and event.value in self.log_paths:
            self.render_selected_log(event.value)

    @on(Button.Pressed, "#logs-refresh")
    def logs_refresh(self) -> None:
        self.show_logs()

    @on(Button.Pressed, "#logs-open-dir")
    def logs_open_dir(self) -> None:
        if not self.server:
            return
        logs_dir = self.server.dir / "logs"
        target = logs_dir if logs_dir.is_dir() else self.server.dir
        open_path(target)
        self.notify(str(target), title="Opened logs folder", markup=False)

    def check_action(self, action: str, parameters: tuple) -> bool | None:
        if action in ("power", "restart", "browse", "command", "tab", "prev_tab", "next_tab", "backup_key", "update_key", "open_folder_key"):
            return self.server is not None
        if action == "kill_key":
            return self.server is not None and self.status.state in ("stopping", "detached")
        if action == "save_settings_key":
            return self.server is not None and self.query_one("#tabs", TabbedContent).active == "settings"
        return True

    def get_theme_variable_defaults(self) -> dict[str, str]:
        return {"muted": COPPER.variables["muted"]}  # for Textual's built-in themes

    def _refresh_notifications(self) -> None:
        try:
            screen = self.screen
        except ScreenStackError:
            return
        try:
            rack = screen.get_child_by_type(ToastRack)
        except NoMatches:
            return

        def show() -> None:
            rack.display = bool(self._notifications)
            for toast in rack.query(Toast):
                if toast._notification not in self._notifications:
                    toast.remove()
            new_toasts = []
            for n in self._notifications:
                try:
                    rack.get_child_by_id(rack._toast_id(n))
                except NoMatches:
                    if not n.has_expired:
                        new_toasts.append(n)
            if new_toasts:
                rack.mount_all(ToastHolder(ClosableToast(n), id=rack._toast_id(n)) for n in new_toasts)
                rack.call_later(rack.scroll_end, animate=False, force=True)

        self.call_later(show)

    # --- Content ------------------------------------------------------------------

    def show_items(self) -> None:
        table = self.query_one("#items", DataTable)
        row = table.cursor_row
        table.clear()
        try:
            self.items = content.scan(self.server)
        except (CopperError, OSError) as e:
            self.items = []
            self.notify(str(e), severity="error", markup=False)
        theme = self.current_theme
        for c in self.items:
            dim = "" if c.enabled else "dim"
            notes = []
            if c.dependency:
                notes.append("needed by another")
            elif not c.enabled:
                notes.append("off")
            if c.source == "curseforge":
                notes.append("CurseForge")
            table.add_row(
                Text("●" if c.enabled else "○", style=theme.success if c.enabled else "dim"), Text(c.title, style=dim),
                Text(KINDS[c.kind], style="dim"), Text(c.version or "local file", style=dim),
                Text(" · ".join(notes), style="dim"))
        table.display = bool(self.items)
        self.query_one("#no-items").display = not self.items
        for button in ("#remove", "#toggle", "#update"):
            self.query_one(button).disabled = not self.items
        if self.items:
            table.move_cursor(row=min(row, len(self.items) - 1))

    def picked_item(self) -> models.Content | None:
        row = self.query_one("#items", DataTable).cursor_row
        return self.items[row] if 0 <= row < len(self.items) else None

    def restart_hint(self) -> str:
        return " Restart the server to apply it." if self.status.alive else ""

    @on(Button.Pressed, "#add-content")
    @work
    async def action_browse(self) -> None:
        if not (s := self.server) or len(self.screen_stack) > 1:
            return
        self.action_tab("content")
        changed = await self.push_screen_wait(Browse(s))
        if self.server is s:
            self.show_items()
        if changed and self.status.alive:
            self.notify("Restart the server to load what you added.")

    @on(Button.Pressed, "#toggle")
    @on(DataTable.RowSelected, "#items")
    def toggle_item(self) -> None:
        if item := self.picked_item():
            try:
                content.set_enabled(self.server, item, not item.enabled)
                self.notify(f"{item.title} is {'on' if item.enabled else 'off'}.{self.restart_hint()}", markup=False)
            except CopperError as e:
                self.notify(str(e), severity="warning", markup=False)
            self.show_items()

    @on(Button.Pressed, "#remove")
    @work
    async def remove_item(self) -> None:
        s, item = self.server, self.picked_item()
        if item and await self.push_screen_wait(Confirm(f"Remove {item.title}?", "Its settings files stay in the server folder.", "Remove")):
            try:
                content.remove(s, item)
                self.notify(f"Removed {item.title}.{self.restart_hint()}", markup=False)
            except CopperError as e:
                self.notify(str(e), severity="error", markup=False)
            if self.server is s:
                self.show_items()

    @on(Button.Pressed, "#update")
    def update_items(self) -> None:
        s = self.server

        def after(result) -> None:
            if result is None:
                return
            updated, problems = result
            if updated:
                self.notify("\n".join(updated) + self.restart_hint(), title=f"Updated {len(updated)}", markup=False)
            if problems:
                self.notify("\n".join(problems), title="Not updated", severity="warning", markup=False, timeout=12)
            if not updated and not problems:
                self.notify("Everything is up to date.")
            if self.server is s:
                self.show_items()

        self.job(s, content.update_all(s, self.reporter(s)), after=after)

    # --- Settings -----------------------------------------------------------------

    async def build_form(self) -> None:
        s, props = self.server, self.server.properties
        values = props.items()
        memory = sorted({*setup.memory_choices(), s.memory_mb})
        self.fields = {
            "memory": Select([(f"{m / 1024:g} GB", m) for m in memory], value=s.memory_mb, allow_blank=False),
            "auto-restart": Switch(s.auto_restart),
        }
        rows = [Field("Memory", self.fields["memory"], "The most this server may use"),
                Field("Restart after a crash", self.fields["auto-restart"], "Gives up after three crashes in ten minutes")]
        for key, (label, hint, default, choices) in COMMON.items():
            value = values.get(key, default)
            if choices == "bool":
                on = value == "true"
                control = Switch(not on if key == "online-mode" else on)
            elif choices:
                options = choices if value in choices else (*choices, value)
                control = Select([(o.title(), o) for o in options], value=value, allow_blank=False)
            else:
                control = Input(value)
            self.fields[key] = control
            rows.append(Field(label, control, hint))
            if key == "white-list":
                wl_box = Vertical(
                    Horizontal(
                        Input(placeholder="Player name to whitelist, e.g. Steve", id="whitelist-name", max_length=16),
                        Button("Add player", id="whitelist-btn", variant="primary"),
                        id="whitelist-add",
                    ),
                    Static("", id="whitelist-names", markup=False),
                    id="whitelist-box",
                )
                wl_box.display = value == "true"
                rows.append(wl_box)
        self.fields["java-args"] = Input(s.jvm_args, placeholder="-XX:+UseZGC")
        advanced = [Field("Extra Java options", self.fields["java-args"])]
        for key in sorted(values.keys() - COMMON.keys()):
            value = values[key]
            self.fields[key] = Switch(value == "true") if value in ("true", "false") else Input(value, password=bool(SECRET.search(key)))
            advanced.append(Field(key, self.fields[key]))
        form = self.query_one("#form")
        await form.remove_children()
        await form.mount(*rows, Collapsible(*advanced, title="Everything else"))
        self.refresh_whitelist_display()

    def refresh_whitelist_display(self) -> None:
        if not self.server:
            return
        try:
            label = self.query_one("#whitelist-names", Static)
        except NoMatches:
            return
        names = _read_json_names(self.server.dir / "whitelist.json")
        label.update(f"Whitelisted: {', '.join(names)}" if names else "No players whitelisted yet.")

    @on(Switch.Changed)
    def whitelist_toggled(self, event: Switch.Changed) -> None:
        if event.switch is self.fields.get("white-list"):
            try:
                box = self.query_one("#whitelist-box")
                box.display = event.value
                if event.value:
                    self.refresh_whitelist_display()
                    box.scroll_visible(animate=False)
            except NoMatches:
                pass

    @on(Button.Pressed, "#whitelist-btn")
    @on(Input.Submitted, "#whitelist-name")
    @work
    async def add_whitelist_player(self) -> None:
        if not self.server:
            return
        inp = self.query_one("#whitelist-name", Input)
        name = inp.value.strip()
        if not PLAYER_NAME.fullmatch(name):
            self.notify("Use a valid Minecraft username (1–16 letters, numbers, or _).", severity="warning", markup=False)
            inp.focus()
            return
        inp.value = ""
        if self.status.alive:
            try:
                await process.command(self.server, f"whitelist add {name}")
                self.notify(f"Added {name} to the whitelist.", markup=False)
                await asyncio.sleep(0.4)
            except CopperError as e:
                self.notify(str(e), severity="error", markup=False)
        else:
            wl_path = self.server.dir / "whitelist.json"
            try:
                entries = json.loads(wl_path.read_text(encoding="utf-8"))
                if not isinstance(entries, list):
                    entries = []
            except (OSError, ValueError):
                entries = []
            if any(isinstance(e, dict) and str(e.get("name", "")).lower() == name.lower() for e in entries):
                self.notify(f"{name} is already on the whitelist.", markup=False)
            else:
                offline_uuid = str(uuid.uuid3(uuid.NAMESPACE_DNS, f"OfflinePlayer:{name}"))
                entries.append({"uuid": offline_uuid, "name": name})
                try:
                    wl_path.write_text(json.dumps(entries, indent=2) + "\n", encoding="utf-8")
                    note = "" if self.server.properties.get("online-mode") == "false" else " Start the server and run whitelist add if Mojang UUID lookup is needed."
                    self.notify(f"Added {name} to whitelist.json.{note}", markup=False)
                except OSError as e:
                    self.notify(str(e), severity="error", markup=False)
        self.refresh_whitelist_display()

    @on(Button.Pressed, "#save")
    def save_settings(self) -> None:
        s = self.server

        def text(key: str) -> str:
            value = self.fields[key].value
            if isinstance(value, bool):
                if key == "online-mode":
                    value = not value
                return str(value).lower()
            return str(value).strip()

        for key, low, high in (("server-port", 1024, 65535), ("max-players", 1, 2**31 - 1), ("view-distance", 2, 32), ("simulation-distance", 2, 32)):
            if not text(key).isdecimal() or not low <= int(text(key)) <= high:
                limit = f"a number from {low} to {high}" if high < 2**31 - 1 else "a number, 1 or more"
                self.notify(f"{COMMON[key][0]} must be {limit}.", severity="error")
                self.fields[key].focus()
                return
        s.memory_mb, s.auto_restart, s.jvm_args = self.fields["memory"].value, self.fields["auto-restart"].value, text("java-args")
        s.save()
        props = s.properties
        for key in self.fields.keys() - {"memory", "auto-restart", "java-args"}:
            now = text(key)
            before = props.get(key, COMMON[key][2] if key in COMMON else "")
            if now != before:
                props.set(key, now)
        props.save()
        self.show_status()
        self.notify("Settings saved." + self.restart_hint())

    @on(Button.Pressed, "#folder")
    def open_folder(self) -> None:
        folder = self.server.dir
        open_path(folder)
        self.notify(str(folder), title="Server folder", markup=False)

    # --- Players ------------------------------------------------------------------

    def current_players(self) -> list[str]:
        if not self.server or not self.status.alive:
            return []
        if self.status.players:
            return list(self.status.players)
        # Fallback for servers started under an older supervisor or custom join messages.
        for candidate in (self.server.log_file, self.server.dir / "logs" / "latest.log"):
            if candidate.is_file():
                return supervisor.players_from_log(candidate)
        return []

    def show_players(self, force: bool = False) -> None:
        if not self.server:
            return
        players = self.current_players()
        ops = {n.lower() for n in _read_json_names(self.server.dir / "ops.json")}
        snap = (tuple(players), tuple(sorted(ops)), self.status.state)
        if not force and snap == self.players_snapshot:
            return
        self.players_snapshot = snap
        table = self.query_one("#player-list", DataTable)
        row = table.cursor_row
        self.active_players = players
        table.clear()
        theme = self.current_theme
        for name in players:
            is_op = name.lower() in ops
            table.add_row(Text(name), Text("op" if is_op else "", style=theme.primary if is_op else "dim"))
        table.display = bool(players)
        empty = self.query_one("#no-players", Static)
        empty.update("No players online." if self.status.alive else "Start the server to see active players.")
        empty.display = not players
        can_act = bool(players) and self.status.state == "running"
        for bid in ("#player-op", "#player-deop", "#player-kick", "#player-ban"):
            self.query_one(bid).disabled = not can_act
        self.query_one("#player-refresh", Button).disabled = not self.status.alive
        if players:
            table.move_cursor(row=min(max(0, row), len(players) - 1))

    @on(Button.Pressed, "#player-refresh")
    @work
    async def refresh_players(self) -> None:
        if not self.server:
            return
        if self.status.alive:
            try:
                await process.command(self.server, "list")
                await asyncio.sleep(0.4)
            except CopperError as e:
                self.notify(str(e), severity="error", markup=False)
        self.status = await process.status(self.server)
        self.show_players(force=True)
        self.measure()
        count = len(self.active_players)
        self.notify(f"{count} player{'' if count == 1 else 's'} online.", timeout=2, markup=False)

    def picked_player(self) -> str | None:
        row = self.query_one("#player-list", DataTable).cursor_row
        return self.active_players[row] if 0 <= row < len(self.active_players) else None

    async def _player_cmd(self, cmd: str, notice: str) -> None:
        if not self.server:
            return
        try:
            await process.command(self.server, cmd)
            self.notify(notice, markup=False)
            await asyncio.sleep(0.3)
            self.show_players()
        except CopperError as e:
            self.notify(str(e), severity="error", markup=False)

    @on(Button.Pressed, "#player-op")
    @work
    async def op_player(self) -> None:
        if name := self.picked_player():
            await self._player_cmd(f"op {name}", f"Made {name} an operator.")

    @on(Button.Pressed, "#player-deop")
    @work
    async def deop_player(self) -> None:
        if name := self.picked_player():
            await self._player_cmd(f"deop {name}", f"Removed operator status from {name}.")

    @on(Button.Pressed, "#player-kick")
    @work
    async def kick_player(self) -> None:
        if (name := self.picked_player()) and await self.push_screen_wait(
                Confirm(f"Kick {name}?", "They'll be disconnected and can rejoin later.", "Kick")):
            await self._player_cmd(f"kick {name}", f"Kicked {name}.")

    @on(Button.Pressed, "#player-ban")
    @work
    async def ban_player(self) -> None:
        if (name := self.picked_player()) and await self.push_screen_wait(
                Confirm(f"Ban {name}?", "They'll be disconnected and blocked from rejoining.", "Ban")):
            await self._player_cmd(f"ban {name}", f"Banned {name}.")

    # --- Files --------------------------------------------------------------------

    def _dir_snapshot(self, directory: Path) -> tuple:
        try:
            items = []
            for p in directory.iterdir():
                try:
                    st = p.stat()
                    items.append((p.name, p.is_dir(), st.st_size, st.st_mtime_ns))
                except OSError:
                    items.append((p.name, p.is_dir(), 0, 0))
            return (str(directory), tuple(sorted(items)))
        except OSError:
            return (str(directory), ())

    def _auto_refresh_files(self) -> None:
        if not self.server or not self.files_dir:
            return
        try:
            if self.query_one("#tabs", TabbedContent).active != "files":
                return
        except NoMatches:
            return
        current = self.files_dir.resolve()
        if not current.is_dir():
            self.show_files(keep_cursor=False)
            return
        snap = self._dir_snapshot(current)
        if snap != self.files_snapshot:
            self.show_files(keep_cursor=True)

    def show_files(self, keep_cursor: bool = False) -> None:
        if not self.server:
            return
        root = self.server.dir.resolve()
        current = (self.files_dir or root).resolve()
        if not current.is_relative_to(root) or not current.is_dir():
            current = root
        self.files_dir = current
        rel = current.relative_to(root)
        self.query_one("#files-path", Static).update("/" if str(rel) == "." else f"/{rel.as_posix()}")
        self.query_one("#files-up", Button).disabled = current == root

        table = self.query_one("#file-list", DataTable)
        prev_row = table.cursor_row
        table.clear()
        entries: list[tuple[str, Path | None, bool]] = []
        if current != root:
            entries.append(("..", current.parent, True))
        try:
            children = sorted(current.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower()))
        except OSError as e:
            children = []
            self.notify(str(e), severity="error", markup=False)
        for p in children:
            if not self.file_filter or self.file_filter in p.name.lower():
                entries.append((p.name, p, p.is_dir()))
        self.file_entries = entries
        self.files_snapshot = self._dir_snapshot(current)
        theme = self.current_theme
        for label, path, is_dir in entries:
            if label == "..":
                table.add_row(Text("◂ ..", style="dim"), Text("parent", style="dim"), Text(""))
            elif is_dir:
                table.add_row(Text(f"▸ {label}/", style=theme.primary), Text("folder", style="dim"), Text(""))
            else:
                try:
                    raw_size = path.stat().st_size if path else 0
                    fsize = size(raw_size) if path else ""
                except OSError:
                    raw_size = 0
                    fsize = ""
                is_text = bool(path and path.suffix.lower() in TEXT_EXTS)
                if is_text and raw_size <= MAX_PREVIEW_BYTES:
                    table.add_row(Text(f"  {label}"), Text("text", style="dim"), Text(fsize, style="dim"))
                elif is_text:
                    table.add_row(Text(f"  {label}", style="dim"), Text("large text", style="dim"), Text(fsize, style="dim"))
                else:
                    table.add_row(Text(f"  {label}", style="dim"), Text("locked", style="dim"), Text(fsize, style="dim"))
        table.display = bool(entries)
        self.query_one("#no-files").display = not entries
        if keep_cursor and entries:
            table.move_cursor(row=min(max(0, prev_row), len(entries) - 1))

    @work
    async def open_file_entry(self, row: int) -> None:
        if not self.server or not (0 <= row < len(self.file_entries)):
            return
        label, path, is_dir = self.file_entries[row]
        if path is None:
            return
        root = self.server.dir.resolve()
        resolved = path.resolve()
        if not resolved.is_relative_to(root):
            return
        if is_dir:
            self.files_dir = resolved
            self.show_files()
            return
        try:
            stat = resolved.stat()
        except OSError as e:
            self.notify(str(e), severity="error", markup=False)
            return
        rel = resolved.relative_to(root).as_posix()
        if resolved.suffix.lower() in TEXT_EXTS:
            if stat.st_size <= MAX_PREVIEW_BYTES:
                changed = await self.push_screen_wait(FileViewer(resolved, rel))
                if changed:
                    self.show_files(keep_cursor=True)
            else:
                self.notify(f"{resolved.name} is too large to open in the built-in editor (limit: 512 KB).", severity="warning", markup=False)
        else:
            self.notify(
                f"{resolved.name} can't be opened here for safety. Only text/config files can be viewed or edited.",
                severity="warning", markup=False,
            )

    @on(FilesTable.Opened, "#file-list")
    def file_clicked(self, event: FilesTable.Opened) -> None:
        self.open_file_entry(event.row_index)

    @on(DataTable.RowSelected, "#file-list")
    def file_selected(self, event: DataTable.RowSelected) -> None:
        self.open_file_entry(event.cursor_row)

    @on(Button.Pressed, "#files-up")
    def files_up(self) -> None:
        if self.server and self.files_dir:
            root = self.server.dir.resolve()
            if self.files_dir != root:
                self.files_dir = self.files_dir.parent
                self.show_files()

    @on(Button.Pressed, "#files-refresh")
    def files_refresh(self) -> None:
        self.show_files()

    @on(Button.Pressed, "#files-open-dir")
    def files_open_dir(self) -> None:
        if self.server:
            target = self.files_dir or self.server.dir
            open_path(target)
            self.notify(str(target), title="Opened folder", markup=False)

    @on(Button.Pressed, "#delete")
    @work
    async def delete_server(self) -> None:
        s = self.server
        if self.status.alive or s.slug in self.busy:
            self.notify("Stop the server before deleting it.", severity="warning")
            return
        if await self.push_screen_wait(Confirm(f"Delete {s.name}?", "This removes the server and its world for good. Backups are kept.", "Delete server")):
            if (await process.status(s)).alive:
                self.notify("Stop the server before deleting it.", severity="warning")
                return
            try:
                models.delete(s)
                self.notify(f"Deleted {s.name}", markup=False)
            except OSError as e:
                self.notify(str(e), severity="error", markup=False)
            await self.reload_servers()

    # --- Backups --------------------------------------------------------------------

    def show_backups(self) -> None:
        table = self.query_one("#saved", DataTable)
        table.clear()
        self.saved = backup.list_backups(self.server)
        for b in self.saved:
            table.add_row(when(b.created), size(b.size), Text(b.name, style="dim"))
        table.display = bool(self.saved)
        self.query_one("#no-saved").display = not self.saved
        self.query_one("#restore").disabled = self.query_one("#drop-backup").disabled = not self.saved

    def picked_backup(self) -> backup.Backup | None:
        row = self.query_one("#saved", DataTable).cursor_row
        return self.saved[row] if 0 <= row < len(self.saved) else None

    def _refresh_backups(self, server: Server):
        return lambda _: self.show_backups() if self.server is server else None

    @on(Button.Pressed, "#backup")
    def make_backup(self) -> None:
        s = self.server
        self.job(s, backup.create(s, self.reporter(s)), "World backed up.", self._refresh_backups(s))

    @on(Button.Pressed, "#restore")
    @work
    async def restore_backup(self) -> None:
        s, b = self.server, self.picked_backup()
        if not b:
            return
        if self.status.alive:
            self.notify("Stop the server before restoring a backup.", severity="warning")
            return
        if await self.push_screen_wait(Confirm(
                "Restore this backup?", f"The world goes back to how it was {when(b.created) if when(b.created) != 'just now' else 'a moment ago'}. The current world is backed up first.", "Restore", danger=False)):
            self.job(s, backup.restore(s, b, self.reporter(s)), "World restored.", self._refresh_backups(s))

    @on(Button.Pressed, "#drop-backup")
    @work
    async def drop_backup(self) -> None:
        s, b = self.server, self.picked_backup()
        if b and await self.push_screen_wait(Confirm("Delete this backup?", f"{b.name} will be gone for good.", "Delete backup")):
            b.path.unlink(missing_ok=True)
            if self.server is s:
                self.show_backups()

    # --- New server -------------------------------------------------------------------

    @on(Button.Pressed, "#new")
    @on(Button.Pressed, "#new-first")
    @work
    async def action_new(self) -> None:
        if len(self.screen_stack) > 1:
            return
        if server := await self.push_screen_wait(Wizard()):
            await self.reload_servers(server.slug)
            takes = loaders.get(server.loader).content
            self.notify(f"Press s to start it{f', or a to add {takes}s' if takes else ''}.", title=f"{server.name} is ready", markup=False)
