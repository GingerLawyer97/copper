# copper

Set up and run Minecraft: Java Edition servers on your own computer, from a polished terminal UI.

- **Server software:** Paper, Fabric, NeoForge, Forge, Vanilla, Purpur, Quilt, Folia, on any version each supports
- **Content from Modrinth & CurseForge:** mods, plugins, data packs, and a server resource pack, filtered to what works on your server, with required dependencies, multi-select installs, and release/beta/alpha version selection
- **Live server management:** Console, previous & latest Logs (including `.log.gz`), active Players (op/deop/kick/ban), safe in-app Files browser/editor, Backups, and Settings (Motd, Offline mode, Whitelist manager)
- **Java handled for you:** the right version is downloaded automatically if you don't have it
- **Keeps running** after you close the window, restarts after a crash, offers a **Kill** button while stopping, and backs up the world while people play
- **8 built-in themes** (`copper`, `copper-light`, `amethyst`, `emerald`, `nether`, `cobalt`, `obsidian`, `sandstone`) with a live-preview theme picker

## Install

Needs Python 3.11.4 or newer.

```sh
# From PyPI (once published)
pipx install copper-mc        # or: uv tool install copper-mc

# Directly from GitHub
pipx install git+https://github.com/GingerLawyer97/copper.git
```

To try it from a local clone:

```sh
python3 -m venv .venv
source .venv/bin/activate
pip install -e .
copper
```

## The UI

Run `copper`. Press `n` to create a server, `s` to start it, `a` to add content, and `?` anytime to see every shortcut.

| Key | Does |
|---|---|
| `n` | New server |
| `s` / `r` / `k` | Start or stop / restart / force kill *(while stopping)* |
| `a` | Add mods, plugins and packs (`Space` selects multiple, `v` picks release/beta/alpha versions) |
| `1` – `7` | Console, Logs, Players, Content, Files, Backups, Settings |
| `[` / `]` | Previous / next tab (`l` Logs, `p` Players, `f` Files) |
| `/` | Focus console command input (up and down recall earlier commands) |
| `Ctrl+F` | Filter/search in Console, Logs, Files, or open Content search |
| `b` / `u` / `o` | Back up world / update all content / open server folder |
| `Ctrl+S` | Save settings (or save the open file in the Files editor) |
| `t` | Open theme picker menu with live preview |
| `x` | Dismiss all notifications |
| `Ctrl+P` | Command palette |
| `?` | Show all keyboard shortcuts |
| `Ctrl+Q` | Quit (servers keep running) |

### CurseForge setup

Modrinth works out of the box. To browse and download from CurseForge as well, create a free API key at <https://console.curseforge.com/> and either:
- click **API key** inside the **Add content** (`a`) dialog after switching Source to **CurseForge**, or
- set the `CURSEFORGE_API_KEY` environment variable.

Keys saved through the UI are stored locally in `~/.copper/config.json` with `0600` permissions.

## The command line

Everything has a command too. Server names can be shortened to their first letters.

```sh
copper new "Friends SMP" --software paper --version latest
copper search friends voice chat
copper search friends --source curseforge voice chat
copper add friends simple-voice-chat luckperms
copper add friends --source curseforge 200
copper add friends ./my-plugin.jar
copper start friends --follow
copper cmd friends whitelist add Steve
copper config friends max-players 10
copper backup friends
copper update friends          # update mods and plugins from Modrinth & CurseForge
copper upgrade friends 26.4    # change Minecraft version (backs up first)
copper stop friends
```

`copper --help` lists the rest.

## Letting friends join

- **Same Wi-Fi (LAN):** while the server is running, click **Reveal IP** to uncover your local address (hidden by default so you don't leak it on screenshots or streams). Allow Java through your firewall if asked.
- **Over the internet:** LAN addresses cannot be reached over the internet directly. Use a tunnel service like [Playit.gg](https://playit.gg) (linked directly in the app), or forward your server's port (`25565` TCP by default) on your router. Turn on the whitelist first and leave **Offline mode** off.

## Good to know

- Everything lives in `~/.copper` (set `COPPER_HOME` to move it). `copper path <server>` prints a server's folder.
- In the **Files** tab, only safe text/config files open in the built-in viewer/editor (`server.jar`, binaries, and archives are blocked from launching).
- A server offers players **one** resource pack. Their game downloads it directly from the provider, so there is nothing to host.
- On Modrinth, shaders and other client-only mods are left out of search results.
- The newest Minecraft version often has only early builds of Paper, Purpur or NeoForge. copper says so when it uses one. For a world you care about, the version before is the safer choice.
- Servers stop when the computer sleeps or shuts down. Stop them first to be safe.

## Development

```sh
pip install -e ".[dev]"
pytest          # needs a JDK (javac and jar), version 21; runs offline against stand-ins
```

`supervisor.py` is the background process that owns each running server. The UI and the commands both talk to it through `process.py`.
