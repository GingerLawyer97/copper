"""Small pieces shared by the screens."""

from __future__ import annotations

import asyncio
import threading
import time
from collections import deque

from textual import events, on
from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical
from textual.content import Content
from textual.widget import Widget
from textual.widgets import Button, Label, ListItem, OptionList, Static
from textual.widgets._toast import Toast

from .. import CopperError, loaders
from ..models import Server
from ..process import Status
from .theme import STATES


def ago(seconds: float) -> str:
    seconds = int(max(0, seconds))
    for size, unit in ((86400, "d"), (3600, "h"), (60, "m")):
        if seconds >= size:
            rest = seconds % size * {"d": 24, "h": 60, "m": 0}[unit] // size
            return f"{seconds // size}{unit}" + (f" {rest}{'h' if unit == 'd' else 'm'}" if rest else "")
    return f"{seconds}s"


def size(n: float) -> str:
    for scale, unit in ((1e9, "GB"), (1e6, "MB")):
        if n >= scale:
            return f"{n / scale:.1f} {unit}"
    return f"{n / 1e3:.0f} KB"


def when(moment: float) -> str:
    seconds = time.time() - moment
    return "just now" if seconds < 60 else f"{ago(seconds)} ago"


def explain(error: Exception) -> str:
    """Plain words for expected problems; enough detail to report the rest."""
    if isinstance(error, (CopperError, OSError)):
        return str(error)
    return f"Something unexpected went wrong ({type(error).__name__}: {error})."


def count(n: int) -> str:
    return f"{n / 1e6:.1f}M" if n >= 1e6 else f"{n / 1e3:.0f}k" if n >= 1e3 else str(n)


class Activity(Static):
    """One line showing what copper is busy with. Safe to call from any thread."""

    DEFAULT_CSS = "Activity { height: 1; display: none; } Activity.-on { display: block; }"

    def on_mount(self) -> None:
        self._loop = asyncio.get_running_loop()
        self._thread = threading.get_ident()

    def report(self, message: str, done: int = 0, total: int = 0) -> None:
        if threading.get_ident() != self._thread:
            self._loop.call_soon_threadsafe(self.report, message, done, total)
            return
        if done < 0 or not self.is_attached:
            return
        self.add_class("-on")
        if total:
            filled = round(20 * done / total)
            amount = f"{done / total:.0%}"
            self.update(Content.from_markup(
                "$message  [$primary]$a[/][$border-blurred]$b[/]  [$muted]$amount[/]",
                message=message, a="━" * filled, b="━" * (20 - filled), amount=amount))
        else:
            self.update(Content.from_markup("[$primary]◆[/] $message", message=message))

    def clear_report(self) -> None:
        if self.is_attached:
            self.remove_class("-on")


class ServerCard(ListItem):
    def __init__(self, server: Server) -> None:
        super().__init__()
        self.server = server
        self.status = Status()

    def compose(self) -> ComposeResult:
        yield Static(self.face())

    def face(self) -> Content:
        glyph, colour, words = STATES[self.status.state]
        extra = words
        if self.status.state == "running":
            n = len(self.status.players)
            extra = f"{n} player{'' if n == 1 else 's'}" if n else words
        return Content.from_markup(
            f"[{colour}]{glyph}[/] [b]$name[/b]\n  [$muted]$software[/]\n  [{colour}]$extra[/]",
            name=self.server.name, software=f"{loaders.get(self.server.loader).name} {self.server.mc_version}", extra=extra)

    def show(self, status: Status) -> None:
        if (status.state, status.players) != (self.status.state, self.status.players):
            self.status = status
            self.query_one(Static).update(self.face())


class History(Widget):
    """A sparkline on a fixed 0 to 1 scale, so a quiet server looks quiet."""

    BLOCKS = "▁▂▃▄▅▆▇█"

    def __init__(self) -> None:
        super().__init__()
        self.samples: deque[float] = deque(maxlen=200)

    def render(self) -> Content:
        width = self.size.width
        shown = list(self.samples)[-width:]
        bars = "".join(self.BLOCKS[min(7, int(v * 8))] for v in shown)
        return Content.from_markup("[$border-blurred]$rest[/][$primary]$bars[/]", rest="▁" * (width - len(bars)), bars=bars)


class Meter(Vertical):
    """A reading with its recent history, or a line of detail."""

    def __init__(self, label: str, history: bool = True, **kwargs) -> None:
        super().__init__(**kwargs)
        self.label, self.has_history = label, history

    def compose(self) -> ComposeResult:
        with Horizontal():
            yield Label(self.label, classes="meter-label")
            yield Label("–", classes="meter-value")
        yield History() if self.has_history else Static("", classes="meter-detail", markup=False)

    def push(self, text: str, share: float = 0, detail: str = "") -> None:
        self.query_one(".meter-value", Label).update(Content(text))
        if self.has_history:
            history = self.query_one(History)
            history.samples.append(max(0.0, min(1.0, share)))
            history.refresh()
        else:
            self.query_one(".meter-detail", Static).update(detail)

    def reset(self) -> None:
        self.query_one(".meter-value", Label).update("–")
        if self.has_history:
            history = self.query_one(History)
            history.samples.clear()
            history.refresh()
        else:
            self.query_one(".meter-detail", Static).update("")


class Steps(Static):
    """Wizard progress: finished steps take on patina."""

    def __init__(self, names: list[str]) -> None:
        super().__init__()
        self.names = names

    def show(self, current: int) -> None:
        parts = []
        for i, name in enumerate(self.names):
            style = "$success" if i < current else "b $primary" if i == current else "$muted"
            glyph = "●" if i <= current else "○"
            parts.append(f"[{style}]{glyph} {name}[/]")
        self.update("[$border-blurred] ─ [/]".join(parts))


class Field(Horizontal):
    """A labelled form control with an optional hint."""

    def __init__(self, label: str, control: Widget, hint: str = "") -> None:
        super().__init__()
        self.label, self.control, self.hint = label, control, hint

    def compose(self) -> ComposeResult:
        with Vertical(classes="field-text"):
            yield Label(self.label, markup=False)
            if self.hint:
                yield Label(self.hint, classes="hint", markup=False)
        yield self.control


class PreviewOptionList(OptionList):
    """Single-clicking highlights an option without selecting; Enter or double-click selects."""

    def __init__(self, *content, **kwargs) -> None:
        super().__init__(*content, **kwargs)
        self._skip_select = False

    async def _on_click(self, event: events.Click) -> None:
        clicked_option: int | None = event.style.meta.get("option")
        self._skip_select = clicked_option is not None and not self._options[clicked_option].disabled and event.chain < 2

    def action_select(self) -> None:
        if self._skip_select:
            self._skip_select = False
            return
        super().action_select()


class ClosableToast(Toast):
    """Notification toast with an explicit close button and continuous left border."""

    DEFAULT_CSS = """
    ClosableToast {
        layout: horizontal;
        width: 60;
        max-width: 50%;
        height: auto;
        margin-top: 1;
        padding: 1 1 1 2;
        background: $panel-lighten-1;
    }
    ClosableToast.-information { border-left: heavy $success; }
    ClosableToast.-warning { border-left: heavy $warning; }
    ClosableToast.-error { border-left: heavy $error; }
    ClosableToast > .toast-body { width: 1fr; height: auto; padding-right: 1; }
    ClosableToast .toast--title { width: 100%; height: auto; text-style: bold; color: $foreground; }
    ClosableToast.-information .toast--title { color: $text-success; }
    ClosableToast.-warning .toast--title { color: $text-warning; }
    ClosableToast.-error .toast--title { color: $text-error; }
    ClosableToast .toast-message { width: 100%; height: auto; }
    ClosableToast > Button.toast-close {
        width: 3;
        min-width: 3;
        height: 1;
        padding: 0;
        border: none;
        background: transparent;
        color: $muted;
        text-style: bold;
        content-align: center middle;
    }
    ClosableToast > Button.toast-close:hover, ClosableToast > Button.toast-close:focus {
        color: $foreground;
        background: $panel-lighten-2;
    }
    """

    def compose(self) -> ComposeResult:
        notification = self._notification
        message = Content.from_markup(notification.message) if notification.markup else Content(notification.message)
        with Vertical(classes="toast-body"):
            if notification.title:
                yield Static(Content(notification.title), classes="toast--title")
            yield Static(message, classes="toast-message")
        yield Button("×", classes="toast-close", tooltip="Close")

    def render(self) -> Content:
        return Content("")

    @on(Button.Pressed, ".toast-close")
    def close_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        self._expire()
