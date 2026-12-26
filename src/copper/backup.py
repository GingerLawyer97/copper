"""Zip and restore worlds."""

from __future__ import annotations

import asyncio
import os
import shutil
import tempfile
import time
import zipfile
from dataclasses import dataclass
from pathlib import Path

from . import CopperError, paths, process
from .models import Server
from .net import Report, silent


@dataclass
class Backup:
    path: Path
    created: float
    size: int

    @property
    def name(self) -> str:
        return self.path.stem


def list_backups(server: Server) -> list[Backup]:
    where = paths.backups(server.slug)
    files = where.glob("*.zip") if where.is_dir() else []
    return sorted((Backup(p, p.stat().st_mtime, p.stat().st_size) for p in files), key=lambda b: b.created, reverse=True)


def _world_dirs(server: Server) -> list[Path]:
    base = server.world  # Paper keeps the Nether and End in sibling folders on older versions
    return [d for d in (base, base.with_name(base.name + "_nether"), base.with_name(base.name + "_the_end")) if d.is_dir()]


def _zip(server: Server, dest: Path, report: Report) -> None:
    files = [f for d in _world_dirs(server) for f in d.rglob("*") if f.is_file() and f.name != "session.lock"]
    part = dest.with_suffix(".part")
    try:
        with zipfile.ZipFile(part, "w", zipfile.ZIP_DEFLATED, compresslevel=3, strict_timestamps=False) as z:
            for i, f in enumerate(files, 1):
                try:
                    z.write(f, f.relative_to(server.dir))
                except FileNotFoundError:
                    continue  # the running server tidied up a temporary file
                if i % 25 == 0 or i == len(files):
                    report("Saving the world", i, len(files))
        os.replace(part, dest)
    finally:
        part.unlink(missing_ok=True)


async def create(server: Server, report: Report = silent, suffix: str = "") -> Backup:
    if not _world_dirs(server):
        raise CopperError(f"{server.name} has no world yet. Start it once to create one.")
    where = paths.backups(server.slug)
    where.mkdir(parents=True, exist_ok=True)
    dest = where / f"{time.strftime('%Y-%m-%d_%H-%M-%S')}{suffix}.zip"
    state = (await process.status(server)).state
    if state in ("starting", "stopping"):
        raise CopperError(f"{server.name} is {state}. Back it up once that finishes.")
    running = state == "running"
    if running:
        # Pause world writes so the copy is consistent.
        report("Pausing world saves", 0, 0)
        tail = process.LogTail(server.log_file)
        tail.read()
        await process.command(server, "save-off")
    try:
        if running:
            await process.command(server, "save-all flush")
            for _ in range(240):
                if any("Saved the game" in line or "Saved the world" in line for line in tail.read()[1]):
                    break
                await asyncio.sleep(0.25)
            else:
                raise CopperError("The server didn't confirm that it saved the world. Stop it and back up again.")
        await asyncio.to_thread(_zip, server, dest, report)
    finally:
        if running:
            try:
                await process.command(server, "save-on")
            except CopperError:
                pass  # it stopped while we were zipping
    return Backup(dest, dest.stat().st_mtime, dest.stat().st_size)


def _swap_in(server: Server, archive: Path) -> None:
    root = server.dir.resolve()
    with tempfile.TemporaryDirectory(dir=server.dir, prefix=".restore-") as tmp:
        staging = Path(tmp) / "new"
        old = Path(tmp) / "old"
        old.mkdir()
        with zipfile.ZipFile(archive) as z:
            if bad := z.testzip():
                raise CopperError(f"That backup is damaged ({bad}).")
            z.extractall(staging)
        if not (staging / server.world.relative_to(root)).is_dir():
            raise CopperError(f"That backup doesn't contain the world '{server.world.name}'.")
        moved: list[tuple[Path, Path]] = []
        try:
            for d in _world_dirs(server):
                os.replace(d, old / d.name)
                moved.append((old / d.name, d))
            for d in _world_dirs_in(staging, server):
                target = server.dir / d.relative_to(staging)
                target.parent.mkdir(parents=True, exist_ok=True)
                os.replace(d, target)
        except OSError:
            for kept, original in moved:
                shutil.rmtree(original, ignore_errors=True)
                os.replace(kept, original)
            raise


def _world_dirs_in(staging: Path, server: Server) -> list[Path]:
    base = staging / server.world.relative_to(server.dir.resolve())
    return [d for d in (base, base.with_name(base.name + "_nether"), base.with_name(base.name + "_the_end")) if d.is_dir()]


async def restore(server: Server, backup: Backup, report: Report = silent) -> None:
    """Swap a backup in, after saving the current world beside it."""
    if (await process.status(server)).alive:
        raise CopperError(f"Stop {server.name} before restoring a backup.")
    if _world_dirs(server):
        await create(server, report, "_before-restore")
    report("Restoring the world", 0, 0)
    await asyncio.to_thread(_swap_in, server, backup.path)


def find(server: Server, name: str) -> Backup:
    backups = list_backups(server)
    if name == "latest" and backups:
        return backups[0]
    if match := next((b for b in backups if b.name == name.removesuffix(".zip")), None):
        return match
    raise CopperError(f"No backup called '{name}'. Run `copper backups` to list them.")
