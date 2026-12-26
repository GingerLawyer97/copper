"""HTTP helpers: JSON requests and hash-checked downloads."""

from __future__ import annotations

import hashlib
import os
from collections.abc import Callable
from pathlib import Path

import httpx

from . import CopperError, __version__

# message, bytes done, bytes total (total is 0 for messages without progress)
Report = Callable[[str, int, int], None]
TRANSPORT: httpx.AsyncBaseTransport | None = None  # swapped out by the tests


def silent(message: str, done: int = 0, total: int = 0) -> None:
    pass


def client() -> httpx.AsyncClient:
    return httpx.AsyncClient(
        headers={"User-Agent": f"copper-mc/{__version__} (local Minecraft server manager)"},
        timeout=httpx.Timeout(20, read=60),
        follow_redirects=True,
        transport=TRANSPORT,
    )


def _explain(error: httpx.HTTPError, url: str) -> CopperError:
    host = httpx.URL(url).host
    if isinstance(error, httpx.HTTPStatusError):
        code = error.response.status_code
        if code == 404:
            return CopperError(f"{host} doesn't have that (404).")
        if code == 429:
            return CopperError(f"{host} is limiting requests. Wait a minute and try again.")
        return CopperError(f"{host} answered with an error ({code}). Try again shortly.")
    if isinstance(error, httpx.TimeoutException):
        return CopperError(f"{host} took too long to answer. Try again.")
    return CopperError(f"Couldn't reach {host}. Check your internet connection.")


async def get_json(url: str, params: dict | None = None, *, headers: dict[str, str] | None = None):
    try:
        async with client() as c:
            response = await c.get(url, params=params, headers=headers)
            response.raise_for_status()
            return response.json()
    except httpx.HTTPError as e:
        raise _explain(e, url) from e
    except ValueError as e:
        raise CopperError(f"{httpx.URL(url).host} sent something unreadable. Try again shortly.") from e


async def download(
    url: str,
    dest: Path,
    *,
    hashes: dict[str, str] | None = None,
    report: Report = silent,
    label: str | None = None,
) -> Path:
    """Stream url to dest. The file only appears once complete and verified."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")
    label = label or f"Downloading {dest.name}"
    algo, expected = next(((a, h) for a, h in (hashes or {}).items() if h), ("sha1", None))
    digest = hashlib.new(algo)
    try:
        async with client() as c, c.stream("GET", url) as response:
            response.raise_for_status()
            total = int(response.headers.get("content-length") or 0)
            done = 0
            with part.open("wb") as f:
                async for chunk in response.aiter_bytes(1 << 17):
                    f.write(chunk)
                    digest.update(chunk)
                    done += len(chunk)
                    report(label, done, max(total, done))
        if expected and digest.hexdigest().lower() != expected.lower():
            raise CopperError(f"{dest.name} arrived damaged (checksum mismatch). Try again.")
        os.replace(part, dest)
        return dest
    except httpx.HTTPError as e:
        raise _explain(e, url) from e
    finally:
        part.unlink(missing_ok=True)
