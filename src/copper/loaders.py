"""Server software: which versions exist and how to install each one."""

from __future__ import annotations

import asyncio
import os
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path

from . import CopperError, java, net
from .models import Server

MOJANG = "https://piston-meta.mojang.com/mc/game/version_manifest_v2.json"
PAPER = "https://fill.papermc.io/v3/projects"
PURPUR = "https://api.purpurmc.org/v2/purpur"
FABRIC = "https://meta.fabricmc.net/v2/versions"
QUILT = "https://meta.quiltmc.org/v3/versions"
NEOFORGE = "https://maven.neoforged.net/api/maven/versions/releases/net/neoforged/neoforge"
NEOFORGE_JAR = "https://maven.neoforged.net/releases/net/neoforged/neoforge/{v}/neoforge-{v}-installer.jar"
FORGE = "https://files.minecraftforge.net/net/minecraftforge/forge/promotions_slim.json"
FORGE_JAR = "https://maven.minecraftforge.net/net/minecraftforge/forge/{v}/forge-{v}-installer.jar"


@dataclass(frozen=True)
class GameVersion:
    id: str
    stable: bool = True


@dataclass(frozen=True)
class Loader:
    id: str
    name: str
    tagline: str
    about: str
    content: str | None  # "mod", "plugin" or None
    modrinth: tuple[str, ...]  # loader names whose files run here
    versions: Callable[[], Awaitable[list[GameVersion]]]
    install: Callable[[Server, net.Report], Awaitable[None]]


def version_key(version: str) -> tuple[int, ...]:
    return tuple(int(n) for n in re.findall(r"\d+", version))


def is_release(version: str) -> bool:
    return re.fullmatch(r"\d+(\.\d+)+", version) is not None


# --- Mojang -------------------------------------------------------------------

async def _mojang_version(mc: str) -> dict:
    manifest = await net.get_json(MOJANG)
    entry = next((v for v in manifest["versions"] if v["id"] == mc), None)
    if not entry:
        raise CopperError(f"Mojang doesn't list a Minecraft version called '{mc}'.")
    return await net.get_json(entry["url"])


async def java_for(mc: str) -> int:
    return (await _mojang_version(mc)).get("javaVersion", {}).get("majorVersion", 8)


async def _vanilla_versions() -> list[GameVersion]:
    manifest = await net.get_json(MOJANG)
    # Mojang only publishes server jars from 1.2.5 onwards
    return [
        GameVersion(v["id"], v["type"] == "release")
        for v in manifest["versions"]
        if v["type"] in ("release", "snapshot") and v.get("releaseTime", "9") >= "2012-03-29"
    ]


async def _vanilla_install(server: Server, report: net.Report) -> None:
    downloads = (await _mojang_version(server.mc_version)).get("downloads", {})
    if "server" not in downloads:
        raise CopperError(f"Mojang doesn't publish a server for {server.mc_version}.")
    jar = downloads["server"]
    await net.download(
        jar["url"], server.dir / "server.jar", hashes={"sha1": jar["sha1"]}, report=report,
        label=f"Downloading Minecraft {server.mc_version}",
    )
    server.build = ""
    server.launch = ["-jar", "server.jar"]


# --- Paper, Folia, Purpur -----------------------------------------------------

def _paper(project: str):
    async def versions() -> list[GameVersion]:
        groups = (await net.get_json(f"{PAPER}/{project}"))["versions"]
        ids = [v for group in groups.values() for v in group]
        # newest first, with 26.4 ahead of 26.4-rc-1
        ids.sort(key=lambda v: (version_key(v.split("-")[0]), is_release(v), version_key(v)), reverse=True)
        return [GameVersion(v, is_release(v)) for v in ids]

    async def install(server: Server, report: net.Report) -> None:
        builds = await net.get_json(f"{PAPER}/{project}/versions/{server.mc_version}/builds")
        builds = sorted(builds, key=lambda b: b["id"], reverse=True)
        if not builds:
            raise CopperError(f"No {project.title()} builds for {server.mc_version} yet.")
        build = next((b for b in builds if b["channel"] in ("STABLE", "RECOMMENDED")), builds[0])
        if build["channel"] not in ("STABLE", "RECOMMENDED"):
            report(f"No stable {project.title()} for {server.mc_version} yet; using {build['channel'].lower()} build {build['id']}", 0, 0)
        jar = build["downloads"]["server:default"]
        await net.download(
            jar["url"], server.dir / "server.jar", hashes={"sha256": jar.get("checksums", {}).get("sha256", "")},
            report=report, label=f"Downloading {project.title()} {server.mc_version} build {build['id']}",
        )
        server.build = str(build["id"])
        server.launch = ["-jar", "server.jar"]

    return versions, install


async def _purpur_versions() -> list[GameVersion]:
    data = await net.get_json(PURPUR)
    return [GameVersion(v, is_release(v)) for v in reversed(data["versions"])]


async def _purpur_install(server: Server, report: net.Report) -> None:
    url = f"{PURPUR}/{server.mc_version}/latest"
    build = await net.get_json(url)
    if build.get("metadata", {}).get("type") == "experimental":
        report(f"Purpur for {server.mc_version} is still experimental", 0, 0)
    await net.download(
        f"{PURPUR}/{server.mc_version}/{build['build']}/download", server.dir / "server.jar",
        hashes={"md5": build.get("md5", "")}, report=report,
        label=f"Downloading Purpur {server.mc_version} build {build['build']}",
    )
    server.build = str(build["build"])
    server.launch = ["-jar", "server.jar"]


# --- Fabric, Quilt ------------------------------------------------------------

async def _fabric_versions() -> list[GameVersion]:
    return [GameVersion(v["version"], v["stable"]) for v in await net.get_json(f"{FABRIC}/game")]


async def _fabric_install(server: Server, report: net.Report) -> None:
    loaders = [entry["loader"] for entry in await net.get_json(f"{FABRIC}/loader/{server.mc_version}")]
    installers = await net.get_json(f"{FABRIC}/installer")
    if not loaders:
        raise CopperError(f"Fabric doesn't support {server.mc_version} yet.")
    loader = next((v for v in loaders if v.get("stable")), loaders[0])["version"]
    installer = next((v for v in installers if v.get("stable")), installers[0])["version"]
    await net.download(
        f"{FABRIC}/loader/{server.mc_version}/{loader}/{installer}/server/jar", server.dir / "server.jar",
        report=report, label=f"Downloading Fabric {loader}",
    )
    server.build = loader
    server.launch = ["-jar", "server.jar"]


async def _quilt_versions() -> list[GameVersion]:
    return [GameVersion(v["version"], v["stable"]) for v in await net.get_json(f"{QUILT}/game")]


async def _quilt_install(server: Server, report: net.Report) -> None:
    loaders = [e["loader"]["version"] for e in await net.get_json(f"{QUILT}/loader/{server.mc_version}")]
    if not loaders:
        raise CopperError(f"Quilt doesn't support {server.mc_version} yet.")
    loader = next((v for v in loaders if "-" not in v), loaders[0])
    installer = (await net.get_json(f"{QUILT}/installer"))[0]
    await _run_installer(
        server, installer["url"],
        ["install", "server", server.mc_version, loader, f"--install-dir={server.dir}", "--download-server"],
        f"Quilt {loader}", report,
    )
    if not (server.dir / "quilt-server-launch.jar").exists():
        raise CopperError("The Quilt installer finished but didn't produce a server.")
    server.build = loader
    server.launch = ["-jar", "quilt-server-launch.jar"]


# --- Forge, NeoForge ----------------------------------------------------------

def neoforge_game_version(version: str) -> str:
    """21.1.90 -> 1.21.1, 21.0.5 -> 1.21, 26.4.1.5-beta -> 26.4.1, 26.4.0.3 -> 26.4"""
    parts = version.split("-")[0].split("+")[0].split(".")
    if int(parts[0]) >= 26:
        kept = parts[:3] if parts[2] != "0" else parts[:2]
    else:
        kept = ["1", parts[0]] + ([parts[1]] if parts[1] != "0" else [])
    return ".".join(kept)


async def _neoforge_builds() -> dict[str, str]:
    """Minecraft version -> best NeoForge build, preferring non-beta."""
    best: dict[str, tuple] = {}
    for v in (await net.get_json(NEOFORGE))["versions"]:
        if not re.fullmatch(r"\d+(\.\d+){2,3}(-beta)?", v) or int(v.split(".")[0]) < 20:
            continue  # alphas and joke releases
        rank = ("-beta" not in v, version_key(v), v)
        mc = neoforge_game_version(v)
        best[mc] = max(best.get(mc, rank), rank)
    return {mc: rank[2] for mc, rank in best.items()}


async def _neoforge_versions() -> list[GameVersion]:
    return [GameVersion(v) for v in sorted(await _neoforge_builds(), key=version_key, reverse=True)]


async def _neoforge_install(server: Server, report: net.Report) -> None:
    build = (await _neoforge_builds()).get(server.mc_version)
    if not build:
        raise CopperError(f"No NeoForge build for {server.mc_version}.")
    if "-beta" in build:
        report(f"NeoForge for {server.mc_version} is still in beta", 0, 0)
    await _run_installer(server, NEOFORGE_JAR.format(v=build), ["--installServer"], f"NeoForge {build}", report)
    server.build = build
    server.launch = forge_launch(server.dir, f"neoforged/neoforge/{build}")


async def _forge_builds() -> dict[str, str]:
    promos = (await net.get_json(FORGE))["promos"]
    builds: dict[str, str] = {}
    for channel in ("latest", "recommended"):  # recommended wins
        for key, build in promos.items():
            mc, _, chan = key.rpartition("-")
            if chan == channel and is_release(mc) and version_key(mc) >= (1, 12):
                builds[mc] = build
    return builds


async def _forge_versions() -> list[GameVersion]:
    return [GameVersion(v) for v in sorted(await _forge_builds(), key=version_key, reverse=True)]


async def _forge_install(server: Server, report: net.Report) -> None:
    build = (await _forge_builds()).get(server.mc_version)
    if not build:
        raise CopperError(f"No Forge build for {server.mc_version}.")
    full = f"{server.mc_version}-{build}"
    await _run_installer(server, FORGE_JAR.format(v=full), ["--installServer"], f"Forge {build}", report)
    server.build = build
    server.launch = forge_launch(server.dir, f"minecraftforge/forge/{full}")


def forge_launch(directory: Path, library: str) -> list[str]:
    """Modern installers leave an argument file; older ones leave a jar to run."""
    args = directory / "libraries" / "net" / library / ("win_args.txt" if os.name == "nt" else "unix_args.txt")
    if args.exists():
        return [f"@{args.relative_to(directory).as_posix()}"]
    version = library.rsplit("/", 1)[1]
    for pattern in (f"*forge-{version}-shim.jar", f"*forge-{version}.jar", f"*forge-{version}-universal.jar"):
        if jar := next(directory.glob(pattern), None):
            return ["-jar", jar.name]
    raise CopperError("The installer finished but didn't leave anything copper knows how to start.")


async def _run_installer(server: Server, url: str, args: list[str], label: str, report: net.Report) -> None:
    java_bin = await java.ensure(server.java_major, report)
    jar = server.dir / "installer.jar"
    await net.download(url, jar, report=report, label=f"Downloading the {label} installer")
    report(f"Installing {label} (this can take a few minutes)", 0, 0)
    process = await asyncio.create_subprocess_exec(
        str(java_bin), "-jar", str(jar), *args, cwd=server.dir,
        stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
        limit=1 << 20,
    )
    tail: list[str] = []
    try:
        async for raw in process.stdout:
            if line := raw.decode("utf-8", "replace").strip():
                tail = [*tail[-7:], line]
                report(line, -1, 0)  # -1 marks installer chatter
        code = await process.wait()
    finally:
        if process.returncode is None:
            process.kill()
            await process.wait()
        jar.unlink(missing_ok=True)
        jar.with_name("installer.jar.log").unlink(missing_ok=True)
    if code:
        raise CopperError(f"The {label} installer failed:\n" + "\n".join(tail))


_paper_versions, _paper_install = _paper("paper")
_folia_versions, _folia_install = _paper("folia")

LOADERS: dict[str, Loader] = {
    loader.id: loader
    for loader in (
        Loader("paper", "Paper", "Fast, supports plugins",
               "The usual pick for playing with friends. Runs better than the official server and supports "
               "thousands of plugins. Players join with the normal game, nothing to install.",
               "plugin", ("paper", "spigot", "bukkit"), _paper_versions, _paper_install),
        Loader("fabric", "Fabric", "Lightweight mods",
               "A small, quick-to-update mod loader. Good for performance and quality-of-life mods. Mods that add "
               "new content must be installed by every player too.",
               "mod", ("fabric",), _fabric_versions, _fabric_install),
        Loader("neoforge", "NeoForge", "Big content mods",
               "Home of most large content mods on recent Minecraft versions. Every player needs NeoForge and the "
               "same mods.",
               "mod", ("neoforge",), _neoforge_versions, _neoforge_install),
        Loader("forge", "Forge", "Classic mods",
               "The long-running mod loader. Choose it when the mods you want ask for Forge, especially on older "
               "versions. Every player needs Forge and the same mods.",
               "mod", ("forge",), _forge_versions, _forge_install),
        Loader("vanilla", "Vanilla", "The official server",
               "Exactly what Mojang ships. No mods or plugins, but data packs and a server resource pack still "
               "work. Snapshots are available here first.",
               None, (), _vanilla_versions, _vanilla_install),
        Loader("purpur", "Purpur", "Paper with more switches",
               "Built on Paper and runs the same plugins, with hundreds of extra gameplay settings to tweak.",
               "plugin", ("purpur", "paper", "spigot", "bukkit"), _purpur_versions, _purpur_install),
        Loader("quilt", "Quilt", "Fabric's cousin",
               "A community fork of Fabric. Runs Quilt mods and most Fabric mods.",
               "mod", ("quilt", "fabric"), _quilt_versions, _quilt_install),
        Loader("folia", "Folia", "For very busy servers",
               "Paper split across CPU cores, for large player counts spread over the map. Only plugins made for "
               "Folia work, so skip it for a small group.",
               "plugin", ("folia",), _folia_versions, _folia_install),
    )
}


def get(loader_id: str) -> Loader:
    try:
        return LOADERS[loader_id.lower()]
    except KeyError:
        raise CopperError(f"Unknown software '{loader_id}'. Choose from: {', '.join(LOADERS)}.") from None
