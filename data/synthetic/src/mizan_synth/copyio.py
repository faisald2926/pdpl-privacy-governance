"""Read back PostgreSQL COPY text-format files written by the generator."""

from __future__ import annotations

import re
from collections.abc import Iterator
from pathlib import Path

_UNESC = re.compile(r"\\(.)")
_MAP = {"t": "\t", "n": "\n", "r": "\r", "\\": "\\"}


def _field(s: str) -> str | None:
    if s == "\\N":
        return None
    if "\\" not in s:
        return s
    return _UNESC.sub(lambda m: _MAP.get(m.group(1), m.group(1)), s)


def iter_copy(path: Path) -> Iterator[list[str | None]]:
    with Path(path).open("r", encoding="utf-8", newline="\n") as f:
        for line in f:
            line = line.rstrip("\n")
            yield [_field(x) for x in line.split("\t")]


def read_copy(path: Path) -> list[list[str | None]]:
    return list(iter_copy(path))
