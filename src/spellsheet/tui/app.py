"""The Spellsheet application: grid + formula bar + inspector + safety modal."""

from __future__ import annotations

import asyncio
from functools import partial
from typing import ClassVar

from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.css.query import NoMatches
from textual.message import Message
from textual.screen import ModalScreen
from textual.widgets import Button, Footer, Input, Label, Static

from .. import engine, executor, persist
from ..model import CellKind, CellState, Sheet, SheetError
from .grid import SheetGrid
from .inspector import Inspector


class FormulaBar(Input):
    """The edit bar. Escape cancels the edit and returns focus to the grid."""

    BINDINGS: ClassVar = [Binding("escape", "cancel_edit", "Cancel", show=False)]

    class Cancelled(Message):
        pass

    def action_cancel_edit(self) -> None:
        self.post_message(self.Cancelled())


class TrustScreen(ModalScreen[bool]):
    """Every shell command in the sheet, shown before anything executes."""

    def __init__(self, title: str, commands: list[tuple[str, str]]) -> None:
        super().__init__()
        self.sheet_title = title
        self.commands = commands

    def compose(self) -> ComposeResult:
        with Vertical(id="trust-dialog"):
            yield Label(
                f"'{self.sheet_title}' wants to run "
                f"{len(self.commands)} shell command(s):",
                id="trust-heading",
            )
            with VerticalScroll(id="trust-commands"):
                for addr, command in self.commands:
                    yield Static(f"[bold]{addr:>4}[/bold]  [green]{command}[/green]")
            yield Label("Nothing runs until you allow it.", id="trust-note")
            with Horizontal(classes="dialog-buttons"):
                yield Button("Run sheet", variant="success", id="trust-run")
                yield Button("Browse only", id="trust-browse")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        self.dismiss(event.button.id == "trust-run")


class IntervalScreen(ModalScreen[str | None]):
    """Prompt for a cell's auto-refresh interval."""

    BINDINGS: ClassVar = [Binding("escape", "cancel", "Cancel", show=False)]

    def __init__(self, addr: str, current: str) -> None:
        super().__init__()
        self.addr = addr
        self.current = current

    def compose(self) -> ComposeResult:
        with Vertical(id="interval-dialog"):
            yield Label(f"Auto-refresh interval for {self.addr}")
            yield Input(
                value=self.current,
                placeholder="e.g. 5s, 2m, 1h — leave empty to disable",
                id="interval-input",
            )

    def on_input_submitted(self, event: Input.Submitted) -> None:
        self.dismiss(event.value)

    def action_cancel(self) -> None:
        self.dismiss(None)


class QuitScreen(ModalScreen[str]):
    """Offered when quitting with unsaved changes."""

    BINDINGS: ClassVar = [Binding("escape", "cancel", "Cancel", show=False)]

    def compose(self) -> ComposeResult:
        with Vertical(id="quit-dialog"):
            yield Label("You have unsaved changes.")
            with Horizontal(classes="dialog-buttons"):
                yield Button("Save & quit", variant="success", id="quit-save")
                yield Button("Discard", variant="error", id="quit-discard")
                yield Button("Cancel", id="quit-cancel")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        self.dismiss(event.button.id)

    def action_cancel(self) -> None:
        self.dismiss("quit-cancel")


class SpellsheetApp(App):
    """A reactive spreadsheet whose cells are live shell commands."""

    TITLE = "Spellsheet"

    CSS = """
    #topbar {
        height: 1;
        background: $panel;
        color: $text-muted;
        padding: 0 1;
    }
    #body {
        height: 1fr;
    }
    #grid {
        width: 1fr;
        height: 100%;
    }
    #inspector {
        width: 44;
        height: 100%;
        border-left: solid $panel;
        padding: 1 2;
        overflow-y: auto;
    }
    #inspector.hidden {
        display: none;
    }
    TrustScreen, IntervalScreen, QuitScreen {
        align: center middle;
    }
    #trust-dialog, #interval-dialog, #quit-dialog {
        width: 90;
        max-width: 95%;
        height: auto;
        max-height: 80%;
        border: thick $warning;
        background: $surface;
        padding: 1 2;
    }
    #interval-dialog, #quit-dialog {
        width: 60;
        border: thick $accent;
    }
    #trust-commands {
        max-height: 14;
        height: auto;
        margin: 1 0;
    }
    #trust-note {
        color: $text-muted;
    }
    .dialog-buttons {
        height: auto;
        align-horizontal: center;
        margin-top: 1;
    }
    .dialog-buttons Button {
        margin: 0 2;
    }
    """

    BINDINGS: ClassVar = [
        Binding("f5,r", "run_cell", "Run cell"),
        Binding("f6,A", "run_all", "Run all"),
        Binding("e", "edit_interval", "Every…"),
        Binding("i", "toggle_inspector", "Inspector"),
        Binding("t", "trust", "Trust"),
        Binding("ctrl+s", "save", "Save"),
        Binding("q", "request_quit", "Quit"),
    ]

    def __init__(
        self,
        sheet: Sheet,
        *,
        timeout: float = executor.DEFAULT_TIMEOUT,
        autorun: bool = True,
    ) -> None:
        super().__init__()
        self.sheet = sheet
        self.timeout = timeout
        self.autorun = autorun
        self.trusted = False
        self.dirty = False
        self._editing: str | None = None
        # NOTE: must not be named `_timers` — MessagePump owns that attribute
        self._cell_timers: list = []
        self._queue: asyncio.Queue[set[str] | None] = asyncio.Queue()

    # ------------------------------------------------------------- layout

    def compose(self) -> ComposeResult:
        yield Static(id="topbar")
        yield FormulaBar(
            placeholder="literal · = formula · ! shell command", id="formula-bar"
        )
        with Horizontal(id="body"):
            yield SheetGrid(id="grid")
            yield Inspector(id="inspector")
        yield Footer()

    def on_mount(self) -> None:
        self.grid.setup_for(self.sheet)
        self.grid.focus()
        self._sync_cursor()
        self._update_status()
        self.run_worker(self._recalc_worker(), exclusive=False)
        if self.autorun:
            self._prompt_trust()

    @property
    def grid(self) -> SheetGrid:
        return self.query_one(SheetGrid)

    @property
    def formula_bar(self) -> FormulaBar:
        return self.query_one(FormulaBar)

    @property
    def inspector(self) -> Inspector:
        return self.query_one(Inspector)

    # ------------------------------------------------------- trust & recalc

    def _prompt_trust(self) -> None:
        commands = [(c.addr, c.payload) for c in self.sheet.shell_cells()]
        if not commands:
            self.trusted = True
            self.queue_recalc(None)
            self._update_status()
            return

        def decided(run: bool | None) -> None:
            self.trusted = bool(run)
            if self.trusted:
                self._rebuild_timers()
                self.queue_recalc(None)
            else:
                self.notify(
                    "Browse-only mode — press t to trust and run this sheet.",
                    severity="warning",
                )
            self._update_status()

        self.push_screen(TrustScreen(self.sheet.title, commands), decided)

    def queue_recalc(self, addrs: set[str] | None) -> None:
        self._queue.put_nowait(addrs)

    async def _recalc_worker(self) -> None:
        while True:
            addrs = await self._queue.get()
            while not self._queue.empty():
                extra = self._queue.get_nowait()
                addrs = None if (addrs is None or extra is None) else addrs | extra
            cwd = self.sheet.path.parent if self.sheet.path else None
            try:
                await engine.recalc(
                    self.sheet,
                    addrs,
                    timeout=self.timeout,
                    cwd=cwd,
                    allow_shell=self.trusted,
                    on_cell_start=self._cell_changed,
                    on_cell_done=self._cell_changed,
                )
            except Exception as exc:
                self.notify(f"Recalc failed: {exc}", severity="error", timeout=10)
            self._update_status()

    def _cell_changed(self, cell) -> None:
        try:
            grid = self.grid
        except NoMatches:
            return
        grid.refresh_addr(cell.addr, cell)
        if cell.addr == grid.cursor_addr:
            self._sync_cursor(update_bar=False)
        self._update_status()

    def _rebuild_timers(self) -> None:
        for timer in self._cell_timers:
            timer.stop()
        self._cell_timers.clear()
        if not self.trusted:
            return
        for cell in self.sheet.cells.values():
            if cell.every and cell.kind is CellKind.SHELL:
                self._cell_timers.append(
                    self.set_interval(cell.every, partial(self.queue_recalc, {cell.addr}))
                )

    # ------------------------------------------------------------ editing

    def on_data_table_cell_highlighted(self, event) -> None:
        self._sync_cursor()

    def on_data_table_cell_selected(self, event) -> None:
        self._begin_edit(self.grid.addr_at(event.coordinate))

    def _sync_cursor(self, update_bar: bool = True) -> None:
        try:
            grid, bar, inspector = self.grid, self.formula_bar, self.inspector
        except NoMatches:
            return  # a late event during shutdown
        addr = grid.cursor_addr
        cell = self.sheet.get(addr)
        if update_bar and self._editing is None and not bar.has_focus:
            bar.value = cell.source if cell else ""
        reads = engine.cell_refs(cell) if cell else set()
        feeds = engine.dependents_map(self.sheet).get(addr, set())
        inspector.show_cell(addr, cell, reads, feeds)

    def _begin_edit(self, addr: str) -> None:
        self._editing = addr
        cell = self.sheet.get(addr)
        bar = self.formula_bar
        bar.value = cell.source if cell else ""
        bar.cursor_position = len(bar.value)
        bar.focus()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        if event.input.id != "formula-bar":
            return
        addr = self._editing or self.grid.cursor_addr
        self._editing = None
        cell = self.sheet.set_source(addr, event.value)
        self.dirty = True
        self._rebuild_timers()
        self.grid.refresh_addr(addr, self.sheet.get(addr))
        if cell.kind is CellKind.SHELL and not self.trusted:
            self.notify(
                "Shell cells don't run in browse-only mode — press t to trust.",
                severity="warning",
            )
        self.queue_recalc({addr})
        self.grid.focus()
        self._sync_cursor()

    def on_formula_bar_cancelled(self) -> None:
        self._editing = None
        self.grid.focus()
        self._sync_cursor()

    # ------------------------------------------------------------ actions

    def action_run_cell(self) -> None:
        self.queue_recalc({self.grid.cursor_addr})

    def action_run_all(self) -> None:
        self.queue_recalc(None)

    def action_trust(self) -> None:
        if self.trusted:
            self.notify("Sheet is already trusted.")
        else:
            self._prompt_trust()

    def action_toggle_inspector(self) -> None:
        self.inspector.toggle_class("hidden")

    def action_edit_interval(self) -> None:
        addr = self.grid.cursor_addr
        cell = self.sheet.get(addr)
        if cell is None or cell.kind is not CellKind.SHELL:
            self.notify("Auto-refresh applies to shell cells.", severity="warning")
            return
        current = persist.format_every(cell.every) if cell.every else ""

        def decided(value: str | None) -> None:
            if value is None:
                return
            try:
                cell.every = persist.parse_every(value) if value.strip() else None
            except SheetError as exc:
                self.notify(str(exc), severity="error")
                return
            self.dirty = True
            self._rebuild_timers()
            self._sync_cursor()
            self._update_status()

        self.push_screen(IntervalScreen(addr, current), decided)

    def action_save(self) -> None:
        try:
            path = persist.save_sheet(self.sheet)
        except SheetError as exc:
            self.notify(str(exc), severity="error")
            return
        self.dirty = False
        self._update_status()
        self.notify(f"Saved {path.name}")

    def action_request_quit(self) -> None:
        if not self.dirty:
            self.exit()
            return

        def decided(choice: str) -> None:
            if choice == "quit-save":
                self.action_save()
                self.exit()
            elif choice == "quit-discard":
                self.exit()

        self.push_screen(QuitScreen(), decided)

    # ------------------------------------------------------------- status

    def _update_status(self) -> None:
        running = sum(
            1 for c in self.sheet.cells.values() if c.state is CellState.RUNNING
        )
        errors = sum(1 for c in self.sheet.cells.values() if c.state is CellState.ERROR)
        parts = [self.sheet.title]
        if self.sheet.path:
            parts.append(self.sheet.path.name)
        parts.append(f"{len(self.sheet.cells)} cells")
        parts.append("trusted" if self.trusted else "browse-only")
        if running:
            parts.append(f"⟳ {running} running")
        if errors:
            parts.append(f"✗ {errors} errors")
        if self.dirty:
            parts.append("● unsaved")
        self.query_one("#topbar", Static).update("  ·  ".join(parts))
