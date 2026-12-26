"""Search CurseForge and pick compatible files (requires a CurseForge API key)."""

from __future__ import annotations

import json
import os

from . import CopperError, loaders, modrinth, net, paths
from .models import KINDS, Server
from .modrinth import Hit

API = "https://api.curseforge.com/v1"
KEY_URL = "https://console.curseforge.com/"
GAME_ID = 432  # Minecraft
CLASS_IDS = {"mod": 6, "plugin": 5, "datapack": 6945, "resourcepack": 12}
LOADER_IDS = {"forge": 1, "fabric": 4, "quilt": 5, "neoforge": 6}
SORT_FIELDS = {"relevance": 1, "downloads": 6, "updated": 3, "newest": 11}
RELEASE_TYPES = {1: "release", 2: "beta", 3: "alpha"}
HASH_ALGOS = {1: "sha1", 2: "md5"}


def api_key() -> str:
    """Return CURSEFORGE_API_KEY env var or the saved key from config.json."""
    env = os.environ.get("CURSEFORGE_API_KEY", "").strip()
    if env:
        return env
    try:
        data = json.loads(paths.config().read_text(encoding="utf-8"))
        return str(data.get("curseforge_api_key", "")).strip()
    except (OSError, ValueError, AttributeError):
        return ""


def save_api_key(key: str) -> None:
    """Persist (or clear) the CurseForge API key in ~/.copper/config.json."""
    cfg_path = paths.config()
    cfg_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        data = json.loads(cfg_path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            data = {}
    except (OSError, ValueError):
        data = {}
    key = key.strip()
    if key:
        data["curseforge_api_key"] = key
    else:
        data.pop("curseforge_api_key", None)
    tmp = cfg_path.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
    os.replace(tmp, cfg_path)


def _headers() -> dict[str, str]:
    key = api_key()
    if not key:
        raise CopperError(
            f"CurseForge requires a free API key ({KEY_URL}). Click 'API key' below or set CURSEFORGE_API_KEY."
        )
    return {"x-api-key": key}


def _loader_id(server: Server, kind: str) -> int | None:
    if kind != "mod":
        return None
    for name in loaders.get(server.loader).modrinth:
        if name in LOADER_IDS:
            return LOADER_IDS[name]
    return None


def _normalize_file(mod_id: str, f: dict, project_url: str = "") -> dict:
    """Convert a CurseForge file object into Modrinth's version dict shape."""
    hashes: dict[str, str] = {}
    for h in f.get("hashes") or []:
        algo = HASH_ALGOS.get(h.get("algo"))
        if algo and h.get("value"):
            hashes[algo] = h["value"]
    url = f.get("downloadUrl") or ""
    deps = [
        {"project_id": str(d["modId"]), "dependency_type": "required"}
        for d in (f.get("dependencies") or [])
        if d.get("relationType") == 3 and d.get("modId")
    ]
    return {
        "id": str(f["id"]),
        "project_id": str(mod_id),
        "version_number": f.get("displayName") or f.get("fileName") or str(f["id"]),
        "version_type": RELEASE_TYPES.get(f.get("releaseType", 1), "release"),
        "date_published": f.get("fileDate") or "",
        "files": [{"filename": f.get("fileName") or "", "url": url, "hashes": hashes, "primary": True}],
        "dependencies": deps,
        "project_url": project_url,
    }


async def search(server: Server, kind: str, query: str = "", sort: str = "relevance", limit: int = 30) -> list[Hit]:
    modrinth._check_kind(server, kind)
    params: dict[str, str | int] = {
        "gameId": GAME_ID,
        "classId": CLASS_IDS[kind],
        "gameVersion": server.mc_version,
        "sortField": SORT_FIELDS.get(sort, 1),
        "sortOrder": "desc",
        "pageSize": limit,
    }
    if query:
        params["searchFilter"] = query
    elif sort == "relevance":
        params["sortField"] = SORT_FIELDS["downloads"]
    if (loader_id := _loader_id(server, kind)) is not None:
        params["modLoaderType"] = loader_id
    data = await net.get_json(f"{API}/mods/search", params, headers=_headers())
    hits: list[Hit] = []
    for h in data.get("data") or []:
        authors = h.get("authors") or []
        author = authors[0].get("name", "unknown") if authors else "unknown"
        hits.append(
            Hit(
                str(h["id"]),
                h.get("slug") or str(h["id"]),
                h.get("name") or str(h["id"]),
                h.get("summary") or "",
                author,
                int(h.get("downloadCount") or 0),
            )
        )
    return hits


async def project(mod_id: str) -> dict:
    data = await net.get_json(f"{API}/mods/{mod_id}", headers=_headers())
    raw = data.get("data") or {}
    if not raw:
        raise CopperError(f"CurseForge has no project with id '{mod_id}'.")
    url = (raw.get("links") or {}).get("websiteUrl") or f"https://www.curseforge.com/minecraft/mc-mods/{raw.get('slug', mod_id)}"
    return {"id": str(raw["id"]), "title": raw.get("name") or str(mod_id), "slug": raw.get("slug") or str(mod_id), "url": url}


async def versions(server: Server, kind: str, mod_id: str) -> list[dict]:
    """Compatible files, newest first, normalized to Modrinth's version shape."""
    params: dict[str, str | int] = {"gameVersion": server.mc_version, "pageSize": 50}
    if (loader_id := _loader_id(server, kind)) is not None:
        params["modLoaderType"] = loader_id
    data = await net.get_json(f"{API}/mods/{mod_id}/files", params, headers=_headers())
    files = data.get("data") or []
    return sorted(
        (_normalize_file(mod_id, f) for f in files if f.get("fileName")),
        key=lambda v: v["date_published"],
        reverse=True,
    )


async def version(mod_id: str, file_id: str) -> dict:
    data = await net.get_json(f"{API}/mods/{mod_id}/files/{file_id}", headers=_headers())
    return _normalize_file(mod_id, data["data"])


def best(candidates: list[dict]) -> dict | None:
    """Newest full release, else the newest anything."""
    return modrinth.best(candidates)


def primary_file(v: dict) -> dict:
    file = modrinth.primary_file(v)
    if not file.get("url"):
        where = f" Download it manually from {v['project_url']}." if v.get("project_url") else ""
        raise CopperError(f"This CurseForge author disabled direct third-party downloads.{where}")
    return file
