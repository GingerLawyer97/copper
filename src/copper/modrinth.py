"""Search Modrinth and pick compatible files."""

from __future__ import annotations

import json
from dataclasses import dataclass
from urllib.parse import quote

from . import CopperError, loaders, net
from .models import KINDS, Server

API = "https://api.modrinth.com/v2"
SORTS = {"relevance": "Best match", "downloads": "Most downloaded", "updated": "Recently updated", "newest": "Newest"}
CLIENT_ONLY = {"client_only", "singleplayer_only"}


@dataclass
class Hit:
    id: str
    slug: str
    title: str
    description: str
    author: str
    downloads: int


def kinds_for(server: Server) -> list[str]:
    """What this server can take, most relevant first."""
    own = loaders.get(server.loader).content
    return ([own] if own else []) + ["datapack", "resourcepack"]


def _check_kind(server: Server, kind: str) -> None:
    if kind not in kinds_for(server):
        name = loaders.get(server.loader).name
        allowed = ", ".join(KINDS[k].lower() + "s" for k in kinds_for(server))
        raise CopperError(f"{name} servers don't load {KINDS.get(kind, kind).lower()}s. This one takes {allowed}.")


def loader_names(server: Server, kind: str) -> list[str]:
    if kind == "datapack":
        return ["datapack"]
    if kind == "resourcepack":
        return ["minecraft"]
    return list(loaders.get(server.loader).modrinth)


def _runs_on_server(hit: dict) -> bool:
    env = hit.get("environment")
    if env:
        return not set([env] if isinstance(env, str) else env) <= CLIENT_ONLY
    return hit.get("server_side") != "unsupported"  # older field, being retired


async def search(server: Server, kind: str, query: str = "", sort: str = "relevance", limit: int = 30) -> list[Hit]:
    _check_kind(server, kind)
    facets = [[f"versions:{server.mc_version}"]]
    if kind == "resourcepack":
        facets.append(["project_type:resourcepack"])
    else:
        facets.append([f"categories:{name}" for name in loader_names(server, kind)])
        if kind == "mod":
            facets.append(["project_type:mod"])  # modpacks share the loader categories
    if not query and sort == "relevance":
        sort = "downloads"
    data = await net.get_json(
        f"{API}/search", {"query": query, "facets": json.dumps(facets), "index": sort, "limit": limit}
    )
    return [
        Hit(h["project_id"], h["slug"], h["title"], h["description"], h["author"], h["downloads"])
        for h in data["hits"]
        if kind == "resourcepack" or _runs_on_server(h)
    ]


async def project(id_or_slug: str) -> dict:
    try:
        return await net.get_json(f"{API}/project/{quote(id_or_slug, safe='')}")
    except CopperError as e:
        if "404" in str(e):
            raise CopperError(f"Modrinth has no project called '{id_or_slug}'. Try `copper search`.") from e
        raise


async def versions(server: Server, kind: str, project_id: str) -> list[dict]:
    """Compatible versions, newest first."""
    found = await net.get_json(
        f"{API}/project/{quote(project_id, safe='')}/version",
        {
            "loaders": json.dumps(loader_names(server, kind)),
            "game_versions": json.dumps([server.mc_version]),
            "include_changelog": "false",
        },
    )
    return sorted((v for v in found if v.get("files")), key=lambda v: v["date_published"], reverse=True)


def best(candidates: list[dict]) -> dict | None:
    """Newest full release, else the newest anything."""
    return next((v for v in candidates if v["version_type"] == "release"), candidates[0] if candidates else None)


async def version(version_id: str) -> dict:
    return await net.get_json(f"{API}/version/{quote(version_id, safe='')}")


def primary_file(v: dict) -> dict:
    return next((f for f in v["files"] if f.get("primary")), v["files"][0])
