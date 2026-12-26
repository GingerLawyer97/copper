"""Create servers and move them between versions."""

from __future__ import annotations

import shutil

import psutil

from . import CopperError, backup, content, java, loaders, models, net, process
from .models import Server

EULA_URL = "https://aka.ms/MinecraftEULA"


def total_memory_mb() -> int:
    return psutil.virtual_memory().total // (1024 * 1024)


def memory_choices() -> list[int]:
    """Sizes in MB that leave the computer some room."""
    room = max(1024, int(total_memory_mb() * 0.8))
    return [m for m in (1024, 2048, 3072, 4096, 6144, 8192, 10240, 12288, 16384, 24576, 32768) if m <= room]


def default_memory() -> int:
    return max(m for m in memory_choices() if m <= max(1024, min(4096, total_memory_mb() // 2 + 256)))


async def create(
    name: str,
    loader_id: str,
    mc_version: str,
    *,
    accept_eula: bool,
    memory_mb: int | None = None,
    properties: dict[str, str] | None = None,
    report: net.Report = net.silent,
) -> Server:
    name = name.strip()
    slug = models.check_new_name(name)
    loader = loaders.get(loader_id)
    if not accept_eula:
        raise CopperError(f"You need to accept the Minecraft EULA ({EULA_URL}) to run a server.")
    server = Server(name=name, slug=slug, loader=loader.id, mc_version=mc_version, memory_mb=memory_mb or default_memory())
    port = models.free_port()
    server.dir.mkdir(parents=True)
    try:
        report(f"Setting up {loader.name} {mc_version}", 0, 0)
        server.java_major = await loaders.java_for(mc_version)
        await java.ensure(server.java_major, report)
        await loader.install(server, report)
        (server.dir / "eula.txt").write_text(f"# Accepted in copper. {EULA_URL}\neula=true\n", encoding="utf-8")
        props = server.properties
        for key, value in {"server-port": str(port), "motd": name, **(properties or {})}.items():
            props.set(key, value)
        props.save()
        server.save()
    except BaseException:  # including a cancelled wizard
        shutil.rmtree(server.dir, ignore_errors=True)
        raise
    report(f"{name} is ready", 0, 0)
    return server


async def change_version(
    server: Server, mc_version: str, *, force: bool = False, report: net.Report = net.silent
) -> tuple[list[str], list[str]]:
    """Reinstall the server software at a version, then update its content to match."""
    if (await process.status(server)).alive:
        raise CopperError(f"Stop {server.name} before changing its version.")
    loader = loaders.get(server.loader)
    order = [v.id for v in await loader.versions()]
    if mc_version not in order:
        raise CopperError(f"{loader.name} isn't available for {mc_version}.")
    if server.mc_version in order and order.index(mc_version) > order.index(server.mc_version) and not force:
        raise CopperError("Going back to an older version can corrupt the world. Use --force if you're sure.")
    try:
        await backup.create(server, report, "_before-update")
    except CopperError as e:
        if "no world yet" not in str(e):
            raise
    draft = Server.load(server.dir)
    draft.mc_version = mc_version
    draft.java_major = await loaders.java_for(mc_version)
    await loader.install(draft, report)
    draft.save()
    server.__dict__.update(draft.__dict__)
    return await content.update_all(server, report)

