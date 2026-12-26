import asyncio
import json
import os
import zipfile

import pytest

import fakes
from copper import CopperError, backup, content, loaders, models, modrinth, process, setup
from copper.properties import Properties
from copper.supervisor import JOINED, READY


async def make(name="Survival", loader="paper", version="26.3", port="25871"):
    return await setup.create(name, loader, version, accept_eula=True, memory_mb=512, properties={"server-port": port})


async def until(check, timeout=15):
    for _ in range(int(timeout / 0.1)):
        if await check():
            return
        await asyncio.sleep(0.1)
    raise AssertionError("timed out")


async def running(server):
    await process.start(server)

    async def up():
        return (await process.status(server)).state == "running"

    await until(up)


def test_neoforge_versions_map_to_game_versions():
    f = loaders.neoforge_game_version
    assert [f(v) for v in ("21.1.90", "21.0.5-beta", "20.2.86", "26.4.0.34-beta", "26.4.1.5-beta", "26.3.0.119")] == [
        "1.21.1", "1.21", "1.20.2", "26.4", "26.4.1", "26.3"]


async def test_version_lists():
    assert [v.id for v in await loaders.get("paper").versions()][:3] == ["26.4", "26.4-rc-1", "26.3"]
    assert (await loaders._neoforge_builds())["26.3"] == "26.3.0.119"  # stable beats a newer beta
    assert await loaders._forge_builds() == {"1.20.1": "47.4.0", "26.4": "67.0.8"}
    for loader in loaders.LOADERS.values():
        if loader.id != "quilt":
            assert any(v.stable for v in await loader.versions()), loader.id


@pytest.mark.parametrize("loader", ["paper", "folia", "purpur", "vanilla", "fabric"])
async def test_create(loader):
    s = await make(loader=loader)
    assert (s.dir / "server.jar").read_bytes() == fakes.server_jar()
    assert process.eula_accepted(s)
    assert models.find("surv").loader == loader


async def test_create_failure_leaves_nothing_behind():
    with pytest.raises(CopperError):
        await make(version="9.9.9")
    assert models.all_servers() == [] and not list(models.paths.servers().iterdir())
    with pytest.raises(CopperError, match="EULA"):
        await setup.create("x", "paper", "26.3", accept_eula=False)


def test_forge_launch_layouts(tmp_path):
    args = tmp_path / "libraries/net/minecraftforge/forge/1.20.1-47.4.0"
    (tmp_path / "forge-1.12.2-14.23.5.2859.jar").touch()
    assert loaders.forge_launch(tmp_path, "minecraftforge/forge/1.12.2-14.23.5.2859") == ["-jar", "forge-1.12.2-14.23.5.2859.jar"]
    args.mkdir(parents=True)
    (args / ("win_args.txt" if os.name == "nt" else "unix_args.txt")).touch()
    assert loaders.forge_launch(tmp_path, "minecraftforge/forge/1.20.1-47.4.0")[0].startswith("@libraries/net/minecraftforge")


def test_properties_round_trip(tmp_path):
    f = tmp_path / "server.properties"
    f.write_text("#Minecraft\nmotd=\\u00a7aHi\nlevel-type=minecraft\\:normal\nempty=\n")
    p = Properties.load(f)
    assert (p.get("motd"), p.get("level-type"), p.get("empty")) == ("§aHi", "minecraft:normal", "")
    for value in ("a=b: c\\d", " lead", "ünï 🐑", "https://x/y.zip"):
        p.set("motd", value)
        p.save()
        assert Properties.load(f).get("motd") == value
    assert f.read_text().startswith("#Minecraft\n")


def test_log_parsing():
    assert JOINED.match("[12:00:00] [Server thread/INFO]: Steve joined the game")[1] == "Steve"
    assert JOINED.match("[12:00:00 INFO]: Steve joined the game")
    assert JOINED.match("[26Dec2026 12:00:00.123] [Server thread/INFO] [minecraft/MinecraftServer]: Alex joined the game")
    assert not JOINED.match("[12:00:00] [Server thread/INFO]: <Alex> Steve joined the game")
    assert READY.match('[12:00:00 INFO]: Done (12.345s)! For help, type "help"')


async def test_world_cannot_escape_the_server():
    s = await make()
    for bad in ("../../..", ".", "/tmp"):
        p = s.properties
        p.set("level-name", bad)
        p.save()
        with pytest.raises(CopperError):
            _ = s.world


async def test_content_lifecycle(tmp_path):
    s = await make(loader="fabric")
    titles = [h.title for h in await modrinth.search(s, "mod")]
    assert "Lithium" in titles and "Sodium" not in titles  # client-only mods are hidden
    added = await content.install(s, "mod", "simple-voice-chat")
    assert [c.title for c in added] == ["Simple Voice Chat", "Fabric API"]
    assert added[1].dependency and (s.dir / "mods/fabric-api-1.0.jar").exists()

    fakes.bump["n"] = 2
    updated, problems = await content.update_all(s)
    assert len(updated) == 2 and not problems
    assert sorted(p.name for p in (s.dir / "mods").iterdir()) == ["fabric-api-2.0.jar", "simple-voice-chat-2.0.jar"]
    assert content.lookup(s, "fabric api").dependency

    voice = content.lookup(s, "voice")
    content.set_enabled(s, voice, False)
    assert (s.dir / "mods/simple-voice-chat-2.0.jar.disabled").exists()
    assert not content.lookup(models.find("survival"), "voice").enabled
    content.remove(s, voice)
    assert not (s.dir / "mods/simple-voice-chat-2.0.jar.disabled").exists()

    local = tmp_path / "mine.jar"
    with zipfile.ZipFile(local, "w") as z:
        z.writestr("a", "b")
    assert content.install_file(s, local).kind == "mod"
    (s.dir / "mods/dropped.jar").touch()
    assert "dropped" in [c.title for c in content.scan(s)]
    with pytest.raises(CopperError, match="don't load plugins"):
        await content.install(s, "plugin", "luckperms")


async def test_packs():
    s = await make(loader="vanilla")
    await content.install(s, "datapack", "terralith")
    assert list((s.world / "datapacks").iterdir())
    [pack] = await content.install(s, "resourcepack", "faithful-32x")
    assert s.properties.get("resource-pack").startswith("https://cdn.modrinth.com/")
    assert len(s.properties.get("resource-pack-sha1")) == 40
    content.remove(s, pack)
    assert s.properties.get("resource-pack") == ""


async def test_damaged_download(monkeypatch):
    s = await make()
    monkeypatch.setattr(fakes, "FILE", b"tampered")
    version = fakes._version("aLucPrms", 1, ["paper"])
    version["files"][0]["hashes"]["sha512"] = "0" * 128
    with pytest.raises(CopperError, match="damaged"):
        await content._fetch(s, "plugin", "LuckPerms", version, False, lambda *a: None)
    assert not list((s.dir / "plugins").iterdir())


async def test_run_players_backup_restore():
    s = await make()
    await running(s)
    with pytest.raises(CopperError, match="already"):
        await process.start(s)
    await process.command(s, "raw Steve joined the game")
    await process.command(s, "raw <Bob> Alex joined the game")

    async def joined():
        return (await process.status(s)).players == ["Steve"]

    await until(joined)
    made = await backup.create(s)
    assert zipfile.ZipFile(made.path).namelist() == ["world/region/r.0.0.mca"]
    log = s.log_file.read_text()
    assert log.index("save-off") < log.index("Saved the game")
    with pytest.raises(CopperError, match="Stop"):
        await backup.restore(s, made)
    await process.stop(s)
    await process.wait_stopped(s)
    assert (await process.status(s)).state == "stopped"
    assert "save-on" in s.log_file.read_text()

    region = s.world / "region/r.0.0.mca"
    region.write_text("griefed")
    await backup.restore(s, made)
    assert region.read_text() == "original"
    assert len(backup.list_backups(s)) == 2  # the griefed world was kept too


async def test_crash_retries_then_gives_up():
    s = await make(port="25872")
    (s.dir / "crash").touch()
    await process.start(s)

    async def down():
        return (await process.status(s)).state == "crashed"

    await until(down, 30)
    assert s.log_file.read_text().count("The server crashed") == 3


async def test_lost_supervisor_is_noticed_and_recoverable():
    import psutil

    s = await make(port="25873")
    await running(s)
    run = json.loads((s.state_dir / "run.json").read_text())
    sup = psutil.Process(run["pid"])
    java = psutil.Process(run["java_pid"])
    java.suspend()  # so it can't notice its input closing
    sup.kill()

    async def noticed():
        return (await process.status(s)).state == "detached"

    await until(noticed)
    with pytest.raises(CopperError, match="still running"):
        await process.start(s)
    await process.stop(s)
    java.resume()

    async def gone():
        return not (await process.status(s)).alive

    await until(gone)


async def test_upgrade_and_downgrade():
    s = await make(version="26.2")
    await setup.change_version(s, "26.3")
    assert models.find("survival").mc_version == "26.3"
    with pytest.raises(CopperError, match="older"):
        await setup.change_version(s, "26.2")


def test_cli(capsys):
    from typer.testing import CliRunner

    from copper.cli import app

    run = lambda *a: CliRunner().invoke(app, list(a), catch_exceptions=False)  # noqa: E731
    assert "No servers yet" in run("list").output
    r = run("new", "My World", "-s", "paper", "-v", "latest", "--accept-eula")
    assert r.exit_code == 0 and "Created My World" in r.output
    assert "luckperms" in run("search", "my", "permissions").output
    assert "Added LuckPerms" in run("add", "my", "luckperms").output
    assert "LuckPerms" in run("installed", "my").output
    run("config", "my", "max-players", "7")
    assert models.find("my").properties.get("max-players") == "7"
    assert "LuckPerms is off" in run("toggle", "my", "luck").output
    assert run("delete", "my", "--yes").exit_code == 0
    assert "No servers yet" in run("list").output
