from __future__ import annotations

import os
import subprocess
import sys
import webbrowser
from pathlib import Path

from textual import on, work
from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.content import Content
from textual.screen import ModalScreen
from textual.widgets import Button, Input, Label, OptionList, Select, Static, TextArea
from textual.widgets.option_list import Option

from .. import CopperError, curseforge, modrinth
from ..models import Server
from .theme import THEMES
from .widgets import PreviewOptionList

SAFE_OPEN_EXTS = {
    ".properties", ".yml", ".yaml", ".json", ".toml", ".txt", ".log",
    ".cfg", ".conf", ".ini", ".mcmeta", ".md", ".xml", ".csv",
}


def open_path(path: Path) -> None:
    """Open a file or folder with the operating system's default application."""
    target = str(path)
    try:
        if os.name == "nt":
            os.startfile(target)
        else:
            subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", target], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        pass


class Confirm(ModalScreen[bool]):
    BINDINGS = [("escape", "dismiss(False)", "Cancel")]

    def __init__(self, title: str, body: str, action: str, danger: bool = True) -> None:
        super().__init__()
        self.title_text, self.body, self.action_text, self.danger = title, body, action, danger

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog"):
            yield Label(self.title_text, classes="dialog-title", markup=False)
            yield Label(self.body, classes="dialog-body", markup=False)
            with Horizontal(classes="buttons"):
                yield Button("Cancel", id="cancel")
                yield Button(self.action_text, id="go", variant="error" if self.danger else "primary")

    @on(Button.Pressed)
    def pressed(self, event: Button.Pressed) -> None:
        self.dismiss(event.button.id == "go")


class VersionPicker(ModalScreen[str | None]):
    """Choose a particular release, beta, or alpha version of a mod, plugin or pack."""

    BINDINGS = [("escape", "dismiss(None)", "Cancel")]
    CHANNELS = [("All versions", "all"), ("Release", "release"), ("Beta", "beta"), ("Alpha", "alpha")]
    BADGES = {"release": "$success", "beta": "$warning", "alpha": "$error"}

    def __init__(self, server: Server, kind: str, project_id: str, title: str, source: str = "modrinth") -> None:
        super().__init__()
        self.server, self.kind, self.project_id, self.title_text = server, kind, project_id, title
        self.source = source
        self.found: list[dict] = []
        self.shown: list[dict] = []

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog"):
            yield Label(f"Versions of {self.title_text}", classes="dialog-title", markup=False)
            yield Select(self.CHANNELS, value="all", allow_blank=False, id="version-channel")
            yield PreviewOptionList(id="version-list")
            with Horizontal(classes="buttons"):
                yield Button("Cancel", id="cancel-version")
                yield Button("Install", id="install-version", variant="primary")

    def on_mount(self) -> None:
        self.query_one("#version-list", OptionList).loading = True
        self.fetch()

    @work
    async def fetch(self) -> None:
        options = self.query_one("#version-list", OptionList)
        provider = curseforge if self.source == "curseforge" else modrinth
        try:
            self.found = await provider.versions(self.server, self.kind, self.project_id)
        except CopperError as e:
            self.notify(str(e), severity="error", markup=False)
            self.dismiss(None)
            return
        options.loading = False
        self.render_versions()
        options.focus()

    def render_versions(self) -> None:
        options = self.query_one("#version-list", OptionList)
        channel = self.query_one("#version-channel", Select).value
        options.clear_options()
        self.shown = [v for v in self.found if channel == "all" or v.get("version_type") == channel]
        for v in self.shown:
            kind = v.get("version_type", "release")
            color = self.BADGES.get(kind, "$muted")
            options.add_option(Option(Content.from_markup(
                f"[b]$number[/b]  [{color}]$kind[/]  [$muted]$date[/]",
                number=v["version_number"], kind=kind, date=v["date_published"][:10]), id=v["id"]))
        if not self.shown:
            if self.found:
                msg = f"No {channel} versions for {self.server.loader} {self.server.mc_version}."
            else:
                msg = f"Nothing for {self.server.loader} {self.server.mc_version}."
            options.add_option(Option(msg, disabled=True))
        else:
            options.highlighted = 0
        self.query_one("#install-version", Button).disabled = not self.shown

    @on(Select.Changed, "#version-channel")
    def filter_changed(self) -> None:
        if self.found:
            self.render_versions()

    @on(OptionList.OptionSelected, "#version-list")
    def chosen(self, event: OptionList.OptionSelected) -> None:
        self.dismiss(event.option_id)

    @on(Button.Pressed, "#install-version")
    def install_pressed(self) -> None:
        i = self.query_one("#version-list", OptionList).highlighted
        if i is not None and i < len(self.shown):
            self.dismiss(self.shown[i]["id"])

    @on(Button.Pressed, "#cancel-version")
    def cancel_pressed(self) -> None:
        self.dismiss(None)


class FileViewer(ModalScreen[bool]):
    """View and edit server text and config files."""

    BINDINGS = [
        ("escape", "close", "Close"),
        ("ctrl+s", "save", "Save"),
    ]

    def __init__(self, path: Path, display_path: str) -> None:
        super().__init__()
        self.path = path
        self.display_path = display_path
        self.original = ""
        self.editing = False
        self.changed = False

    def compose(self) -> ComposeResult:
        try:
            self.original = self.path.read_text(encoding="utf-8", errors="replace")
            load_error = ""
        except OSError as e:
            self.original = ""
            load_error = f"Couldn't read file: {e}"
        with Vertical(id="file-viewer"):
            yield Label(self.display_path, classes="dialog-title", markup=False)
            yield Static(load_error or "Read-only — click Edit to make changes.", id="file-status", markup=False)
            yield TextArea(self.original, read_only=True, show_line_numbers=True, id="file-editor")
            with Horizontal(classes="buttons"):
                yield Button("Open externally", id="open-ext")
                yield Button("Edit", id="edit")
                yield Button("Save", id="save", variant="primary")
                yield Button("Close", id="close")

    def on_mount(self) -> None:
        if self.path.suffix.lower() not in SAFE_OPEN_EXTS:
            self.query_one("#open-ext", Button).display = False
        self._sync_mode()

    def _sync_mode(self) -> None:
        editor = self.query_one("#file-editor", TextArea)
        editor.read_only = not self.editing
        edit_btn = self.query_one("#edit", Button)
        edit_btn.label = "Cancel edit" if self.editing else "Edit"
        edit_btn.refresh(layout=True)
        save_btn = self.query_one("#save", Button)
        save_btn.display = self.editing
        status = self.query_one("#file-status", Static)
        status.update("Editing — Ctrl+S or Save writes changes to disk." if self.editing else "Read-only — click Edit to make changes.")
        editor.focus()

    @property
    def dirty(self) -> bool:
        return self.editing and self.query_one("#file-editor", TextArea).text != self.original

    @on(Button.Pressed, "#edit")
    @work
    async def toggle_edit(self) -> None:
        if not self.editing:
            self.editing = True
            self._sync_mode()
            return
        if self.dirty and not await self.app.push_screen_wait(
                Confirm("Discard changes?", "Unsaved edits to this file will be lost.", "Discard")):
            return
        self.query_one("#file-editor", TextArea).load_text(self.original)
        self.editing = False
        self._sync_mode()

    @on(Button.Pressed, "#save")
    def action_save(self) -> None:
        if not self.editing:
            return
        content = self.query_one("#file-editor", TextArea).text
        tmp = self.path.with_suffix(self.path.suffix + ".tmp")
        try:
            tmp.write_text(content, encoding="utf-8")
            os.replace(tmp, self.path)
        except OSError as e:
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass
            self.notify(f"Couldn't save file: {e}", severity="error", markup=False)
            return
        self.original = content
        self.changed = True
        self.editing = False
        self._sync_mode()
        self.notify(f"Saved {self.display_path}.", markup=False)

    @on(Button.Pressed, "#open-ext")
    def open_ext(self) -> None:
        open_path(self.path)
        self.notify(str(self.path), title="Opened externally", markup=False)

    @on(Button.Pressed, "#close")
    @work
    async def action_close(self) -> None:
        if self.dirty and not await self.app.push_screen_wait(
                Confirm("Discard changes?", "Unsaved edits to this file will be lost.", "Discard")):
            return
        self.dismiss(self.changed)


SHORTCUT_GROUPS = [
    ("Servers", [
        ("n", "New server"),
        ("s", "Start or stop server"),
        ("r", "Restart server"),
        ("k", "Force kill (while stopping)"),
        ("b", "Back up world"),
        ("o", "Open server folder"),
    ]),
    ("Navigation", [
        ("1 – 7", "Jump to Console / Logs / Players / Content / Files / Backups / Settings"),
        ("[ / ]", "Previous / next tab"),
        ("/", "Focus console command input"),
        ("l / p / f", "Open Logs / Players / Files tab"),
    ]),
    ("Content & Settings", [
        ("a", "Add mods, plugins, or packs"),
        ("u", "Update all installed content"),
        ("Ctrl+S", "Save settings (or save file in editor)"),
    ]),
    ("Browse & Versions", [
        ("Ctrl+F", "Focus search bar"),
        ("Space", "Toggle item for batch install"),
        ("i", "Install selected or highlighted"),
        ("v", "Pick version (release / beta / alpha)"),
        ("c", "Clear selection"),
        ("k", "Switch content type"),
    ]),
    ("Appearance & General", [
        ("t", "Choose theme"),
        ("Ctrl+F", "Search current tab (Console, Logs, Content, Files)"),
        ("Ctrl+P", "Command palette (all themes & commands)"),
        ("x", "Dismiss all notifications"),
        ("?", "Show this shortcuts guide"),
        ("Ctrl+Q", "Quit (servers keep running)"),
    ]),
]


class ShortcutsModal(ModalScreen[None]):
    """Reference guide for all keyboard shortcuts."""

    BINDINGS = [
        ("escape", "dismiss(None)", "Close"),
        ("question_mark", "dismiss(None)", "Close"),
    ]

    def compose(self) -> ComposeResult:
        with Vertical(id="shortcuts-dialog"):
            yield Label("Keyboard shortcuts", classes="dialog-title")
            with VerticalScroll(id="shortcuts-body"):
                for group, items in SHORTCUT_GROUPS:
                    yield Static(f"[b $primary]{group}[/]", classes="shortcut-group")
                    for key, desc in items:
                        yield Static(Content.from_markup(
                            "  [b]$key[/b]  [$muted]$desc[/]",
                            key=f"{key:<12}", desc=desc), classes="shortcut-row")
            with Horizontal(classes="buttons"):
                yield Button("Close", id="close-shortcuts", variant="primary")

    @on(Button.Pressed, "#close-shortcuts")
    def close_pressed(self) -> None:
        self.dismiss(None)


class ThemePicker(ModalScreen[str | None]):
    """Menu to preview and choose an app theme."""

    BINDINGS = [("escape", "cancel", "Cancel")]

    def __init__(self, current_theme: str) -> None:
        super().__init__()
        self.original = current_theme
        self.theme_names = [t.name for t in THEMES]

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog"):
            yield Label("Choose a theme", classes="dialog-title")
            options = []
            for t in THEMES:
                mode = "dark" if t.dark else "light"
                badge = "  [$success]current[/]" if t.name == self.original else ""
                swatch = f"[{t.primary}]●[/]"
                options.append(Option(Content.from_markup(
                    f"{swatch}  [b]$name[/b]  [$muted]{mode}[/]{badge}",
                    name=t.name), id=t.name))
            yield PreviewOptionList(*options, id="theme-list")
            with Horizontal(classes="buttons"):
                yield Button("Cancel", id="cancel-theme")
                yield Button("Apply", id="apply-theme", variant="primary")

    def on_mount(self) -> None:
        ol = self.query_one("#theme-list", OptionList)
        idx = self.theme_names.index(self.original) if self.original in self.theme_names else 0
        ol.highlighted = idx
        ol.focus()

    @on(OptionList.OptionHighlighted, "#theme-list")
    def preview_theme(self, event: OptionList.OptionHighlighted) -> None:
        if event.option_id:
            self.app.theme = event.option_id

    @on(OptionList.OptionSelected, "#theme-list")
    def apply_selected(self, event: OptionList.OptionSelected) -> None:
        if event.option_id:
            self.app.theme = event.option_id
            self.dismiss(event.option_id)

    @on(Button.Pressed, "#apply-theme")
    def apply_pressed(self) -> None:
        i = self.query_one("#theme-list", OptionList).highlighted
        chosen = self.theme_names[i] if i is not None and i < len(self.theme_names) else self.original
        self.app.theme = chosen
        self.dismiss(chosen)

    @on(Button.Pressed, "#cancel-theme")
    def action_cancel(self) -> None:
        self.app.theme = self.original
        self.dismiss(None)


class CurseForgeKeyModal(ModalScreen[str | None]):
    """Enter, update, or clear the CurseForge API key."""

    BINDINGS = [("escape", "dismiss(None)", "Cancel")]

    def compose(self) -> ComposeResult:
        existing = curseforge.api_key()
        with Vertical(classes="dialog"):
            yield Label("CurseForge API key", classes="dialog-title")
            yield Label(
                "CurseForge requires a free API key from console.curseforge.com. "
                "Your key is stored locally in ~/.copper/config.json.",
                classes="dialog-body",
                markup=False,
            )
            yield Input(value=existing, password=True, placeholder="Paste CurseForge API key", id="cf-key-input")
            with Horizontal(classes="buttons"):
                yield Button("Get key", id="cf-get-key")
                yield Button("Clear", id="cf-clear-key")
                yield Button("Cancel", id="cf-cancel-key")
                yield Button("Save", id="cf-save-key", variant="primary")

    def on_mount(self) -> None:
        self.query_one("#cf-key-input", Input).focus()

    @on(Button.Pressed, "#cf-get-key")
    def get_key(self) -> None:
        webbrowser.open(curseforge.KEY_URL)
        self.notify(curseforge.KEY_URL, title="Opened CurseForge Console", markup=False)

    @on(Button.Pressed, "#cf-clear-key")
    def clear_key(self) -> None:
        curseforge.save_api_key("")
        self.dismiss("")

    @on(Button.Pressed, "#cf-cancel-key")
    def cancel_key(self) -> None:
        self.dismiss(None)

    @on(Button.Pressed, "#cf-save-key")
    @on(Input.Submitted, "#cf-key-input")
    def save_key(self) -> None:
        key = self.query_one("#cf-key-input", Input).value.strip()
        curseforge.save_api_key(key)
        self.dismiss(key)
