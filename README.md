# copper

[![PyPI](https://img.shields.io/pypi/v/copper-mc)](https://pypi.org/project/copper-mc/)
[![License: GPL v3](https://img.shields.io/badge/License-GPLv3-blue.svg)](LICENSE)
[![CI](https://github.com/GingerLawyer97/copper/actions/workflows/ci.yml/badge.svg)](https://github.com/GingerLawyer97/copper/actions/workflows/ci.yml)
[![Discord](https://img.shields.io/badge/Discord-Join%20Server-5865F2?logo=discord&logoColor=white)](https://discord.gg/9BUcXMB5nF)

Set up and run Minecraft: Java Edition servers on your own computer, from a polished terminal UI.

## Screenshots

| Live server console | New server wizard |
| :---: | :---: |
| ![copper console](docs/screenshots/console.svg) | ![new server wizard](docs/screenshots/wizard.svg) |

| Browse Modrinth & CurseForge (multi-select) | Theme picker (`t`, live preview) |
| :---: | :---: |
| ![browse content](docs/screenshots/browse.svg) | ![theme picker](docs/screenshots/themes.svg) |

## Features

- **Server software:** Paper, Fabric, NeoForge, Forge, Vanilla, Purpur, Quilt, and Folia, on any version each supports
- **Modrinth & CurseForge content:** mods, plugins, data packs, and a server resource pack, filtered to what works on your server, with required dependencies, multi-select batch installs, and a **release / beta / alpha** version picker
- **7 server tabs** with top action bars (clear of notifications):
  1. **Console** — live output, command history, and inline search (`Ctrl+F`)
  2. **Logs** — browse `latest.log` and previous `.log` / `.log.gz` logs with search
  3. **Players** — live active player list with **op / deop / kick / ban**, auto-refresh, and manual **Refresh**
  4. **Content** — toggle, remove, update all, and browse Modrinth or CurseForge
  5. **Files** — auto-refreshing server file browser with safe built-in viewer/editor (`Ctrl+S` to save; binaries like `server.jar` are blocked from launching)
  6. **Backups** — back up while running, restore (auto-backs up current world first), and delete
  7. **Settings** — Memory, **Motd**, **Offline mode**, auto-restart, **Whitelist** manager (add player names inline when enabled), and advanced properties
- **Java handled for you:** the right version is downloaded automatically if you don't have it
- **Background supervisor:** servers keep running after you quit, auto-restart after crashes, and expose a **Kill** button while stopping if a shutdown hangs
- **Privacy & internet play:** local IP stays hidden behind a **Reveal IP** spoiler with a warning, alongside a clickable **Playit.gg** button for letting friends over the internet join
- **Polished TUI:** rounded box-drawing borders, flat buttons, closable toast notifications (`x`), **8 built-in themes** (`copper`, `copper-light`, `amethyst`, `emerald`, `nether`, `cobalt`, `obsidian`, `sandstone`) with a live-preview theme picker (`t`), context-aware search (`Ctrl+F`), and a `?` shortcuts guide

## Install

Requires **Python 3.11.4** or newer.

```sh
# From PyPI (recommended)
pipx install copper-mc
# or:
uv tool install copper-mc

# Upgrade later
pipx upgrade copper-mc
```

You can also install directly from GitHub:

```sh
pipx install git+https://github.com/GingerLawyer97/copper.git
```

Or download the wheel / sdist from [GitHub Releases](https://github.com/GingerLawyer97/copper/releases/latest).

To run from a local clone:

```sh
python3 -m venv .venv
source .venv/bin/activate
pip install -e .
copper
```

## Using the UI

Run `copper` (current version: `v0.1.0`, shown at the top left). Press `n` to create a server, `s` to start it, `a` to add content, and `?` anytime to view every shortcut.

| Key | Does |
|---|---|
| `n` | New server (single-click a loader to preview its description; `Enter` / double-click / **Next** advances) |
| `s` / `r` / `k` | Start or stop / restart / force kill *(while stopping or detached)* |
| `a` | Add mods, plugins, or packs (`Space` or **Select** for multi-select, `v` or **Versions** for release/beta/alpha) |
| `1` – `7` | Console, Logs, Players, Content, Files, Backups, Settings |
| `[` / `]` | Previous / next tab (`l` Logs, `p` Players, `f` Files) |
| `/` | Focus console command input (up and down recall earlier commands) |
| `Ctrl+F` | Filter/search in Console, Logs, or Files; open search in Content |
| `b` / `u` / `o` | Back up world / update all content / open server folder |
| `Ctrl+S` | Save settings (or save the open file in the Files editor) |
| `t` | Open theme picker menu with live preview |
| `x` | Dismiss all notifications |
| `Ctrl+P` | Command palette |
| `?` | Show keyboard shortcuts guide |
| `Ctrl+Q` | Quit *(servers keep running in the background)* |

### CurseForge setup

Modrinth works out of the box. To browse and download from CurseForge as well, get a free API key from <https://console.curseforge.com/> and either:
- switch **Source** to **CurseForge** in **Add content** (`a`) and click **API key**, or
- set the `CURSEFORGE_API_KEY` environment variable.

Keys saved in the UI are stored locally in `~/.copper/config.json` with `0600` permissions.

## Command line

Every action also has a CLI command. Server names can be shortened to their first letters.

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

Run `copper --help` for the full list of commands.

## Letting friends join

- **Same Wi-Fi (LAN):** while the server is running, click **Reveal IP** to uncover your local address (hidden by default to avoid leaking it in screenshots or streams). Allow Java through your firewall if prompted.
- **Over the internet:** LAN addresses cannot be reached over the internet directly. Use [Playit.gg](https://playit.gg) (linked directly from the running server header), or forward your server's port (`25565` TCP by default) on your router. Turn on the **Whitelist** first and leave **Offline mode** off.

## Good to know

- Everything lives in `~/.copper` (set `COPPER_HOME` to move it). `copper path <server>` prints a server's folder.
- In the **Files** tab, only safe text/config files up to 512 KB open in the built-in viewer/editor (`server.jar`, binaries, and archives are blocked from launching; scripts hide **Open externally**).
- A server offers players **one** resource pack. Players download it directly from the provider, so there is nothing to host.
- On Modrinth, shaders and other client-only mods are left out of search results.
- The newest Minecraft version often has only early builds of Paper, Purpur, or NeoForge. copper warns when it uses one. For a world you care about, the previous version is the safer choice.
- Servers stop when the computer sleeps or shuts down. Stop them first to be safe.

## Development

```sh
pip install -e ".[dev]"
pytest          # needs JDK 21 (javac and jar); runs offline against stand-ins
```

`supervisor.py` is the background process that owns each running server. The UI and CLI both talk to it through `process.py`.

## Community

Questions, feedback, or need help setting up a server? Join the [copper Discord server](https://discord.gg/9BUcXMB5nF).

## License

Licensed under the [GNU General Public License v3.0](LICENSE) (GPLv3).
