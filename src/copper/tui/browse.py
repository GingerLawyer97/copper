"""Find and install content from Modrinth."""

from __future__ import annotations

import asyncio

from textual import on, work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.content import Content
from textual.screen import ModalScreen
from textual.widgets import Button, Footer, Input, Label, OptionList, Select
from textual.widgets.option_list import Option

from .. import CopperError, content, curseforge, loaders, modrinth
from ..models import KINDS, Server
from .modals import Confirm, CurseForgeKeyModal, VersionPicker
from .widgets import Activity, PreviewOptionList, count, explain

SOURCES = [("Modrinth", "modrinth"), ("CurseForge", "curseforge")]


class Browse(ModalScreen[bool]):
    BINDINGS = [
        Binding("escape", "close", "Done"),
        Binding("ctrl+f", "search", "Search", priority=True),
        Binding("space", "toggle_select", "Select"),
        Binding("i", "install_now", "Install"),
        Binding("c", "clear_select", "Clear"),
        Binding("k", "cycle_kind", "Type"),
        Binding("v", "version", "Choose version"),
    ]

    def __init__(self, server: Server) -> None:
        super().__init__()
        self.server = server
        self.changed = False
        self.hits: list[modrinth.Hit] = []
        self.selected: dict[str, modrinth.Hit] = {}
        self.queue = asyncio.Lock()  # one install at a time
        self.installing: set[str] = set()

    def compose(self) -> ComposeResult:
        kinds = modrinth.kinds_for(self.server)
        with Vertical(id="browse"):
            yield Label(Content.from_markup(
                "Add to [b]$name[/b]  [$muted]showing what works with $software[/]",
                name=self.server.name, software=f"{loaders.get(self.server.loader).name} {self.server.mc_version}"))
            with Horizontal(classes="toolbar"):
                yield Input(placeholder="Search mods, plugins, packs", id="query")
                yield Select(SOURCES, value="modrinth", allow_blank=False, id="source")
                yield Select([(KINDS[k] + "s", k) for k in kinds], value=kinds[0], allow_blank=False, id="kind")
                yield Select([(v, k) for k, v in modrinth.SORTS.items()], value="relevance", allow_blank=False, id="sort")
            yield PreviewOptionList(id="results")
            yield Activity()
            with Horizontal(classes="buttons"):
                yield Button("API key", id="cf-key-btn")
                yield Button("Done", id="done")
                yield Button("Versions", id="versions-hit")
                yield Button("Select", id="select-hit")
                yield Button("Install", id="install-hit", variant="primary")
        yield Footer()

    def on_mount(self) -> None:
        self.query_one("#cf-key-btn", Button).display = False
        self.query_one("#query").focus()

    @property
    def source(self) -> str:
        return self.query_one("#source", Select).value

    @property
    def kind(self) -> str:
        return self.query_one("#kind", Select).value

    @on(Input.Changed, "#query")
    def changed_query(self) -> None:
        self.search()

    @on(Select.Changed)
    def changed_filter(self, event: Select.Changed) -> None:
        if event.select.id in ("kind", "source"):
            self.selected.clear()
            self.update_install_label()
        if event.select.id == "source":
            self.query_one("#cf-key-btn", Button).display = event.value == "curseforge"
        self.search()

    def update_install_label(self) -> None:
        btn = self.query_one("#install-hit", Button)
        n = len(self.selected)
        btn.label = f"Install ({n})" if n else "Install"
        btn.refresh(layout=True)

    @work(exclusive=True, group="search")
    async def search(self) -> None:
        await asyncio.sleep(0.3)  # let typing settle
        results = self.query_one("#results", OptionList)
        results.loading = True
        provider = curseforge if self.source == "curseforge" else modrinth
        try:
            self.hits = await provider.search(self.server, self.kind, self.query_one("#query", Input).value.strip(), self.query_one("#sort", Select).value)
        except CopperError as e:
            self.hits = []
            self.show(str(e))
            return
        finally:
            results.loading = False
        self.show("Nothing matches. Try fewer or different words.")

    def show(self, empty: str = "") -> None:
        results = self.query_one("#results", OptionList)
        keep = results.highlighted
        have = {c.project_id: c for c in self.server.content if c.kind == self.kind and c.source == self.source}
        results.clear_options()
        for h in self.hits:
            installed = have.get(h.id)
            if installed:
                ver = f" {installed.version}" if installed.version else ""
                mark = f"[$success]installed{ver}[/]"
            elif h.id in self.installing:
                mark = "[$warning]installing[/]"
            else:
                mark = ""
            check = "[$primary]✓[/] " if h.id in self.selected else "  "
            results.add_option(Option(Content.from_markup(
                f"{check}[b]$title[/b]  [$muted]$meta[/]  {mark}\n  [$muted]$about[/]",
                title=h.title, meta=f"{h.author}, {count(h.downloads)} downloads", about=" ".join(h.description.split())), id=h.id))
        if not self.hits:
            results.add_option(Option(Content(empty), disabled=True))
        else:
            results.highlighted = min(keep or 0, len(self.hits) - 1)
        self.update_install_label()

    def current(self) -> modrinth.Hit | None:
        i = self.query_one("#results", OptionList).highlighted
        return self.hits[i] if i is not None and i < len(self.hits) else None

    @on(Input.Submitted, "#query")
    def to_results(self) -> None:
        self.query_one("#results").focus()

    @on(Button.Pressed, "#select-hit")
    def action_toggle_select(self) -> None:
        if not (hit := self.current()):
            return
        if self.kind == "resourcepack":
            if hit.id in self.selected:
                self.selected.pop(hit.id)
            else:
                self.selected = {hit.id: hit}
        elif hit.id in self.selected:
            self.selected.pop(hit.id)
        else:
            self.selected[hit.id] = hit
        self.show()

    @on(OptionList.OptionSelected, "#results")
    @on(Button.Pressed, "#install-hit")
    def choose(self) -> None:
        if self.selected:
            batch = list(self.selected.values())
            self.selected.clear()
            self.show()
            for hit in batch:
                self.begin(hit, None)
        elif hit := self.current():
            self.begin(hit, None)

    def action_install_now(self) -> None:
        self.choose()

    def action_clear_select(self) -> None:
        if self.selected:
            self.selected.clear()
            self.show()

    def action_cycle_kind(self) -> None:
        select = self.query_one("#kind", Select)
        kinds = modrinth.kinds_for(self.server)
        if len(kinds) > 1:
            idx = kinds.index(select.value) if select.value in kinds else 0
            select.value = kinds[(idx + 1) % len(kinds)]

    @on(Button.Pressed, "#cf-key-btn")
    @work
    async def edit_cf_key(self) -> None:
        result = await self.app.push_screen_wait(CurseForgeKeyModal())
        if result is not None:
            self.notify("CurseForge API key saved." if result else "CurseForge API key cleared.", timeout=2, markup=False)
            self.search()

    @on(Button.Pressed, "#versions-hit")
    @work
    async def action_version(self) -> None:
        if hit := self.current():
            kind, source = self.kind, self.source
            chosen = await self.app.push_screen_wait(VersionPicker(self.server, kind, hit.id, hit.title, source=source))
            if chosen:
                self.begin(hit, chosen, source=source)

    @work
    async def begin(self, hit: modrinth.Hit, version_id: str | None, source: str | None = None) -> None:
        if hit.id in self.installing:
            return
        kind = self.kind
        source = source or self.source
        have = next((c for c in self.server.content if c.project_id == hit.id and c.kind == kind and c.source == source), None)
        if have and not version_id:
            self.notify(f"{hit.title} is already installed. Press v to pick another version.", markup=False)
            return
        if kind == "resourcepack":
            other = next((c for c in self.server.content if c.kind == kind and not (c.project_id == hit.id and c.source == source)), None)
            if other and not await self.app.push_screen_wait(Confirm(
                    f"Replace {other.title}?", "A server can offer players one resource pack at a time.", "Replace", danger=False)):
                return
        # Runs on the app so closing this screen doesn't abandon a download halfway.
        self.app.run_worker(self.install(kind, hit, version_id, source), exit_on_error=False)

    async def install(self, kind: str, hit: modrinth.Hit, version_id: str | None, source: str = "modrinth") -> None:
        self.installing.add(hit.id)
        activity = self.query_one(Activity)
        self.show()
        try:
            async with self.queue:
                done = await content.install(self.server, kind, hit.id, version_id=version_id, report=activity.report, source=source)
            self.changed = True
            extra = f" with {', '.join(c.title for c in done[1:])}" if done[1:] else ""
            self.app.notify(f"Installed {done[0].title} {done[0].version}{extra}", markup=False)
        except Exception as e:  # nothing above this would report it
            self.app.notify(explain(e), severity="error", title=f"Couldn't install {hit.title}", markup=False)
        finally:
            self.installing.discard(hit.id)
            if self.is_attached:
                activity.clear_report()
                self.show()

    def action_search(self) -> None:
        q = self.query_one("#query", Input)
        q.focus()
        q.select_all()

    @on(Button.Pressed, "#done")
    def action_close(self) -> None:
        self.dismiss(self.changed)
