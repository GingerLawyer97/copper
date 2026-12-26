"""Find a Java of the right major version, or fetch one from Adoptium."""

from __future__ import annotations

import asyncio
import os
import platform
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import zipfile
from pathlib import Path

from . import CopperError, net, paths

EXE = "java.exe" if os.name == "nt" else "java"
API = "https://api.adoptium.net/v3/assets/latest/{major}/hotspot"


def normalise(major: int) -> int:
    """Java 16 is long gone from most places; 17 runs the same servers."""
    return 17 if major == 16 else major


def _major_of(java: str) -> int | None:
    try:
        out = subprocess.run([java, "-version"], capture_output=True, text=True, timeout=15).stderr
    except (OSError, subprocess.TimeoutExpired):
        return None
    m = re.search(r'version "(\d+)(?:\.(\d+))?', out)
    return (int(m[2]) if m[1] == "1" and m[2] else int(m[1])) if m else None


def _managed(major: int) -> Path | None:
    root = paths.java() / str(major)
    return next((p for p in root.rglob(f"bin/{EXE}") if p.is_file()), None) if root.is_dir() else None


def locate(major: int) -> Path | None:
    major = normalise(major)
    if found := _managed(major):
        return found
    candidates = [shutil.which("java")]
    if os.environ.get("JAVA_HOME"):
        candidates.append(str(Path(os.environ["JAVA_HOME"]) / "bin" / EXE))
    if sys.platform.startswith("linux"):
        candidates += [str(p) for p in Path("/usr/lib/jvm").glob("*/bin/java")]
    elif sys.platform == "darwin":
        candidates += [str(p) for p in Path("/Library/Java/JavaVirtualMachines").glob("*/Contents/Home/bin/java")]
    for java in dict.fromkeys(filter(None, candidates)):
        if _major_of(java) == major:
            return Path(java)
    return None


def _platform() -> tuple[str, str]:
    system = {"win32": "windows", "darwin": "mac"}.get(sys.platform, "linux")
    if system == "linux" and Path("/etc/alpine-release").exists():
        system = "alpine-linux"
    arch = {"x86_64": "x64", "amd64": "x64", "arm64": "aarch64", "aarch64": "aarch64"}.get(platform.machine().lower())
    if not arch:
        raise CopperError(f"No automatic Java download for {platform.machine()}. Install Java yourself first.")
    return system, arch


def _extract(archive: Path, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(dir=dest.parent))
    try:
        if archive.name.endswith(".zip"):
            with zipfile.ZipFile(archive) as z:
                z.extractall(staging)
        else:
            with tarfile.open(archive) as t:
                t.extractall(staging, filter="data")
        shutil.rmtree(dest, ignore_errors=True)
        os.replace(staging, dest)
    finally:
        shutil.rmtree(staging, ignore_errors=True)


async def ensure(major: int, report: net.Report = net.silent) -> Path:
    major = normalise(major)
    if found := await asyncio.to_thread(locate, major):
        return found
    system, arch = _platform()
    tries = [(arch, "jre"), (arch, "jdk")]
    if system == "mac" and arch == "aarch64":
        tries.append(("x64", "jre"))  # Java 8 for Apple silicon runs under Rosetta
    for a, image in tries:
        try:
            assets = await net.get_json(
                API.format(major=major),
                {"os": system, "architecture": a, "image_type": image, "vendor": "eclipse"},
            )
        except CopperError as e:
            if "404" in str(e):
                continue
            raise
        if assets:
            package = assets[0]["binary"]["package"]
            archive = paths.java() / Path(package["name"]).name
            await net.download(
                package["link"], archive, hashes={"sha256": package["checksum"]}, report=report,
                label=f"Downloading Java {major}",
            )
            report(f"Unpacking Java {major}", 0, 0)
            try:
                await asyncio.to_thread(_extract, archive, paths.java() / str(major))
            finally:
                archive.unlink(missing_ok=True)
            if found := _managed(major):
                return found
    raise CopperError(f"This server needs Java {major} and no download was found for your system. Install it and retry.")
