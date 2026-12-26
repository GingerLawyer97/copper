"""The `copper` command. With no arguments it opens the terminal UI."""

from __future__ import annotations

import asyncio
import sys
import threading
import time
from pathlib import Path
from typing import Annotated, Optional

import typer
from rich.console import Console
from rich.markup import escape
from rich.progress import BarColumn, DownloadColumn, Progress, SpinnerColumn, TextColumn
from rich.table import Table

from . import CopperError, __version__, backup, content, curseforge, loaders, models, modrinth, process, setup
from .models import KINDS

out = Console(highlight=False)
err = Console(stderr=True, highlight=False)
app = typer.Typer(
    help="Set up and run Minecraft servers on your own computer. Run [bold]copper[/bold] alone to open the UI.",
    rich_markup_mode="rich", no_args_is_help=False, add_completion=True, pretty_exceptions_enable=False,
)

ServerArg = Annotated[str, typer.Argument(help="Server name (or the start of it)", show_default=False)]
STATE_STYLE = {"running": "#4fb3a0", "starting": "#e3b266", "stopping": "#e3b266", "crashed": "#e5677a", "detached": "#e3b266"}


class Reporter:
    """Shows download progress as a bar and everything else as a line."""

    def __init__(self) -> None:
        self.progress = Progress(
            SpinnerColumn(style="#d97a53"), TextColumn("{task.description}"),
            BarColumn(complete_style="#d97a53", finished_style="#4fb3a0"), DownloadColumn(), console=out, transient=True,
        )
        self.task = None
        self.label = ""

    def __enter__(self) -> Reporter:
        self.progress.start()
        return self

    def __exit__(self, *_) -> None:
        self.progress.stop()

    def __call__(self, message: str, done: int, total: int) -> None:
        if done < 0:
            return  # installer chatter
        if total and not message.startswith("Saving"):
            if self.label != message:
                if self.task is not None:
                    self.progress.remove_task(self.task)
                self.task = self.progress.add_task(escape(message), total=total)
                self.label = message
            self.progress.update(self.task, completed=done, total=total)
        elif self.label != message:
            self.label = message
            out.print(f"[dim]•[/dim] {escape(message)}")


def ok(message: str) -> None:
    out.print(f"[#4fb3a0]✓[/] {escape(message)}")


def _restart_hint(server: models.Server) -> None:
    if asyncio.run(process.status(server)).alive:
        out.print(f"[dim]Restart to apply: copper restart {server.slug}[/dim]")


@app.callback(invoke_without_command=True)
def root(ctx: typer.Context, version: Annotated[bool, typer.Option("--version", help="Show the version.")] = False) -> None:
    if version:
        out.print(f"copper {__version__}")
        raise typer.Exit()
    if ctx.invoked_subcommand is None:
        from .tui.app import CopperApp

        CopperApp().run()


@app.command("new")
def new(
    name: Annotated[Optional[str], typer.Argument(help="What to call it", show_default=False)] = None,
    software: Annotated[Optional[str], typer.Option("--software", "-s", help="paper, fabric, neoforge, forge, vanilla, purpur, quilt or folia")] = None,
    version: Annotated[Optional[str], typer.Option("--version", "-v", help="Minecraft version, or 'latest'")] = None,
    memory: Annotated[Optional[int], typer.Option("--memory", "-m", help="Memory in MB", min=512)] = None,
    port: Annotated[Optional[int], typer.Option(help="Port players connect to", min=1024, max=65535)] = None,
    seed: Annotated[str, typer.Option(help="World seed")] = "",
    accept_eula: Annotated[bool, typer.Option("--accept-eula", help=f"Agree to the Minecraft EULA ({setup.EULA_URL})")] = False,
) -> None:
    """Create a server. Asks for anything you leave out."""
    name = name or typer.prompt("Server name")
    models.check_new_name(name)
    if not software:
        for loader in loaders.LOADERS.values():
            out.print(f"  [bold]{loader.id:<9}[/bold] [dim]{loader.tagline}[/dim]")
        software = typer.prompt("Software", default="paper")
    loader = loaders.get(software)
    if not version:
        version = typer.prompt("Minecraft version", default="latest")

    async def go() -> models.Server:
        available = await loader.versions()
        chosen = version
        if version == "latest":
            chosen = next(v.id for v in available if v.stable)
        elif version not in {v.id for v in available}:
            raise CopperError(f"{loader.name} isn't available for '{version}'. Try `copper versions {loader.id}`.")
        props = {k: v for k, v in {"server-port": str(port or ""), "level-seed": seed}.items() if v}
        with Reporter() as report:
            return await setup.create(name, loader.id, chosen, accept_eula=True, memory_mb=memory, properties=props, report=report)

    if not accept_eula and not typer.confirm(f"Do you accept the Minecraft EULA ({setup.EULA_URL})?"):
        raise CopperError("The EULA has to be accepted before a server can run.")
    server = asyncio.run(go())
    ok(f"Created {server.name} ({loader.name} {server.mc_version}). Start it with: copper start {server.slug}")


@app.command("list")
def list_() -> None:
    """Show your servers."""
    servers = models.all_servers()
    if not servers:
        out.print("No servers yet. Create one with [bold]copper new[/bold].")
        return

    async def states():
        return await asyncio.gather(*map(process.status, servers))

    table = Table(box=None, header_style="dim", pad_edge=False)
    for column in ("Server", "Software", "Status", "Players", "Port", "Memory"):
        table.add_column(column)
    for s, st in zip(servers, asyncio.run(states())):
        style = STATE_STYLE.get(st.state, "dim")
        table.add_row(
            f"[bold]{escape(s.name)}[/bold]", f"{loaders.get(s.loader).name} {s.mc_version}",
            f"[{style}]● {st.state}[/]", str(len(st.players)) if st.alive else "", str(s.port), f"{s.memory_mb / 1024:g} GB",
        )
    out.print(table)


@app.command()
def start(name: ServerArg, follow: Annotated[bool, typer.Option("--follow", "-f", help="Open the console too")] = False) -> None:
    """Start a server. It keeps running after you close the terminal."""
    server = models.find(name)
    with Reporter() as report:
        asyncio.run(process.start(server, report))
    ok(f"{server.name} is starting. Join at {process.lan_address()}:{server.port} (or localhost:{server.port} on this computer)")
    if follow:
        console(name)


@app.command()
def stop(name: ServerArg) -> None:
    """Save the world and stop a server."""
    server = models.find(name)

    async def go():
        await process.stop(server)
        await process.wait_stopped(server)

    with out.status(f"Stopping {escape(server.name)}"):
        asyncio.run(go())
    ok(f"{server.name} stopped")


@app.command()
def restart(name: ServerArg) -> None:
    """Stop a server, then start it again."""
    server = models.find(name)
    with Reporter() as report:
        report(f"Restarting {server.name}", 0, 0)
        asyncio.run(process.restart(server, report))
    ok(f"{server.name} is starting")


@app.command()
def kill(name: ServerArg, yes: Annotated[bool, typer.Option("--yes", "-y")] = False) -> None:
    """Force a stuck server to stop. Recent changes may be lost."""
    server = models.find(name)
    if not yes:
        typer.confirm(f"Force {server.name} to stop without saving?", abort=True)
    asyncio.run(process.kill(server))
    ok(f"{server.name} was forced to stop")


@app.command()
def cmd(name: ServerArg, command: Annotated[list[str], typer.Argument(help="e.g. whitelist add Steve")]) -> None:
    """Run one command on a server's console."""
    server = models.find(name)
    tail = process.LogTail(server.log_file)
    tail.read()
    asyncio.run(process.command(server, " ".join(command)))
    time.sleep(0.6)
    for line in tail.read()[1]:
        out.print(line, markup=False)


@app.command()
def console(name: ServerArg) -> None:
    """Follow a server's console and type commands. Ctrl+C leaves it running."""
    server = models.find(name)
    if not asyncio.run(process.status(server)).alive:
        raise CopperError(f"{server.name} isn't running.")
    out.print("[dim]Type commands and press Enter. Ctrl+C leaves the console; the server keeps running.[/dim]")
    tail = process.LogTail(server.log_file, 1 << 14)

    def typed() -> None:
        for line in sys.stdin:
            if line.strip():
                try:
                    asyncio.run(process.command(server, line.strip()))
                except CopperError:
                    return

    threading.Thread(target=typed, daemon=True).start()
    try:
        checked = time.monotonic()
        while True:
            for line in tail.read()[1]:
                out.print(line, markup=False)
            if time.monotonic() - checked > 1:
                checked = time.monotonic()
                if not asyncio.run(process.status(server)).alive:
                    for line in tail.read()[1]:
                        out.print(line, markup=False)
                    return
            time.sleep(0.15)
    except KeyboardInterrupt:
        out.print()


@app.command()
def versions(software: str = typer.Argument("paper"), all_: bool = typer.Option(False, "--all", help="Include snapshots")) -> None:
    """List Minecraft versions a server type supports."""
    found = asyncio.run(loaders.get(software).versions())
    out.print("  ".join(v.id for v in found if v.stable or all_))


def _kind(server: models.Server, kind: str | None) -> str:
    kind = (kind or modrinth.kinds_for(server)[0]).lower().replace("-", "").replace(" ", "").rstrip("s")
    if kind not in KINDS:
        raise CopperError(f"Unknown type '{kind}'. Choose from: {', '.join(KINDS)}.")
    return kind


KindOpt = Annotated[Optional[str], typer.Option("--type", "-t", help="mod, plugin, datapack or resourcepack. Defaults to what the server runs")]
SourceOpt = Annotated[str, typer.Option("--source", help="modrinth or curseforge")]


def _source(name: str) -> str:
    value = name.lower().strip()
    if value not in ("modrinth", "curseforge"):
        raise CopperError(f"Unknown source '{name}'. Choose from: modrinth, curseforge.")
    return value


@app.command()
def search(name: ServerArg, query: Annotated[list[str], typer.Argument()], type_: KindOpt = None, source: SourceOpt = "modrinth") -> None:
    """Find mods, plugins and packs that work on a server."""
    server = models.find(name)
    kind = _kind(server, type_)
    src = _source(source)
    provider = curseforge if src == "curseforge" else modrinth
    hits = asyncio.run(provider.search(server, kind, " ".join(query), limit=12))
    if not hits:
        out.print(f"No {KINDS[kind].lower()}s for {server.loader} {server.mc_version} match that.")
    for h in hits:
        ref = h.id if src == "curseforge" else h.slug
        out.print(f"[bold #d97a53]{escape(ref)}[/]  {escape(h.title)} [dim]by {escape(h.author)}, {h.downloads:,} downloads[/dim]")
        out.print(f"  [dim]{escape(h.description)}[/dim]")


@app.command()
def add(
    name: ServerArg,
    items: Annotated[list[str], typer.Argument(help="Project IDs/names from `copper search`, or paths to .jar/.zip files")],
    type_: KindOpt = None,
    source: SourceOpt = "modrinth",
) -> None:
    """Install mods, plugins or packs, with anything they depend on."""
    server = models.find(name)
    src = _source(source)
    for item in items:
        if item.endswith((".jar", ".zip")):
            added = [content.install_file(server, Path(item).expanduser(), _kind(server, type_) if type_ else None)]
        else:
            with Reporter() as report:
                added = asyncio.run(content.install(server, _kind(server, type_), item, report=report, source=src))
        extra = f" (plus {', '.join(c.title for c in added[1:])})" if added[1:] else ""
        ok(f"Added {added[0].title} {added[0].version}{extra}")
    _restart_hint(server)


@app.command()
def installed(name: ServerArg) -> None:
    """List what's installed on a server."""
    server = models.find(name)
    items = content.scan(server)
    if not items:
        out.print(f"Nothing installed yet. Try: copper search {server.slug} <words>")
        return
    table = Table(box=None, header_style="dim", pad_edge=False)
    for column in ("Name", "Type", "Version", ""):
        table.add_column(column)
    for c in items:
        notes = ", ".join(filter(None, ["" if c.enabled else "off", "needed by another" if c.dependency else "", "CurseForge" if c.source == "curseforge" else ""]))
        table.add_row(escape(c.title), KINDS[c.kind], escape(c.version or "local file"), f"[dim]{notes}[/dim]")
    out.print(table)


@app.command()
def remove(name: ServerArg, item: Annotated[str, typer.Argument(help="Name as shown by `copper installed`")]) -> None:
    """Remove a mod, plugin or pack."""
    server = models.find(name)
    found = content.lookup(server, item)
    content.remove(server, found)
    ok(f"Removed {found.title}")
    _restart_hint(server)


@app.command()
def toggle(name: ServerArg, item: str) -> None:
    """Switch a mod or plugin on or off without deleting it."""
    server = models.find(name)
    found = content.lookup(server, item)
    content.set_enabled(server, found, not found.enabled)
    ok(f"{found.title} is {'on' if found.enabled else 'off'}")
    _restart_hint(server)


def _print_updates(updated: list[str], problems: list[str]) -> None:
    for line in updated:
        ok(line)
    for line in problems:
        out.print(f"[#e3b266]![/] {escape(line)}")
    if not updated and not problems:
        ok("Everything is up to date")


@app.command()
def update(name: ServerArg) -> None:
    """Update everything installed on a server."""
    server = models.find(name)
    with Reporter() as report:
        result = asyncio.run(content.update_all(server, report))
    _print_updates(*result)
    if result[0]:
        _restart_hint(server)


@app.command()
def upgrade(
    name: ServerArg,
    version: Annotated[Optional[str], typer.Argument(help="Minecraft version. Leave out to get the newest build of the current one")] = None,
    force: Annotated[bool, typer.Option("--force", help="Allow going back to an older version")] = False,
) -> None:
    """Change Minecraft version or refresh the server software. Backs up the world first."""
    server = models.find(name)
    with Reporter() as report:
        result = asyncio.run(setup.change_version(server, version or server.mc_version, force=force, report=report))
    ok(f"{server.name} is on {loaders.get(server.loader).name} {server.mc_version}" + (f" (build {server.build})" if server.build else ""))
    if any(result):
        _print_updates(*result)


@app.command()
def config(
    name: ServerArg,
    key: Annotated[Optional[str], typer.Argument(help="A server.properties key, or: memory, java-args, auto-restart")] = None,
    value: Annotated[Optional[str], typer.Argument()] = None,
) -> None:
    """Show or change settings."""
    server = models.find(name)
    props = server.properties
    if key is None:
        own = {"memory": server.memory_mb, "java-args": server.jvm_args, "auto-restart": str(server.auto_restart).lower()}
        for k, v in {**own, **props.items()}.items():
            secret = v and ("password" in k or "secret" in k)
            out.print(f"[dim]{escape(k)}[/dim] = {'••••••' if secret else escape(str(v))}")
        return
    if value is None:
        own = {"memory": str(server.memory_mb), "java-args": server.jvm_args, "auto-restart": str(server.auto_restart).lower()}
        out.print(own.get(key, props.get(key)), markup=False)
        return
    if key == "memory":
        if not value.isdigit() or int(value) < 512:
            raise CopperError("Memory is a number of megabytes, 512 or more.")
        server.memory_mb = int(value)
        server.save()
    elif key == "java-args":
        server.jvm_args = value
        server.save()
    elif key == "auto-restart":
        server.auto_restart = value.lower() in ("true", "yes", "on", "1")
        server.save()
    else:
        props.set(key, value)
        props.save()
    ok(f"{key} = {value}")
    _restart_hint(server)


@app.command("backup")
def backup_(name: ServerArg) -> None:
    """Back up a server's world, even while it's running."""
    server = models.find(name)
    with out.status("Backing up"):
        made = asyncio.run(backup.create(server))
    ok(f"Saved {made.name} ({made.size / 1e6:.1f} MB) in {made.path.parent}")


@app.command()
def backups(name: ServerArg) -> None:
    """List a server's backups."""
    found = backup.list_backups(models.find(name))
    if not found:
        out.print("No backups yet.")
    for b in found:
        out.print(f"{b.name}  [dim]{b.size / 1e6:.1f} MB[/dim]")


@app.command()
def restore(
    name: ServerArg, which: Annotated[str, typer.Argument(help="Backup name, or 'latest'")] = "latest",
    yes: Annotated[bool, typer.Option("--yes", "-y")] = False,
) -> None:
    """Replace the world with a backup. The current world is backed up first."""
    server = models.find(name)
    chosen = backup.find(server, which)
    if not yes:
        typer.confirm(f"Replace {server.name}'s world with {chosen.name}?", abort=True)
    with out.status("Restoring"):
        asyncio.run(backup.restore(server, chosen))
    ok(f"Restored {chosen.name}")


@app.command()
def delete(name: ServerArg, yes: Annotated[bool, typer.Option("--yes", "-y")] = False) -> None:
    """Delete a server and its world. Backups are kept."""
    server = models.find(name)
    if asyncio.run(process.status(server)).alive:
        raise CopperError(f"Stop {server.name} before deleting it.")
    if not yes:
        typer.confirm(f"Delete {server.name} and its world for good?", abort=True)
    models.delete(server)
    ok(f"Deleted {server.name}")


@app.command()
def path(name: ServerArg) -> None:
    """Print a server's folder."""
    out.print(str(models.find(name).dir), markup=False, soft_wrap=True)


def main() -> None:
    try:
        app()
    except CopperError as e:
        err.print(f"[#e5677a]✗[/] {escape(str(e))}")
        sys.exit(1)
    except KeyboardInterrupt:
        sys.exit(130)


if __name__ == "__main__":
    main()
