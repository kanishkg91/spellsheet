"""Sheet file format: plain TOML — diff-friendly, human-writable, committable.

.. code-block:: toml

    [meta]
    title = "Git dashboard"

    [cells.B1]
    source = "! git rev-parse --abbrev-ref HEAD"
    every = "10s"
"""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

import tomli_w

from .model import CellKind, Sheet, SheetError, parse_addr

EVERY_RE = re.compile(r"^\s*([0-9]*\.?[0-9]+)\s*(ms|s|m|h)?\s*$", re.IGNORECASE)
_UNIT_SECONDS = {"ms": 0.001, "s": 1.0, "m": 60.0, "h": 3600.0}


def parse_every(value: str | int | float | None) -> float | None:
    """``'5s' -> 5.0``, ``'2m' -> 120.0``, ``750 -> 750.0``, ``None -> None``."""
    if value is None:
        return None
    if isinstance(value, (int, float)):
        seconds = float(value)
    else:
        m = EVERY_RE.match(str(value))
        if not m:
            raise SheetError(f"invalid refresh interval: {value!r} (try '5s', '2m', '1h')")
        unit = (m.group(2) or "s").lower()
        seconds = float(m.group(1)) * _UNIT_SECONDS[unit]
    return seconds if seconds > 0 else None


def format_every(seconds: float) -> str:
    if seconds >= 3600 and seconds % 3600 == 0:
        return f"{int(seconds // 3600)}h"
    if seconds >= 60 and seconds % 60 == 0:
        return f"{int(seconds // 60)}m"
    if seconds == int(seconds):
        return f"{int(seconds)}s"
    return f"{seconds:g}s"


def _default_title(path: Path) -> str:
    return path.name.removesuffix(".toml").removesuffix(".sheet")


def load_sheet(path: str | Path) -> Sheet:
    path = Path(path)
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as exc:
        raise SheetError(f"{path}: not valid TOML: {exc}") from None
    meta = data.get("meta", {})
    sheet = Sheet(title=str(meta.get("title", _default_title(path))), path=path)
    cells = data.get("cells", {})
    if not isinstance(cells, dict):
        raise SheetError(f"{path}: [cells] must be a table")
    for addr, spec in cells.items():
        parse_addr(addr)
        if not isinstance(spec, dict) or "source" not in spec:
            raise SheetError(f"{path}: cell {addr} needs a 'source' key")
        cell = sheet.cell(addr)
        cell.source = str(spec["source"])
        cell.every = parse_every(spec.get("every"))
    return sheet


def save_sheet(sheet: Sheet, path: str | Path | None = None) -> Path:
    target = Path(path) if path else sheet.path
    if target is None:
        raise SheetError("sheet has no file path to save to")
    doc: dict = {"meta": {"title": sheet.title}, "cells": {}}
    for cell in sheet.sorted_cells():
        if cell.kind is CellKind.EMPTY and cell.every is None:
            continue
        spec: dict = {"source": cell.source}
        if cell.every:
            spec["every"] = format_every(cell.every)
        doc["cells"][cell.addr] = spec
    target.write_text(tomli_w.dumps(doc), encoding="utf-8")
    sheet.path = target
    return target


NEW_SHEET_TEMPLATE = """\
[meta]
title = "{title}"

[cells.A1]
source = "hello"

[cells.B1]
source = "! python -c \\"print('from a subprocess, with love')\\""

[cells.A2]
source = "= LEN(B1)"
"""


def create_sheet(path: str | Path, title: str | None = None) -> Path:
    path = Path(path)
    if path.exists():
        raise SheetError(f"{path} already exists")
    path.write_text(
        NEW_SHEET_TEMPLATE.format(title=title or _default_title(path)), encoding="utf-8"
    )
    return path
