"""The sheet grid: a DataTable specialized for rendering cell states."""

from __future__ import annotations

from rich.text import Text
from textual.coordinate import Coordinate
from textual.widgets import DataTable

from ..model import Cell, CellKind, CellState, Sheet, index_to_col, make_addr, parse_addr

CELL_WIDTH = 15

MIN_COLS, MAX_COLS = 8, 26
MIN_ROWS, MAX_ROWS = 20, 99

_KIND_STYLE = {
    CellKind.FORMULA: "cyan",
    CellKind.SHELL: "green",
    CellKind.LITERAL: "",
    CellKind.EMPTY: "",
}


def render_cell(cell: Cell | None, width: int = CELL_WIDTH) -> Text:
    """One cell's grid appearance for its current state."""
    if cell is None:
        return Text("")
    if cell.state is CellState.RUNNING:
        return Text("⟳ running", style="italic yellow")
    if cell.state is CellState.ERROR:
        text = Text(cell.error or "#ERR", style="bold red")
        text.truncate(width, overflow="ellipsis")
        return text
    if cell.state is CellState.STALE:
        return Text("#STALE", style="dim yellow")
    if cell.state is CellState.IDLE and cell.kind in (CellKind.FORMULA, CellKind.SHELL):
        # loaded but not yet computed (e.g. browse-only mode): show the source
        text = Text(cell.source.strip(), style="dim")
        text.truncate(width, overflow="ellipsis")
        return text

    lines = cell.value.splitlines()
    style = _KIND_STYLE[cell.kind]
    if len(lines) > 1:
        text = Text(lines[0], style=style)
        text.truncate(width - 3, overflow="ellipsis")
        text.append(f" ⏎{len(lines)}", style="dim")
    else:
        text = Text(cell.value, style=style)
        text.truncate(width, overflow="ellipsis")
    return text


class SheetGrid(DataTable):
    """Grid of spreadsheet cells with A1-style addressing."""

    def __init__(self, **kwargs) -> None:
        super().__init__(**kwargs)
        self.cursor_type = "cell"
        self.zebra_stripes = True
        self.n_cols = 0
        self.n_rows = 0

    def setup_for(self, sheet: Sheet) -> None:
        self.clear(columns=True)
        data_cols, data_rows = sheet.bounds()
        self.n_cols = min(max(data_cols + 2, MIN_COLS), MAX_COLS)
        self.n_rows = min(max(data_rows + 4, MIN_ROWS), MAX_ROWS)
        for c in range(self.n_cols):
            self.add_column(
                Text(index_to_col(c), justify="center", style="bold"),
                width=CELL_WIDTH,
                key=str(c),
            )
        for r in range(self.n_rows):
            self.add_row(
                *(render_cell(sheet.get(make_addr(c, r))) for c in range(self.n_cols)),
                label=Text(str(r + 1), style="dim"),
                key=str(r),
            )

    def addr_at(self, coordinate: Coordinate) -> str:
        return make_addr(coordinate.column, coordinate.row)

    @property
    def cursor_addr(self) -> str:
        return self.addr_at(self.cursor_coordinate)

    def refresh_addr(self, addr: str, cell: Cell | None) -> None:
        col, row = parse_addr(addr)
        if col < self.n_cols and row < self.n_rows:
            self.update_cell_at(Coordinate(row, col), render_cell(cell))
