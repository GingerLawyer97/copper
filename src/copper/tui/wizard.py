"""The new-server wizard."""

from __future__ import annotations

from textual import on, work
from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.content import Content
from textual.screen import ModalScreen
from textual.widgets import Button, Checkbox, ContentSwitcher, Footer, Input, Label, OptionList, RichLog, Select, Static, Switch
from textual.widgets.option_list import Option

from .. import CopperError, loaders, models, setup
from ..models import Server
from .widgets import Activity, Field, PreviewOptionList, Steps, explain

PAGES = ["software", "version", "details", "install"]
WORLD_TYPES = [("Normal", "minecraft:normal"), ("Superflat", "minecraft:flat"), ("Large biomes", "minecraft:large_biomes"), ("Amplified", "minecraft:amplified")]


class CleanCheckbox(Checkbox):
    """Checkbox without half-block glyphs that leave gaps in some terminals."""

    @property
    def _button(self) -> Content:
        style = self.get_visual_style("toggle--button")
        return Content.assemble(("[✓]" if self.value else "[ ]", style))


class Wizard(ModalScreen[Server | None]):
    BINDINGS = [("escape", "back", "Back")]

    def __init__(self) -> None:
        super().__init__()
        self.page = 0
        self.loader = loaders.get("paper")
        self.version = ""
        self.available: list[loaders.GameVersion] = []
        self.busy = False

    def compose(self) -> ComposeResult:
        with Vertical(id="wizard"):
            yield Steps(["Software", "Version", "Details", "Install"])
            with ContentSwitcher(initial="software"):
                with Horizontal(id="software"):
                    yield PreviewOptionList(
                        *(Option(Content.from_markup("[b]$name[/b]\n[$muted]$tag[/]", name=x.name, tag=x.tagline), id=x.id)
                          for x in loaders.LOADERS.values()), id="loaders")
                    yield Static(id="about")
                with Vertical(id="version"):
                    with Horizontal(classes="toolbar"):
                        yield Input(placeholder="Type to filter, e.g. 1.21", id="filter")
                        yield Label("Snapshots")
                        yield Switch(id="snapshots")
                    yield OptionList(id="versions")
                with Vertical(id="details"), VerticalScroll(id="fields"):
                    yield Field("Name", Input(value=self.suggest_name(), id="name", max_length=40))
                    yield Field("Memory", Select(
                        [(f"{m / 1024:g} GB", m) for m in setup.memory_choices()], value=setup.default_memory(),
                        allow_blank=False, id="memory"), "4 GB suits a few friends; big mod sets want 8 GB")
                    yield Field("Game mode", Select([(m.title(), m) for m in ("survival", "creative", "adventure")], value="survival", allow_blank=False, id="gamemode"))
                    yield Field("Difficulty", Select([(d.title(), d) for d in ("peaceful", "easy", "normal", "hard")], value="normal", allow_blank=False, id="difficulty"))
                    yield Field("World type", Select(WORLD_TYPES, value="minecraft:normal", allow_blank=False, id="level-type"))
                    yield Field("World seed", Input(placeholder="Random", id="level-seed"))
                    yield Field("Port", Input(str(models.free_port()), type="integer", id="port"), "25565 is Minecraft's default")
                with Vertical(id="install"):
                    yield Static(id="install-title")
                    yield Activity()
                    yield RichLog(id="install-log", wrap=True, min_width=20)
            yield CleanCheckbox(f"I accept the Minecraft EULA ({setup.EULA_URL.removeprefix('https://')})", id="eula")
            yield Label("", id="problem", markup=False)
            with Horizontal(classes="buttons"):
                yield Button("Cancel", id="back")
                yield Button("Next", id="next", variant="primary")
        yield Footer()

    @staticmethod
    def suggest_name() -> str:
        taken = {s.name for s in models.all_servers()}
        return next(n for n in ("My server", *(f"My server {i}" for i in range(2, 999))) if n not in taken)

    def on_mount(self) -> None:
        self.go(0)
        self.query_one("#loaders", OptionList).highlighted = 0

    def go(self, page: int) -> None:
        self.page = page
        self.problem("")
        self.query_one(ContentSwitcher).current = PAGES[page]
        self.query_one(Steps).show(page)
        back = self.query_one("#back", Button)
        back.label = "Cancel" if page == 0 else "Back"
        back.refresh(layout=True)
        nxt = self.query_one("#next", Button)
        nxt.label = "Create" if page == 2 else "Next"
        nxt.refresh(layout=True)
        self.query_one(".buttons").display = page < 3
        self.query_one("#eula").display = page == 2
        self.query_one({0: "#loaders", 1: "#versions", 2: "#name", 3: "#install-log"}[page]).focus()

    def problem(self, text: str) -> None:
        label = self.query_one("#problem", Label)
        label.update(text)
        label.display = bool(text)

    # Software
    @on(OptionList.OptionHighlighted, "#loaders")
    def describe(self, event: OptionList.OptionHighlighted) -> None:
        self.loader = x = loaders.get(event.option_id)
        takes = {"plugin": "Plugins, data packs, resource pack", "mod": "Mods, data packs, resource pack", None: "Data packs, resource pack"}[x.content]
        needs = {"plugin": "Nothing extra", "mod": f"{x.name}, plus any content mods you add", None: "Nothing extra"}[x.content]
        self.query_one("#about", Static).update(Content.from_markup(
            "[b $primary]$name[/]\n\n$about\n\n[$muted]You can add[/]\n$takes\n\n[$muted]Players need[/]\n$needs",
            name=x.name, about=x.about, takes=takes, needs=needs))

    @on(OptionList.OptionSelected, "#loaders")
    def pick_loader(self) -> None:
        self.go(1)
        self.load_versions()

    # Version
    @work(exclusive=True, group="versions")
    async def load_versions(self) -> None:
        options = self.query_one("#versions", OptionList)
        options.loading = True
        self.available, self.version = [], ""
        try:
            self.available = await self.loader.versions()
        except CopperError as e:
            self.problem(f"{e} Go back and choose {self.loader.name} again to retry.")
        finally:
            options.loading = False
        self.fill_versions()
        if self.page == 1:
            options.focus()

    @on(Input.Changed, "#filter")
    @on(Switch.Changed, "#snapshots")
    def fill_versions(self) -> None:
        options = self.query_one("#versions", OptionList)
        needle = self.query_one("#filter", Input).value.strip().lower()
        snapshots = self.query_one("#snapshots", Switch).value
        newest = next((v.id for v in self.available if v.stable), None)
        shown = [v for v in self.available if (v.stable or snapshots) and needle in v.id.lower()]
        options.clear_options()
        options.add_options(
            Option(Content.from_markup("$id  [$muted]$note[/]", id=v.id, note="newest release" if v.id == newest else "" if v.stable else "snapshot"), id=v.id)
            for v in shown)
        self.version = ""
        if shown:
            options.highlighted = 0
        elif self.available:
            options.add_option(Option("No version matches", disabled=True))

    @on(OptionList.OptionHighlighted, "#versions")
    def mark_version(self, event: OptionList.OptionHighlighted) -> None:
        self.version = event.option_id or ""

    @on(OptionList.OptionSelected, "#versions")
    @on(Input.Submitted, "#filter")
    def pick_version(self) -> None:
        if self.version:
            self.go(2)
        else:
            self.problem("Pick a version first.")

    # Details
    @on(Input.Submitted, "#details Input")
    def submit(self) -> None:
        self.create()

    def create(self) -> None:
        name = self.query_one("#name", Input).value.strip()
        port = self.query_one("#port", Input).value
        try:
            models.check_new_name(name)
        except CopperError as e:
            self.problem(str(e))
            self.query_one("#name").focus()
            return
        if not port.isdigit() or not 1024 <= int(port) <= 65535:
            self.problem("The port must be a number from 1024 to 65535.")
            self.query_one("#port").focus()
            return
        if not self.query_one("#eula", Checkbox).value:
            self.problem("Accept the Minecraft EULA to continue. Mojang requires it for every server.")
            self.query_one("#eula").focus()
            return
        props = {k: self.query_one(f"#{k}", Select).value for k in ("gamemode", "difficulty", "level-type")}
        props |= {"server-port": str(int(port)), "level-seed": self.query_one("#level-seed", Input).value.strip()}
        self.go(3)
        self.install(name, self.query_one("#memory", Select).value, props)

    @work(exclusive=True, group="install")
    async def install(self, name: str, memory: int, props: dict[str, str]) -> None:
        self.busy = True
        log = self.query_one("#install-log", RichLog)
        activity = self.query_one(Activity)
        log.clear()
        self.query_one("#install-title", Static).update(Content.from_markup(
            "Setting up [b]$name[/b] with $software", name=name, software=f"{self.loader.name} {self.version}"))
        last = ""

        def report(message: str, done: int = 0, total: int = 0) -> None:
            nonlocal last
            activity.report(message, done, total)
            if message != last:
                log.write(message)
                last = message

        try:
            server = await setup.create(name, self.loader.id, self.version, accept_eula=True, memory_mb=memory, properties=props, report=report)
        except Exception as e:
            self.busy = False
            activity.clear_report()
            self.go(2)
            self.problem(explain(e))
            return
        self.busy = False
        self.dismiss(server)

    # Navigation
    @on(Button.Pressed, "#next")
    def next(self) -> None:
        [self.pick_loader, self.pick_version, self.create][self.page]()

    @on(Button.Pressed, "#back")
    def action_back(self) -> None:
        if self.busy:
            self.workers.cancel_group(self, "install")
            self.busy = False
            self.query_one(Activity).clear_report()
            self.go(2)
            self.problem("Setup cancelled. Nothing was kept.")
        elif self.page == 0:
            self.dismiss(None)
        else:
            self.go(self.page - 1)
