"""Install, update, toggle and remove mods, plugins and packs."""

from __future__ import annotations

import asyncio
import shutil
import zipfile
from pathlib import Path

from . import CopperError, curseforge, modrinth, net
from .models import KINDS, Content, Server

OFF = ".disabled"


def folder(server: Server, kind: str) -> Path:
    return {"mod": server.dir / "mods", "plugin": server.dir / "plugins"}.get(kind) or server.world / "datapacks"


def path_of(server: Server, item: Content) -> Path:
    return folder(server, item.kind) / (item.filename + ("" if item.enabled else OFF))


def _set_pack(server: Server, url: str, sha1: str) -> None:
    props = server.properties
    props.set("resource-pack", url)
    props.set("resource-pack-sha1", sha1)
    props.save()


def _provider(source: str):
    return curseforge if source == "curseforge" else modrinth


async def _fetch(
    server: Server, kind: str, title: str, version: dict, dependency: bool, report: net.Report, source: str = "modrinth"
) -> Content:
    """Put one version in place, replacing whatever version was there."""
    provider = _provider(source)
    file = provider.primary_file(version)
    name = Path(file["filename"].replace("\\", "/")).name
    if name in ("", ".", ".."):
        raise CopperError(f"{title} has an unusable file name.")
    old = next((c for c in server.content if c.kind == kind and c.project_id == version["project_id"] and c.source == source), None)
    item = Content(
        kind, title, name, version["project_id"], version["id"], version["version_number"],
        version["date_published"], dependency and (old.dependency if old else True), old.enabled if old else True,
        source=source,
    )
    if kind == "resourcepack":
        # Players' games download this straight from the provider, so there is nothing to host.
        if item.enabled:
            _set_pack(server, file["url"], file["hashes"].get("sha1", ""))
        server.content = [c for c in server.content if c.kind != "resourcepack"]  # a server offers one pack
    else:
        await net.download(
            file["url"], path_of(server, item),
            hashes={"sha512": file["hashes"].get("sha512", ""), "sha1": file["hashes"].get("sha1", "")},
            report=report, label=f"Downloading {title}",
        )
        if old and old.filename != name:
            path_of(server, old).unlink(missing_ok=True)
        server.content = [c for c in server.content if c is not old]
    server.content.append(item)
    server.save()
    return item


async def install(
    server: Server, kind: str, project: str, *, version_id: str | None = None, report: net.Report = net.silent, source: str = "modrinth"
) -> list[Content]:
    """Install a project and everything it requires. The project itself comes first."""
    modrinth._check_kind(server, kind)
    provider = _provider(source)
    done: list[Content] = []
    seen: set[str] = set()

    async def add(id_or_slug: str, wanted: str | None, dependency: bool) -> None:
        info = await provider.project(id_or_slug)
        if info["id"] in seen:
            return
        seen.add(info["id"])
        if dependency and any(c.project_id == info["id"] and c.kind == kind and c.source == source for c in server.content):
            return
        report(f"Checking {info['title']}", 0, 0)
        candidates = await provider.versions(server, kind, info["id"])
        if wanted:
            chosen = next((v for v in candidates if v["id"] == wanted), None)
            if not chosen and not dependency:
                raise CopperError(f"That version of {info['title']} isn't made for {server.loader} {server.mc_version}.")
            chosen = chosen or provider.best(candidates)
        else:
            chosen = provider.best(candidates)
        if not chosen:
            raise CopperError(f"{info['title']} has no {KINDS[kind].lower()} version for {server.loader} {server.mc_version}.")
        if source == "curseforge" and info.get("url"):
            chosen["project_url"] = info["url"]
        # Dependencies first, so a missing one stops the install before anything half-works.
        for dep in chosen.get("dependencies", []):
            if dep["dependency_type"] != "required":
                continue
            target = dep.get("project_id")
            if not target and dep.get("version_id") and source == "modrinth":
                target = (await modrinth.version(dep["version_id"]))["project_id"]
            if target:
                await add(target, dep.get("version_id"), True)
        done.append(await _fetch(server, kind, info["title"], chosen, dependency, report, source=source))

    await add(project, version_id, False)
    return done[::-1]


def install_file(server: Server, source: Path, kind: str | None = None) -> Content:
    """Copy a local .jar or .zip into the server."""
    if not source.is_file():
        raise CopperError(f"{source} isn't a file.")
    allowed = modrinth.kinds_for(server)
    kind = kind or (allowed[0] if source.suffix == ".jar" else "datapack")
    modrinth._check_kind(server, kind)
    if kind == "resourcepack":
        raise CopperError("A resource pack must be on the web so players can download it. Pick one from Modrinth, or "
                          "put its link in the resource-pack setting.")
    if not zipfile.is_zipfile(source):
        raise CopperError(f"{source.name} isn't a valid .jar or .zip file.")
    item = Content(kind, source.stem, source.name)
    dest = path_of(server, item)
    dest.parent.mkdir(parents=True, exist_ok=True)
    if source.resolve() != dest.resolve():
        shutil.copy2(source, dest)
    server.content = [c for c in server.content if (c.kind, c.filename) != (kind, source.name)] + [item]
    server.save()
    return item


def scan(server: Server) -> list[Content]:
    """Tracked content plus files the user dropped in by hand; forgets files that vanished."""
    server.content = [c for c in server.content if c.kind == "resourcepack" or path_of(server, c).exists()]
    known = {(c.kind, c.filename) for c in server.content}
    for kind in modrinth.kinds_for(server):
        if kind == "resourcepack":
            continue
        where = folder(server, kind)
        for f in sorted(where.iterdir()) if where.is_dir() else []:
            enabled = not f.name.endswith(OFF)
            name = f.name.removesuffix(OFF)
            wanted = name.endswith(".jar") or (kind == "datapack" and (name.endswith(".zip") or (f / "pack.mcmeta").exists()))
            if wanted and (kind, name) not in known:
                server.content.append(Content(kind, Path(name).stem if f.is_file() else name, name, enabled=enabled))
    return sorted(server.content, key=lambda c: (list(KINDS).index(c.kind), c.dependency, c.title.lower()))


def set_enabled(server: Server, item: Content, enabled: bool) -> None:
    if item.enabled == enabled:
        return
    if item.kind == "datapack":
        raise CopperError("Data packs are switched on and off in-game with /datapack. You can remove it here instead.")
    if item.kind == "resourcepack":
        raise CopperError("Remove the resource pack to stop offering it to players.")
    before = path_of(server, item)
    item.enabled = enabled
    try:
        before.replace(path_of(server, item))
    except OSError as e:
        item.enabled = not enabled
        raise CopperError(f"Couldn't rename {item.filename}. Stop the server and try again.") from e
    server.save()


def remove(server: Server, item: Content) -> None:
    if item.kind == "resourcepack":
        _set_pack(server, "", "")
    else:
        target = path_of(server, item)
        try:
            shutil.rmtree(target) if target.is_dir() else target.unlink(missing_ok=True)
        except OSError as e:
            raise CopperError(f"Couldn't delete {item.filename}. Stop the server and try again.") from e
    server.content = [c for c in server.content if c is not item]
    server.save()


def lookup(server: Server, name: str) -> Content:
    items = scan(server)
    wanted = name.lower()
    for match in (
        lambda c: wanted in (c.title.lower(), c.filename.lower(), c.project_id.lower()),
        lambda c: wanted.replace("-", " ") in c.title.lower().replace("-", " "),
    ):
        found = [c for c in items if match(c)]
        if len(found) == 1:
            return found[0]
        if found:
            raise CopperError(f"'{name}' matches several: {', '.join(c.title for c in found)}.")
    raise CopperError(f"Nothing called '{name}' is installed on {server.name}.")


async def update_all(server: Server, report: net.Report = net.silent) -> tuple[list[str], list[str]]:
    """Update everything from Modrinth or CurseForge. Returns (updated, problems)."""
    items = [c for c in scan(server) if c.project_id]
    gate = asyncio.Semaphore(6)

    async def check(item: Content):
        provider = _provider(item.source)
        async with gate:
            try:
                return item, provider.best(await provider.versions(server, item.kind, item.project_id)), None
            except CopperError as e:
                return item, None, str(e)

    report("Checking for updates", 0, 0)
    updated, problems = [], []
    for item, newest, error in await asyncio.gather(*map(check, items)):
        if error:
            problems.append(f"{item.title}: {error}")
        elif not newest:
            problems.append(f"{item.title}: no version for {server.mc_version}")
        elif newest["id"] != item.version_id and newest["date_published"] > item.published:
            try:
                done = await install(server, item.kind, item.project_id, version_id=newest["id"], report=report, source=item.source)
                done[0].dependency = item.dependency
                server.save()
                updated.append(f"{item.title} {item.version} → {newest['version_number']}")
            except CopperError as e:
                problems.append(f"{item.title}: {e}")
    return updated, problems
