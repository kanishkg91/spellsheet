import asyncio

from spellsheet import engine
from spellsheet.model import Cell, CellState, Sheet


def make_sheet(**cells) -> Sheet:
    sheet = Sheet()
    for addr, source in cells.items():
        sheet.set_source(addr, source)
    return sheet


def recalc(sheet, changed=None, **kwargs):
    asyncio.run(engine.recalc(sheet, changed, **kwargs))


def test_cell_refs():
    assert engine.cell_refs(Cell("C1", "= A1 + SUM(B1:B3)")) == {"A1", "B1", "B2", "B3"}
    assert engine.cell_refs(Cell("C1", "! echo {A1} {b2:q}")) == {"A1", "B2"}
    assert engine.cell_refs(Cell("C1", "plain text")) == set()


def test_dependents_and_affected():
    sheet = make_sheet(A1="1", B1="= A1 + 1", C1="= B1 + 1", D1="independent")
    deps = engine.dependents_map(sheet)
    assert deps["A1"] == {"B1"}
    assert deps["B1"] == {"C1"}
    assert engine.affected(sheet, {"A1"}) == {"A1", "B1", "C1"}
    assert engine.affected(sheet, {"D1"}) == {"D1"}


def test_topo_generations_order():
    sheet = make_sheet(A1="1", A2="2", B1="= A1 + A2", C1="= B1 * 2")
    generations, blocked = engine.topo_generations(sheet, set(sheet.cells))
    assert blocked == set()
    assert generations == [["A1", "A2"], ["B1"], ["C1"]]


def test_cycle_detection():
    sheet = make_sheet(A1="= B1", B1="= A1", C1="= A1", D1="fine")
    cycles = engine.find_cycles(sheet)
    assert cycles == {"A1", "B1"}


def test_recalc_formula_chain():
    sheet = make_sheet(A1="5", B1="= A1 * 2", C1="= B1 + 1")
    recalc(sheet)
    assert sheet.cells["B1"].value == "10"
    assert sheet.cells["C1"].value == "11"
    assert sheet.cells["C1"].state is CellState.OK


def test_recalc_partial_only_touches_dependents():
    sheet = make_sheet(A1="5", B1="= A1 * 2", Z9="= 1 + 1")
    recalc(sheet)
    sheet.cells["Z9"].value = "sentinel"  # would be overwritten by a full recalc
    sheet.set_source("A1", "6")
    recalc(sheet, {"A1"})
    assert sheet.cells["B1"].value == "12"
    assert sheet.cells["Z9"].value == "sentinel"


def test_recalc_marks_cycles_and_downstream():
    sheet = make_sheet(A1="= B1", B1="= A1", C1="= A1", D1="fine")
    recalc(sheet)
    assert sheet.cells["A1"].error == "#CYCLE"
    assert sheet.cells["B1"].error == "#CYCLE"
    assert sheet.cells["C1"].state is CellState.STALE
    assert sheet.cells["D1"].value == "fine"


def test_recalc_shell_chain():
    sheet = make_sheet(
        A1="7",
        B1='! python -c "print({A1} * 3)"',
        C1="= B1 + 1",
    )
    recalc(sheet)
    assert sheet.cells["B1"].value == "21"
    assert sheet.cells["B1"].exit_code == 0
    assert sheet.cells["B1"].duration is not None
    assert sheet.cells["C1"].value == "22"


def test_recalc_parallel_shell_cells():
    sheet = make_sheet(
        A1='! python -c "print(1)"',
        A2='! python -c "print(2)"',
        A3="= A1 + A2",
    )
    recalc(sheet)
    assert sheet.cells["A3"].value == "3"


def test_failed_shell_marks_dependents_stale():
    sheet = make_sheet(
        A1='! python -c "import sys; sys.exit(3)"',
        B1="= A1",
    )
    recalc(sheet)
    assert sheet.cells["A1"].state is CellState.ERROR
    assert sheet.cells["A1"].error == "#EXIT 3"
    assert sheet.cells["B1"].state is CellState.STALE


def test_untrusted_sheets_never_execute():
    sheet = make_sheet(A1="! echo should-not-run", B1="= A1")
    recalc(sheet, allow_shell=False)
    assert sheet.cells["A1"].error == "#UNTRUSTED"
    assert sheet.cells["A1"].value == ""
    assert sheet.cells["B1"].state is CellState.STALE


def test_clearing_a_cell_recomputes_dependents():
    sheet = make_sheet(A1="5", B1="= A1 + 1")
    recalc(sheet)
    assert sheet.cells["B1"].value == "6"
    sheet.set_source("A1", "")  # cell is deleted from the sheet
    recalc(sheet, {"A1"})
    assert sheet.cells["B1"].value == "1"  # empty ref coerces to '' -> treated as missing


def test_callbacks_fire():
    sheet = make_sheet(A1="1", B1="= A1")
    done = []
    recalc(sheet, on_cell_done=lambda c: done.append(c.addr))
    assert set(done) == {"A1", "B1"}
