"""Read and write server.properties without disturbing comments or order."""

from __future__ import annotations

import re
from pathlib import Path


def _unescape(text: str) -> str:
    def sub(m: re.Match) -> str:
        s = m.group(1)
        if s[0] == "u" and len(s) == 5:
            return chr(int(s[1:], 16))
        return {"n": "\n", "t": "\t", "r": "\r", "f": "\f"}.get(s, s)

    out = re.sub(r"\\(u[0-9a-fA-F]{4}|.)", sub, text)
    # Java writes characters beyond the BMP as surrogate pairs
    return out.encode("utf-16", "surrogatepass").decode("utf-16", "replace")


def _escape(text: str) -> str:
    text = text.replace("\\", "\\\\").replace("\n", "\\n").replace("\r", "\\r").replace("\t", "\\t")
    if text.startswith(" "):
        text = "\\" + text
    out = []
    for ch in text:
        if ord(ch) < 127:
            out.append(ch)
        else:
            raw = ch.encode("utf-16-be")
            out += [f"\\u{raw[i]:02x}{raw[i + 1]:02x}" for i in range(0, len(raw), 2)]
    return "".join(out)


class Properties:
    def __init__(self, path: Path, lines: list[str]):
        self.path = path
        self._lines = lines
        self._values: dict[str, str] = {}
        self._where: dict[str, int] = {}
        for i, line in enumerate(lines):
            stripped = line.lstrip()
            if not stripped or stripped[0] in "#!":
                continue
            m = re.match(r"((?:\\.|[^=:\s\\])+)\s*[=:]?\s*(.*)$", stripped)
            if m:
                key = _unescape(m.group(1))
                self._values[key] = _unescape(m.group(2))
                self._where[key] = i

    @classmethod
    def load(cls, path: Path) -> Properties:
        try:
            raw = path.read_bytes()
        except FileNotFoundError:
            return cls(path, [])
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            text = raw.decode("latin-1")
        return cls(path, text.splitlines())

    def get(self, key: str, default: str = "") -> str:
        return self._values.get(key, default)

    def set(self, key: str, value: str) -> None:
        line = f"{key}={_escape(value)}"
        if key in self._where:
            self._lines[self._where[key]] = line
        else:
            self._where[key] = len(self._lines)
            self._lines.append(line)
        self._values[key] = value

    def items(self) -> dict[str, str]:
        return dict(self._values)

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text("\n".join(self._lines) + "\n", encoding="utf-8")
