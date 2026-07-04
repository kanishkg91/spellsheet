import asyncio

from spellsheet.model import Sheet
from spellsheet.tui.app import SpellsheetApp
from spellsheet.tui.grid import SheetGrid


async def wait_for(pilot, predicate, tries=40):
    for _ in range(tries):
        await pilot.pause(0.05)
        if predicate():
            return True
    return False


def test_tui_launch_edit_and_reactive_recompute():
    async def go():
        sheet = Sheet(title="smoke")
        sheet.set_source("A1", "2")
        sheet.set_source("B1", "= A1 * 10")
        app = SpellsheetApp(sheet)
        async with app.run_test(size=(120, 36)) as pilot:
            await pilot.pause()
            grid = app.query_one(SheetGrid)
            assert grid.row_count >= 20
            assert grid.n_cols >= 8

            # no shell cells -> auto-trusted -> initial recalc computes B1
            assert await wait_for(pilot, lambda: sheet.cells["B1"].value == "20")

            # edit A1 through the formula bar: B1 recomputes reactively
            app._begin_edit("A1")
            app.formula_bar.value = "7"
            await pilot.press("enter")
            assert await wait_for(pilot, lambda: sheet.cells["B1"].value == "70")
            assert app.dirty is True

    asyncio.run(go())


def test_tui_untrusted_shell_never_runs():
    async def go():
        sheet = Sheet(title="danger")
        sheet.set_source("A1", "! echo pwned")
        sheet.set_source("B1", "= A1")
        app = SpellsheetApp(sheet)
        async with app.run_test(size=(120, 36)) as pilot:
            await pilot.pause()
            # the trust modal is up — decline it
            await pilot.click("#trust-browse")
            await pilot.pause()
            assert app.trusted is False

            app.queue_recalc(None)
            assert await wait_for(
                pilot, lambda: sheet.cells["A1"].error == "#UNTRUSTED"
            )
            assert sheet.cells["A1"].value == ""  # nothing executed

    asyncio.run(go())


def test_tui_trusting_a_sheet_with_refresh_timers():
    # regression: clicking "Run sheet" on a sheet with `every` cells used to
    # crash the app (our timer list clobbered MessagePump._timers)
    async def go():
        sheet = Sheet(title="live")
        sheet.set_source("A1", '! python -c "print(41 + 1)"')
        sheet.cells["A1"].every = 60.0  # long interval; only the initial run matters
        sheet.set_source("B1", "= A1 + 0")
        app = SpellsheetApp(sheet)
        async with app.run_test(size=(120, 36)) as pilot:
            await pilot.pause()
            await pilot.click("#trust-run")
            await pilot.pause()
            assert app.trusted is True
            assert len(app._cell_timers) == 1
            assert await wait_for(pilot, lambda: sheet.cells["B1"].value == "42")
            assert app._exception is None  # the app is still alive

    asyncio.run(go())


def test_tui_browse_mode_does_not_autorun():
    async def go():
        sheet = Sheet(title="quiet")
        sheet.set_source("A1", "= 1 + 1")
        app = SpellsheetApp(sheet, autorun=False)
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            assert app.trusted is False
            assert sheet.cells["A1"].value == ""  # no recalc queued

    asyncio.run(go())
