"""Regenerate docs/hero.svg.

Builds a demo sheet with pre-baked results (nothing executes), renders the
app headless via Textual's test harness, and exports a pixel-perfect SVG.

Usage:  python scripts/make_screenshot.py
"""

from __future__ import annotations

import asyncio
from pathlib import Path

from spellsheet.model import CellState, Sheet
from spellsheet.tui.app import SpellsheetApp

OUT = Path(__file__).resolve().parent.parent / "docs" / "hero.svg"


def _bake(sheet: Sheet, addr: str, source: str, value: str, *, state=CellState.OK,
          error=None, exit_code=None, duration=None, every=None) -> None:
    cell = sheet.cell(addr)
    cell.source = source
    cell.value = value
    cell.state = state
    cell.error = error
    cell.exit_code = exit_code
    cell.duration = duration
    cell.every = every


def demo_sheet() -> Sheet:
    sheet = Sheet(title="release dashboard", path=Path("release.sheet.toml"))
    rows: list[tuple[str, str]] = [
        ("A1", "service"),
        ("A2", "branch"),
        ("A3", "version"),
        ("A4", "open PRs"),
        ("A5", "dirty files"),
        ("A6", "p95 latency"),
        ("A7", "tests"),
        ("A8", "backup host"),
    ]
    for addr, text in rows:
        _bake(sheet, addr, text, text)

    _bake(sheet, "B1", "api-gateway", "api-gateway")
    _bake(sheet, "B2", "! git rev-parse --abbrev-ref HEAD", "main",
          exit_code=0, duration=0.05)
    _bake(sheet, "B3", "! git describe --tags", "v2.4.1",
          exit_code=0, duration=0.07)
    _bake(sheet, "B4", "! gh pr list --json id --jq length", "",
          state=CellState.RUNNING, every=60.0)
    _bake(sheet, "B5", "! git status --porcelain",
          "M src/router.py\nM tests/test_router.py\n?? notes.md",
          exit_code=0, duration=0.11, every=10.0)
    _bake(sheet, "C5", "= LINES(B5)", "3")
    _bake(sheet, "D5", "= IF(C5 > 0, 'DIRTY', 'clean')", "DIRTY")
    _bake(sheet, "B6", "! curl -s localhost:9090/p95", "212",
          exit_code=0, duration=0.18, every=5.0)
    _bake(sheet, "C6", "= IF(B6 > 250, 'SLOW', 'ok')", "ok")
    _bake(sheet, "B7", "! pytest -q --tb=no", "312 passed in 4.21s",
          exit_code=0, duration=4.32)
    _bake(sheet, "B8", "! ssh backup-01 uptime", "",
          state=CellState.ERROR, error="#EXIT 255", exit_code=255, duration=3.02)
    _bake(sheet, "C8", "= IF(B8 == '', 'UNREACHABLE', 'up')", "",
          state=CellState.STALE)
    return sheet


async def main() -> None:
    app = SpellsheetApp(demo_sheet(), autorun=False)
    app.trusted = True
    async with app.run_test(size=(134, 33)) as pilot:
        await pilot.pause()
        app.grid.move_cursor(row=5, column=1)  # B6, a live shell cell
        await pilot.pause()
        svg = app.export_screenshot(title="spellsheet — release.sheet.toml")
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text(svg, encoding="utf-8")
    print(f"wrote {OUT} ({len(svg) // 1024} KiB)")


if __name__ == "__main__":
    asyncio.run(main())
