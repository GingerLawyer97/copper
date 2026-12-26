"""A small background process that owns one Minecraft server.

It keeps the server alive after the UI closes, writes its console to a file, and
takes commands over a localhost socket guarded by a random token.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import secrets
import signal
import subprocess
import sys
import time
from collections import deque
from pathlib import Path

PREFIX = r"^(?:>+\s*)?(?:\[[^\]]*\]\s*)+:?\s*"  # "[12:00:00] [Server thread/INFO]: ", Paper/Forge/JLine variations
JOINED = re.compile(PREFIX + r"([\w.*-]{1,32}) (?:\(formerly known as [^)]*\) )?joined the game$")
LOGGED_IN = re.compile(PREFIX + r"([\w.*-]{1,32})\[[^\]]+\] logged in with entity id \d+")
LEFT = re.compile(PREFIX + r"([\w.*-]{1,32}) left the game$")
LOST_CONN = re.compile(PREFIX + r"([\w.*-]{1,32}) lost connection:")
LIST_REPLY = re.compile(PREFIX + r"There are (\d+) (?:of a max of|out of maximum) \d+ players online:(.*)$")
READY = re.compile(PREFIX + r"Done \([\d.,]+m?s\)!")
ANSI = re.compile(r"\x1b(?:\][^\x07\x1b]*(?:\x07|\x1b\\)|\[[0-?]*[ -/]*[@-~])")
SECTION = re.compile(r"§[0-9a-fk-orx]", re.IGNORECASE)
TAG = re.compile(r"\[[^\]]*\]\s*")
NAME_TOKEN = re.compile(r"^[\w.*-]{1,32}$")
STOP_GRACE = float(os.environ.get("COPPER_STOP_GRACE", 90))
MAX_CRASHES = 3
CRASH_WINDOW = 600


def clean_line(line: str) -> str:
    """Strip ANSI/OSC escapes, legacy section codes, carriage returns, and outer whitespace."""
    return SECTION.sub("", ANSI.sub("", line)).replace("\r", "").strip()


def apply_player_line(players: list[str], raw_line: str) -> bool:
    """Update a player list from one server log line. Returns True if changed."""
    line = clean_line(raw_line)
    if not line:
        return False
    if m := LIST_REPLY.match(line):
        count = int(m[1])
        names: list[str] = []
        if count > 0 and m[2].strip():
            for part in m[2].split(","):
                name = TAG.sub("", part).strip()
                if NAME_TOKEN.match(name) and name not in names:
                    names.append(name)
        if names or count == 0:
            if names != players:
                players[:] = names
                return True
        return False
    if m := (JOINED.match(line) or LOGGED_IN.match(line)):
        name = m[1]
        if name not in players:
            players.append(name)
            return True
        return False
    if m := (LEFT.match(line) or LOST_CONN.match(line)):
        name = m[1]
        if name in players:
            players.remove(name)
            return True
    return False


def players_from_log(path: Path, max_bytes: int = 1 << 20) -> list[str]:
    """Reconstruct currently online players from the tail of a server log."""
    try:
        with path.open("rb") as f:
            f.seek(0, os.SEEK_END)
            size = f.tell()
            f.seek(max(0, size - max_bytes))
            data = f.read()
    except OSError:
        return []
    text = data.decode("utf-8", "replace")
    lines = text.splitlines()
    if size > max_bytes and lines:
        lines = lines[1:]
    players: list[str] = []
    for line in lines:
        apply_player_line(players, line)
    return players


class Supervisor:
    def __init__(self, directory: Path, command: list[str], auto_restart: bool):
        self.dir = directory
        self.command = command
        self.auto_restart = auto_restart
        self.state = directory / ".copper"
        self.token = secrets.token_hex(16)
        self.status = "starting"
        self.players: list[str] = []
        self.started = time.time()
        self.wanted = "run"  # run or stop
        self.crashes: deque[float] = deque(maxlen=MAX_CRASHES)
        self.proc: asyncio.subprocess.Process | None = None
        self.stopper: asyncio.Task | None = None
        self.port = 0

    def write_state(self) -> None:
        import psutil

        pid = self.proc.pid if self.proc else 0
        try:
            born = psutil.Process(pid).create_time() if pid else 0
        except psutil.Error:
            born = 0
        data = {"port": self.port, "token": self.token, "pid": os.getpid(), "java_pid": pid, "java_born": born}
        tmp = self.state / "run.json.tmp"
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump(data, f)
        os.replace(tmp, self.state / "run.json")

    def note(self, message: str) -> None:
        self.log.write(f"[copper] {message}\n")

    def open_log(self) -> None:
        log = self.state / "console.log"
        try:
            if log.exists():
                os.replace(log, self.state / "console.prev.log")
        except OSError:
            pass  # a reader has it open on Windows; keep appending
        self.log = log.open("a", encoding="utf-8", buffering=1)

    async def send(self, line: str) -> None:
        if self.proc and self.proc.returncode is None and self.proc.stdin:
            try:
                self.proc.stdin.write(line.replace("\r", " ").replace("\n", " ").encode() + b"\n")
                await self.proc.stdin.drain()
            except (ConnectionError, RuntimeError):
                pass

    def request_stop(self) -> None:
        self.wanted = "stop"
        if self.stopper is None or self.stopper.done():
            self.stopper = asyncio.create_task(self.wind_down())

    async def wind_down(self) -> None:
        """Ask nicely, then insist. Servers ignore commands until they finish starting."""
        proc = self.proc
        deadline = time.monotonic() + STOP_GRACE
        while self.status == "starting" and time.monotonic() < deadline:
            await asyncio.sleep(0.2)
        self.status = "stopping"
        await self.send("stop")
        for action in (proc.terminate, proc.kill):
            try:
                await asyncio.wait_for(asyncio.shield(proc.wait()), STOP_GRACE)
                return
            except asyncio.TimeoutError:
                self.note("The server isn't stopping by itself; forcing it.")
                try:
                    action()
                except ProcessLookupError:
                    return

    def watch(self, line: str) -> None:
        cleaned = clean_line(line)
        if self.status == "starting" and READY.match(cleaned):
            self.status = "running"
            return
        apply_player_line(self.players, cleaned)

    async def pump(self) -> None:
        assert self.proc and self.proc.stdout
        buffer = b""
        while chunk := await self.proc.stdout.read(1 << 16):
            *lines, buffer = (buffer + chunk).split(b"\n")
            if len(buffer) > 1 << 20:
                lines, buffer = [*lines, buffer], b""
            for raw in lines:
                line = clean_line(raw.decode("utf-8", "replace"))
                self.log.write(line + "\n")
                self.watch(line)

    async def serve(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            request = json.loads(await asyncio.wait_for(reader.readline(), 5))
            if not secrets.compare_digest(str(request.get("token", "")).encode(), self.token.encode()):
                return
            op = request.get("op")
            if op == "command":
                await self.send(str(request["line"]))
            elif op == "stop":
                self.request_stop()
            elif op == "kill":
                self.wanted = "stop"
                if self.proc and self.proc.returncode is None:
                    self.proc.kill()
            reply = {
                "status": "stopping" if self.wanted != "run" else self.status,
                "ready": self.status == "running",
                "players": self.players,
                "started": self.started,
                "java_pid": self.proc.pid if self.proc else 0,
            }
            writer.write(json.dumps(reply).encode() + b"\n")
            await writer.drain()
        except (ValueError, KeyError, AttributeError, OSError, asyncio.TimeoutError):
            pass
        finally:
            writer.close()

    async def run(self) -> int:
        self.state.mkdir(exist_ok=True)
        (self.state / "last.json").unlink(missing_ok=True)
        server = await asyncio.start_server(self.serve, "127.0.0.1", 0)
        self.port = server.sockets[0].getsockname()[1]
        if os.name != "nt":
            for sig in (signal.SIGTERM, signal.SIGINT):
                asyncio.get_running_loop().add_signal_handler(sig, self.request_stop)
        code = 0
        crashed = False
        self.open_log()
        try:
            while True:
                self.status, self.players, self.started, self.wanted = "starting", [], time.time(), "run"
                self.proc = await asyncio.create_subprocess_exec(
                    *self.command, cwd=self.dir, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    **({"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}),
                )
                self.write_state()
                await self.pump()
                code = await self.proc.wait()
                if self.stopper:
                    self.stopper.cancel()
                    self.stopper = None
                crashed = self.wanted == "run" and code != 0
                if not crashed:
                    self.note("Server stopped.")
                    break
                now = time.time()
                self.crashes.append(now)
                worn_out = len(self.crashes) == MAX_CRASHES and now - self.crashes[0] < CRASH_WINDOW
                self.note(f"The server crashed (exit code {code}).")
                if not self.auto_restart or worn_out:
                    if worn_out:
                        self.note(f"It crashed {MAX_CRASHES} times in {CRASH_WINDOW // 60} minutes, so copper stopped retrying.")
                    break
                self.note("Starting it again.")
        except OSError as e:
            crashed, code = True, -1
            self.note(f"Couldn't start Java: {e}")
        finally:
            (self.state / "last.json").write_text(json.dumps({"crashed": crashed, "code": code, "at": time.time()}))
            (self.state / "run.json").unlink(missing_ok=True)
            self.log.close()
            server.close()
        return 0


def main() -> None:
    directory = Path(sys.argv[1])
    plan = json.loads(sys.stdin.read())
    sys.exit(asyncio.run(Supervisor(directory, plan["command"], plan["auto_restart"]).run()))


if __name__ == "__main__":
    main()
