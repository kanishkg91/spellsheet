"""Headless execution: run a sheet's whole DAG once, print or export results.

This is what makes a sheet double as a pipeline: the same file you edit
interactively can run under cron, CI, or a script via
``spellsheet run sheet.toml --trust --json``.
"""

from __future__ import annotations

import json

from . import engine, executor
from .model import CellState, Sheet, index_to_col, parse_addr


async def run_sheet(
    sheet: Sheet, *, timeout: float = executor.DEFAULT_TIMEOUT, cwd=None
) -> None:
    """Run every cell once. Shell commands execute relative to the sheet's
    own directory, so a sheet is self-contained wherever you run it from."""
    if cwd is None and sheet.path is not None:
        cwd = sheet.path.parent
    await engine.recalc(sheet, None, timeout=timeout, cwd=cwd)


def error_count(sheet: Sheet) -> int:
    return sum(1 for c in sheet.cells.values() if c.state is CellState.ERROR)


def to_records(sheet: Sheet) -> dict:
    records = {}
    for cell in sheet.sorted_cells():
        record: dict = {
            "source": cell.source,
            "value": cell.value,
            "state": cell.state.value,
        }
        if cell.error:
            record["error"] = cell.error
        if cell.exit_code is not None:
            record["exit_code"] = cell.exit_code
        if cell.duration is not None:
            record["duration"] = round(cell.duration, 3)
        records[cell.addr] = record
    return {"title": sheet.title, "cells": records}


def to_json(sheet: Sheet) -> str:
    return json.dumps(to_records(sheet), indent=2)


def _clip(text: str, width: int = 38) -> str:
    text = text.replace("\n", " ⏎ ")
    return text if len(text) <= width else text[: width - 1] + "…"


def format_table(sheet: Sheet) -> str:
    """A plain-text grid of the sheet's current values."""
    n_cols, n_rows = sheet.bounds()
    if n_cols == 0:
        return "(empty sheet)"
    grid = [["" for _ in range(n_cols)] for _ in range(n_rows)]
    for cell in sheet.cells.values():
        col, row = parse_addr(cell.addr)
        grid[row][col] = _clip(cell.display())
    headers = [index_to_col(c) for c in range(n_cols)]
    label_w = len(str(n_rows))
    widths = [
        max(len(headers[c]), *(len(grid[r][c]) for r in range(n_rows)))
        for c in range(n_cols)
    ]
    lines = [
        " " * label_w
        + "  "
        + "  ".join(h.ljust(widths[c]) for c, h in enumerate(headers))
    ]
    for r in range(n_rows):
        row_cells = "  ".join(grid[r][c].ljust(widths[c]) for c in range(n_cols))
        lines.append(f"{r + 1:>{label_w}}  {row_cells}".rstrip())
    return "\n".join(lines)
