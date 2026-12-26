"""An offline stand-in for Mojang, PaperMC, Fabric, NeoForge, Forge, Purpur, Quilt and Modrinth."""

import hashlib
import json
import subprocess
import tempfile
from functools import cache
from pathlib import Path

import httpx


@cache
def server_jar() -> bytes:
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(__file__).with_name("FakeServer.java")
        subprocess.run(["javac", "-d", tmp, str(src)], check=True, capture_output=True)
        subprocess.run(["jar", "cfe", f"{tmp}/s.jar", "FakeServer", "-C", tmp, "FakeServer.class"], check=True, capture_output=True)
        return Path(tmp, "s.jar").read_bytes()


# id: (title, description, author, downloads, type, loaders, required deps, environment)
PROJECTS = {
    "aLucPrms": ("LuckPerms", "A permissions plugin for Minecraft servers", "Luck", 41_200_000, "mod", ["paper", "fabric", "neoforge"], [], "server_only"),
    "bEssntls": ("EssentialsX", "The essential plugin suite: homes, warps, kits and more", "EssentialsX", 9_830_000, "mod", ["paper", "spigot"], [], "server_only"),
    "cChunky0": ("Chunky", "Pre-generates chunks, quickly, efficiently, and safely", "pop4959", 18_400_000, "mod", ["paper", "fabric", "neoforge"], [], "server_only"),
    "dVoiceCh": ("Simple Voice Chat", "A working voice chat in Minecraft!", "henkelmax", 62_900_000, "mod", ["paper", "fabric", "neoforge"], ["pFabApi0"], "client_or_server_prefers_both"),
    "eBlueMap": ("BlueMap", "A 3D web map of your worlds that you can open in any browser", "Blue", 3_410_000, "mod", ["paper", "fabric"], [], "server_only"),
    "fLithium": ("Lithium", "No-compromises game logic optimization mod", "jellysquid3", 88_100_000, "mod", ["fabric", "neoforge"], [], "server_only_client_optional"),
    "gSodium0": ("Sodium", "The fastest rendering optimization mod", "jellysquid3", 141_000_000, "mod", ["fabric", "neoforge"], [], "client_only"),
    "pFabApi0": ("Fabric API", "Essential hooks for modding with Fabric", "modmuss50", 160_000_000, "mod", ["fabric"], [], "client_and_server"),
    "hTerrali": ("Terralith", "Explore almost 100 new biomes built from vanilla blocks", "Starmute", 38_700_000, "mod", ["datapack", "fabric", "neoforge"], [], "server_only"),
    "iFaithfu": ("Faithful 32x", "Double the resolution, same familiar look", "FaithfulTeam", 21_300_000, "resourcepack", ["minecraft"], [], "client_only"),
}
VERSIONS = ["26.4", "26.3", "26.2", "26.1.2", "1.21.11", "1.21.8", "1.21.1", "1.20.1"]
FILE = b"PK\x05\x06" + b"\0" * 18  # a valid, empty zip
bump = {"n": 1}  # raise to publish a newer version of everything


def _slug(pid):
    return PROJECTS[pid][0].lower().replace(" ", "-")


def _find(key):
    return next((p for p in PROJECTS if key in (p, _slug(p))), None)


def _version(pid, n, loaders):
    name = f"{_slug(pid)}-{n}.0.jar"
    return {
        "id": f"{pid}-v{n}", "project_id": pid, "version_number": f"{n}.0", "name": f"{n}.0", "version_type": "release",
        "date_published": f"2026-10-{n:02}T00:00:00Z", "loaders": loaders, "game_versions": VERSIONS,
        "dependencies": [{"project_id": d, "version_id": None, "dependency_type": "required"} for d in PROJECTS[pid][6] if "fabric" in loaders],
        "files": [{"url": f"https://cdn.modrinth.com/{name}", "filename": name, "primary": True, "size": len(FILE),
                   "hashes": {"sha1": hashlib.sha1(FILE).hexdigest(), "sha512": hashlib.sha512(FILE).hexdigest()}}],
    }


def handle(request: httpx.Request) -> httpx.Response:
    url, path, q = request.url, request.url.path, request.url.params
    ok = lambda data: httpx.Response(200, json=data)  # noqa: E731
    jar = server_jar()
    match url.host:
        case "piston-meta.mojang.com":
            if path.endswith("manifest_v2.json"):
                snaps = [{"id": "26.4.1-rc-1", "type": "snapshot", "url": "https://piston-meta.mojang.com/v/26.4.1-rc-1", "releaseTime": "2026-12-10"}]
                return ok({"versions": snaps + [{"id": v, "type": "release", "url": f"https://piston-meta.mojang.com/v/{v}", "releaseTime": "2026-01-01"} for v in VERSIONS]})
            return ok({"javaVersion": {"majorVersion": 21}, "downloads": {"server": {"url": "https://dl/server.jar", "sha1": hashlib.sha1(jar).hexdigest()}}})
        case "fill.papermc.io":
            if path.endswith("/builds"):
                channel = "ALPHA" if "26.4" in path else "STABLE"
                return ok([{"id": n, "channel": channel, "downloads": {"server:default": {"url": "https://dl/paper.jar", "checksums": {"sha256": hashlib.sha256(jar).hexdigest()}}}} for n in (88, 87)])
            return ok({"versions": {"26.4": ["26.4", "26.4-rc-1"], "26.3": ["26.3"], "26.2": ["26.2"], "26.1": ["26.1.2"], "1.21": ["1.21.11", "1.21.8", "1.21.1"], "1.20": ["1.20.1"]}})
        case "meta.fabricmc.net":
            if path.endswith("/jar"):
                return httpx.Response(200, content=jar)
            if path.endswith("/game"):
                return ok([{"version": v, "stable": True} for v in VERSIONS])
            if "/loader/" in path:
                return ok([{"loader": {"version": "0.19.0", "stable": False}}, {"loader": {"version": "0.18.4", "stable": True}}])
            return ok([{"version": "2.0.1", "stable": True, "url": "x"}])
        case "maven.neoforged.net":
            return ok({"versions": ["20.2.86", "21.0.5-beta", "21.0.167", "21.1.90", "26.1.0.0-alpha.1+snapshot-1", "26.3.0.119", "26.3.0.120-beta", "26.4.0.34-beta", "26.4.1.5-beta"]})
        case "files.minecraftforge.net":
            return ok({"promos": {"1.7.10-latest": "10.1", "1.20.1-latest": "47.4.9", "1.20.1-recommended": "47.4.0", "26.4-latest": "67.0.8"}})
        case "api.purpurmc.org":
            if path.endswith("/latest"):
                return ok({"build": "2669", "md5": hashlib.md5(jar).hexdigest(), "metadata": {"type": "experimental"}})
            return httpx.Response(200, content=jar) if path.endswith("/download") else ok({"versions": VERSIONS[::-1]})
        case "dl":
            return httpx.Response(200, content=jar)
        case "cdn.modrinth.com":
            return httpx.Response(200, content=FILE)
        case "api.modrinth.com":
            if path == "/v2/search":
                hits = []
                facets = json.loads(q["facets"])
                for pid, (title, desc, author, dl, kind, lds, _, env) in PROJECTS.items():
                    tags = {f"project_type:{kind}", *(f"categories:{x}" for x in lds), *(f"versions:{v}" for v in VERSIONS)}
                    if all(tags & set(group) for group in facets) and q["query"].lower() in f"{title} {desc}".lower():
                        hits.append({"project_id": pid, "slug": _slug(pid), "title": title, "description": desc, "author": author, "downloads": dl, "environment": [env]})
                hits.sort(key=lambda h: -h["downloads"])
                return ok({"hits": hits[: int(q["limit"])], "total_hits": len(hits)})
            parts = path.split("/")
            pid = _find(parts[3]) if parts[2] == "project" else None
            if pid and parts[-1] == "version":
                wanted = set(json.loads(q["loaders"])) & set(PROJECTS[pid][5])
                return ok([_version(pid, n, sorted(wanted)) for n in range(1, bump["n"] + 1)] if wanted else [])
            if pid:
                return ok({"id": pid, "slug": _slug(pid), "title": PROJECTS[pid][0]})
    return httpx.Response(404, json={})
