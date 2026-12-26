"""Start servers and talk to their supervisors."""

from __future__ import annotations

import asyncio
import json
import os
import shlex
import socket
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

import psutil

from . import CopperError, java, net
from .models import Server


@dataclass
class Status:
    state: str = "stopped"  # stopped, crashed, starting, running, stopping, detached
    players: list[str] = field(default_factory=list)
    started: float = 0
    java_pid: int = 0

    @property
    def alive(self) -> bool:
        return self.state not in ("stopped", "crashed")


def _read(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


async def _ask(server: Server, op: str, **extra) -> dict | None:
    run = _read(server.state_dir / "run.json")
    if not run:
        return None
    writer = None
    try:
        reader, writer = await asyncio.wait_for(asyncio.open_connection("127.0.0.1", run["port"]), 2)
        writer.write(json.dumps({"token": run["token"], "op": op, **extra}).encode() + b"\n")
        await writer.drain()
        return json.loads(await asyncio.wait_for(reader.readline(), 5))
    except (OSError, ValueError, KeyError, asyncio.TimeoutError):
        return None
    finally:
        if writer:
            writer.close()


def _orphan(server: Server) -> psutil.Process | None:
    """A Java process whose supervisor died without it."""
    run = _read(server.state_dir / "run.json")
    if not run.get("java_pid"):
        return None
    try:
        proc = psutil.Process(run["java_pid"])
        same = abs(proc.create_time() - run.get("java_born", 0)) < 2 and proc.status() != psutil.STATUS_ZOMBIE
        return proc if same else None
    except psutil.Error:
        return None


def _running(pid: int) -> bool:
    try:
        return bool(pid) and psutil.Process(pid).status() != psutil.STATUS_ZOMBIE
    except psutil.Error:
        return False


async def status(server: Server) -> Status:
    if reply := await _ask(server, "status"):
        return Status(reply["status"], reply["players"], reply["started"], reply["java_pid"])
    if proc := _orphan(server):
        # The supervisor may simply be mid-exit; only call it detached if it's truly gone.
        if not _running(_read(server.state_dir / "run.json").get("pid", 0)):
            return Status("detached", java_pid=proc.pid)
        return Status("stopping", java_pid=proc.pid)
    return Status("crashed" if _read(server.state_dir / "last.json").get("crashed") else "stopped")


def eula_accepted(server: Server) -> bool:
    try:
        lines = (server.dir / "eula.txt").read_text(encoding="utf-8", errors="replace").splitlines()
    except FileNotFoundError:
        return False
    return any(line.strip().lower().replace(" ", "") == "eula=true" for line in lines)


def _port_busy(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        if os.name != "nt":
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind(("", port))
            return False
        except OverflowError:
            raise CopperError(f"{port} isn't a valid port. Use a number from 1024 to 65535.") from None
        except OSError:
            return True


async def start(server: Server, report: net.Report = net.silent) -> None:
    current = await status(server)
    if current.state == "detached":
        raise CopperError(f"{server.name} is still running from before without its console. Stop it first, then start it.")
    if current.alive:
        raise CopperError(f"{server.name} is already {current.state}.")
    if not eula_accepted(server):
        raise CopperError(f"The Minecraft EULA hasn't been accepted for {server.name}. Set eula=true in eula.txt.")
    if _port_busy(server.port):
        raise CopperError(f"Port {server.port} is already in use. Stop the other program or change this server's port.")
    java_bin = await java.ensure(server.java_major, report)
    try:
        extra = shlex.split(server.jvm_args, posix=os.name != "nt")
    except ValueError:
        raise CopperError("The extra Java options have an unclosed quote. Fix them in Settings.") from None
    command = [
        str(java_bin), f"-Xms{min(1024, server.memory_mb)}M", f"-Xmx{server.memory_mb}M",
        *extra, *server.launch, "nogui",
    ]
    server.state_dir.mkdir(parents=True, exist_ok=True)
    (server.state_dir / "run.json").unlink(missing_ok=True)
    env = dict(os.environ)
    package_root = str(Path(__file__).resolve().parent.parent)
    env["PYTHONPATH"] = os.pathsep.join(filter(None, [package_root, env.get("PYTHONPATH")]))
    detach = (
        {"creationflags": subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP}
        if os.name == "nt"
        else {"start_new_session": True}
    )
    errors = server.state_dir / "supervisor.log"
    with errors.open("wb") as err:
        child = subprocess.Popen(
            [sys.executable, "-m", "copper.supervisor", str(server.dir)],
            stdin=subprocess.PIPE, stdout=err, stderr=err, cwd=server.state_dir, env=env, **detach,
        )
    child.stdin.write(json.dumps({"command": command, "auto_restart": server.auto_restart}).encode())
    child.stdin.close()
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        if (await status(server)).alive:
            return
        if child.poll() is not None:
            # Gone already: either Java failed at once, which its console explains, or we did.
            if (server.state_dir / "last.json").exists():
                return
            detail = errors.read_text(errors="replace").strip().splitlines()[-1:] or ["no details"]
            raise CopperError(f"Couldn't start {server.name}: {detail[0]}")
        await asyncio.sleep(0.1)
    raise CopperError(f"{server.name} didn't respond after starting. See {errors}.")


async def command(server: Server, line: str) -> None:
    reply = await _ask(server, "command", line=line.removeprefix("/"))
    if not reply:
        raise CopperError(f"{server.name} isn't running.")


async def stop(server: Server) -> None:
    """Ask the server to stop. Returns at once; use wait_stopped to wait."""
    if await _ask(server, "stop"):
        return
    if proc := _orphan(server):
        proc.terminate()
        return
    raise CopperError(f"{server.name} isn't running.")


async def restart(server: Server, report: net.Report = net.silent) -> None:
    """A full stop and start, so changed settings take effect."""
    if (await status(server)).alive:
        await stop(server)
        await wait_stopped(server)
    await start(server, report)


async def kill(server: Server) -> None:
    if not await _ask(server, "kill"):
        if not (proc := _orphan(server)):
            raise CopperError(f"{server.name} isn't running.")
        proc.kill()


async def wait_stopped(server: Server, timeout: float = 300) -> None:
    deadline = time.monotonic() + timeout
    while (await status(server)).alive:
        if time.monotonic() > deadline:
            raise CopperError(f"{server.name} is taking too long to stop. `copper kill` forces it, but may lose recent changes.")
        await asyncio.sleep(0.3)


class LogTail:
    """Follow a console log across restarts."""

    def __init__(self, path: Path, history: int = 1 << 17):
        self.path = path
        self.history = history
        self.inode = None
        self.offset = 0
        self.partial = b""

    def read(self) -> tuple[bool, list[str]]:
        """Return (started over, new lines)."""
        try:
            with self.path.open("rb") as f:
                info = os.fstat(f.fileno())
                fresh = info.st_ino != self.inode or info.st_size < self.offset
                if fresh:
                    self.inode, self.partial = info.st_ino, b""
                    self.offset = max(0, info.st_size - self.history)
                skipped = fresh and self.offset > 0
                f.seek(self.offset)
                data = f.read()
        except OSError:
            return False, []
        self.offset += len(data)
        *lines, self.partial = (self.partial + data).split(b"\n")
        if skipped:
            lines = lines[1:]  # probably cut mid-line
        return fresh, [line.decode("utf-8", "replace") for line in lines]


def lan_address() -> str:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("192.0.2.1", 9))  # picks a route; sends nothing
            return s.getsockname()[0]
        except OSError:
            return "127.0.0.1"
