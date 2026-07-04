"""Data model: cell addressing, cell parsing, and the sheet container."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path

ADDR_RE = re.compile(r"^([A-Z]+)([1-9][0-9]*)$")


class SheetError(Exception):
    """Raised for invalid addresses or malformed sheet data."""


def col_to_index(letters: str) -> int:
    """``'A' -> 0``, ``'Z' -> 25``, ``'AA' -> 26``."""
    n = 0
    for ch in letters:
        n = n * 26 + (ord(ch) - ord("A") + 1)
    return n - 1


def index_to_col(index: int) -> str:
    if index < 0:
        raise SheetError(f"negative column index: {index}")
    letters = ""
    index += 1
    while index:
        index, rem = divmod(index - 1, 26)
        letters = chr(ord("A") + rem) + letters
    return letters


def parse_addr(addr: str) -> tuple[int, int]:
    """``'B3' -> (1, 2)``: zero-based (column, row)."""
    m = ADDR_RE.match(addr.strip().upper())
    if not m:
        raise SheetError(f"invalid cell address: {addr!r}")
    return col_to_index(m.group(1)), int(m.group(2)) - 1


def make_addr(col: int, row: int) -> str:
    return f"{index_to_col(col)}{row + 1}"


def expand_range(start: str, end: str) -> list[str]:
    """All addresses in the rectangle spanned by two corners, row-major."""
    c1, r1 = parse_addr(start)
    c2, r2 = parse_addr(end)
    if c1 > c2:
        c1, c2 = c2, c1
    if r1 > r2:
        r1, r2 = r2, r1
    return [make_addr(c, r) for r in range(r1, r2 + 1) for c in range(c1, c2 + 1)]


class CellKind(Enum):
    EMPTY = "empty"
    LITERAL = "literal"
    FORMULA = "formula"
    SHELL = "shell"


class CellState(Enum):
    IDLE = "idle"
    RUNNING = "running"
    OK = "ok"
    ERROR = "error"
    STALE = "stale"  # an upstream cell failed; this value was not recomputed


def classify(source: str) -> CellKind:
    stripped = source.strip()
    if not stripped:
        return CellKind.EMPTY
    if stripped.startswith("="):
        return CellKind.FORMULA
    if stripped.startswith("!"):
        return CellKind.SHELL
    return CellKind.LITERAL


def coerce(value: str | int | float) -> int | float | str:
    """Best-effort numeric coercion, the way spreadsheets treat cell text."""
    if not isinstance(value, str):
        return value
    s = value.strip()
    try:
        return int(s)
    except ValueError:
        pass
    try:
        return float(s)
    except ValueError:
        pass
    return s


@dataclass
class Cell:
    addr: str
    source: str = ""
    every: float | None = None  # auto-refresh interval in seconds

    value: str = ""
    state: CellState = CellState.IDLE
    error: str | None = None
    stderr: str = ""
    exit_code: int | None = None
    duration: float | None = None

    @property
    def kind(self) -> CellKind:
        return classify(self.source)

    @property
    def payload(self) -> str:
        """The source without its ``=`` / ``!`` marker."""
        stripped = self.source.strip()
        if self.kind in (CellKind.FORMULA, CellKind.SHELL):
            return stripped[1:].strip()
        return stripped

    def display(self) -> str:
        if self.state is CellState.ERROR:
            return self.error or "#ERR"
        if self.state is CellState.STALE:
            return "#STALE"
        return self.value


@dataclass
class Sheet:
    title: str = "untitled"
    cells: dict[str, Cell] = field(default_factory=dict)
    path: Path | None = None

    def get(self, addr: str) -> Cell | None:
        return self.cells.get(addr.strip().upper())

    def cell(self, addr: str) -> Cell:
        addr = addr.strip().upper()
        parse_addr(addr)  # validate
        if addr not in self.cells:
            self.cells[addr] = Cell(addr=addr)
        return self.cells[addr]

    def set_source(self, addr: str, source: str) -> Cell:
        cell = self.cell(addr)
        cell.source = source
        cell.state = CellState.IDLE
        cell.error = None
        # literals take effect immediately; other kinds wait for a recalc
        cell.value = cell.payload if cell.kind is CellKind.LITERAL else ""
        if cell.kind is CellKind.EMPTY and cell.every is None:
            del self.cells[cell.addr]
        return cell

    def value_of(self, addr: str) -> int | float | str:
        """A cell's value as seen by formulas and interpolation ('' if absent)."""
        cell = self.get(addr)
        if cell is None:
            return ""
        return coerce(cell.value)

    def bounds(self) -> tuple[int, int]:
        """(columns, rows) covering every cell present in the sheet."""
        max_c = max_r = -1
        for addr in self.cells:
            c, r = parse_addr(addr)
            max_c = max(max_c, c)
            max_r = max(max_r, r)
        return max_c + 1, max_r + 1

    def sorted_cells(self) -> list[Cell]:
        return sorted(
            self.cells.values(),
            key=lambda cell: (parse_addr(cell.addr)[1], parse_addr(cell.addr)[0]),
        )

    def shell_cells(self) -> list[Cell]:
        return [c for c in self.sorted_cells() if c.kind is CellKind.SHELL]
