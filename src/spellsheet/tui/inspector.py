"""Cell inspector: full output, stderr, timing, and graph neighbours."""

from __future__ import annotations

from rich.text import Text
from textual.widgets import Static

from ..model import Cell, CellKind, CellState
from ..persist import format_every

_STATE_STYLE = {
    CellState.IDLE: "dim",
    CellState.RUNNING: "yellow",
    CellState.OK: "green",
    CellState.ERROR: "bold red",
    CellState.STALE: "yellow",
}

_MAX_VALUE_LINES = 10
_MAX_STDERR_LINES = 6


def _block(text: str, limit: int) -> tuple[list[str], int]:
    lines = text.splitlines()
    return lines[:limit], max(0, len(lines) - limit)


class Inspector(Static):
    """Right-hand panel describing the cell under the cursor."""

    def show_cell(
        self,
        addr: str,
        cell: Cell | None,
        reads: set[str],
        feeds: set[str],
    ) -> None:
        text = Text()
        text.append(f"{addr}\n", style="bold underline")
        if cell is None:
            text.append("empty cell\n\n", style="dim")
            text.append("enter", style="bold")
            text.append("  edit · start with ", style="dim")
            text.append("=", style="cyan")
            text.append(" for a formula,\n", style="dim")
            text.append("       ", style="dim")
            text.append("!", style="green")
            text.append(" for a shell command\n", style="dim")
            self.update(text)
            return

        text.append(cell.kind.value, style="bold")
        text.append(f" · {cell.state.value}", style=_STATE_STYLE[cell.state])
        if cell.every:
            text.append(f" · every {format_every(cell.every)}", style="magenta")
        text.append("\n\n")

        text.append("source\n", style="dim")
        text.append(f"{cell.source.strip()}\n\n")

        if cell.error:
            text.append("error\n", style="dim")
            text.append(f"{cell.error}\n\n", style="bold red")

        if cell.value:
            text.append("value\n", style="dim")
            shown, hidden = _block(cell.value, _MAX_VALUE_LINES)
            for line in shown:
                text.append(f"{line}\n")
            if hidden:
                text.append(f"… {hidden} more line(s)\n", style="dim")
            text.append("\n")

        if cell.kind is CellKind.SHELL and cell.exit_code is not None:
            text.append("process\n", style="dim")
            style = "green" if cell.exit_code == 0 else "bold red"
            text.append(f"exit {cell.exit_code}", style=style)
            if cell.duration is not None:
                text.append(f" · {cell.duration:.2f}s", style="dim")
            text.append("\n\n")

        if cell.stderr.strip():
            text.append("stderr\n", style="dim")
            shown, hidden = _block(cell.stderr.strip(), _MAX_STDERR_LINES)
            for line in shown:
                text.append(f"{line}\n", style="red")
            if hidden:
                text.append(f"… {hidden} more line(s)\n", style="dim")
            text.append("\n")

        if reads:
            text.append("reads   ", style="dim")
            text.append(f"{', '.join(sorted(reads))}\n")
        if feeds:
            text.append("feeds   ", style="dim")
            text.append(f"{', '.join(sorted(feeds))}\n")
        self.update(text)
