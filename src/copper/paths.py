"""Where copper keeps things. Override the root with COPPER_HOME."""

import os
from pathlib import Path


def home() -> Path:
    return Path(os.environ.get("COPPER_HOME") or Path.home() / ".copper").expanduser().resolve()


def servers() -> Path:
    return home() / "servers"


def java() -> Path:
    return home() / "java"


def backups(slug: str) -> Path:
    return home() / "backups" / slug


def config() -> Path:
    return home() / "config.json"
