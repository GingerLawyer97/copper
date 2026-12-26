"""The on-disk description of a server (servers/<slug>/copper.json)."""

from __future__ import annotations

import json
import os
import re
import shutil
import time
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

from . import CopperError, paths
from .properties import Properties

KINDS = {"mod": "Mod", "plugin": "Plugin", "datapack": "Data pack", "resourcepack": "Resource pack"}


def _known(cls, data: dict) -> dict:
    names = {f.name for f in fields(cls)}
    return {k: v for k, v in data.items() if k in names}


@dataclass
class Content:
    """One installed mod, plugin or pack."""

    kind: str
    title: str
    filename: str
    project_id: str = ""  # empty for local files
    version_id: str = ""
    version: str = ""
    published: str = ""
    dependency: bool = False
    enabled: bool = True
    source: str = "modrinth"


@dataclass
class Server:
    name: str
    slug: str
    loader: str
    mc_version: str
    build: str = ""
    java_major: int = 21
    memory_mb: int = 4096
    jvm_args: str = ""
    auto_restart: bool = True
    launch: list[str] = field(default_factory=lambda: ["-jar", "server.jar"])
    created: float = field(default_factory=time.time)
    content: list[Content] = field(default_factory=list)

    @property
    def dir(self) -> Path:
        return paths.servers() / self.slug

    @property
    def state_dir(self) -> Path:
        return self.dir / ".copper"

    @property
    def log_file(self) -> Path:
        return self.state_dir / "console.log"

    @property
    def properties(self) -> Properties:
        return Properties.load(self.dir / "server.properties")

    @property
    def port(self) -> int:
        try:
            return int(self.properties.get("server-port", "25565"))
        except ValueError:
            return 25565

    @property
    def world(self) -> Path:
        name = self.properties.get("level-name", "world") or "world"
        world = (self.dir / name).resolve()
        if world == self.dir.resolve() or not world.is_relative_to(self.dir.resolve()):
            raise CopperError(f"level-name '{name}' points outside the server folder. Fix it in server.properties.")
        return world

    def save(self) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        target = self.dir / "copper.json"
        tmp = target.with_suffix(".tmp")
        tmp.write_text(json.dumps(asdict(self), indent=2), encoding="utf-8")
        os.replace(tmp, target)

    @classmethod
    def load(cls, directory: Path) -> Server:
        data = json.loads((directory / "copper.json").read_text(encoding="utf-8"))
        content = [Content(**_known(Content, c)) for c in data.pop("content", [])]
        server = cls(**_known(cls, data), content=content)
        server.slug = directory.name  # the folder is the source of truth
        return server


def all_servers() -> list[Server]:
    found = []
    if paths.servers().is_dir():
        for directory in paths.servers().iterdir():
            try:
                found.append(Server.load(directory))
            except (OSError, ValueError, TypeError, AttributeError):
                continue
    return sorted(found, key=lambda s: s.name.lower())


def find(name: str) -> Server:
    servers = all_servers()
    wanted = name.lower()
    for s in servers:
        if wanted in (s.name.lower(), s.slug):
            return s
    close = [s for s in servers if s.slug.startswith(wanted) or s.name.lower().startswith(wanted)]
    if len(close) == 1:
        return close[0]
    if close:
        raise CopperError(f"'{name}' matches several servers: {', '.join(s.name for s in close)}.")
    raise CopperError(f"No server called '{name}'. Run `copper list` to see yours.")


def slugify(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:40].strip("-")
    if not slug:
        raise CopperError("The name needs at least one letter or number (a–z, 0–9).")
    if re.fullmatch(r"con|prn|aux|nul|com\d|lpt\d", slug):
        slug += "-server"  # reserved on Windows
    return slug


def check_new_name(name: str) -> str:
    """Return the slug for a new server, or explain why the name won't do."""
    slug = slugify(name)
    if (paths.servers() / slug).exists():
        raise CopperError(f"There is already a server using the folder '{slug}'. Pick another name.")
    return slug


def free_port(start: int = 25565) -> int:
    used = {s.port for s in all_servers()}
    while start in used:
        start += 1
    return start


def delete(server: Server) -> None:
    """Remove the server folder. Backups live elsewhere and are kept."""
    shutil.rmtree(server.dir)
