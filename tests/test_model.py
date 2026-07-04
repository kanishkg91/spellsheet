import pytest

from spellsheet.model import (
    Cell,
    CellKind,
    CellState,
    Sheet,
    SheetError,
    classify,
    coerce,
    col_to_index,
    expand_range,
    index_to_col,
    make_addr,
    parse_addr,
)


def test_col_conversion_roundtrip():
    for i in range(0, 800):
        assert col_to_index(index_to_col(i)) == i


def test_col_landmarks():
    assert index_to_col(0) == "A"
    assert index_to_col(25) == "Z"
    assert index_to_col(26) == "AA"
    assert index_to_col(27) == "AB"
    assert col_to_index("AZ") == 51


def test_parse_addr():
    assert parse_addr("A1") == (0, 0)
    assert parse_addr("b3") == (1, 2)
    assert parse_addr(" AA10 ") == (26, 9)
    assert make_addr(2, 4) == "C5"


@pytest.mark.parametrize("bad", ["", "1A", "A0", "A-1", "A1B", "$A$1", "hello"])
def test_parse_addr_rejects_garbage(bad):
    with pytest.raises(SheetError):
        parse_addr(bad)


def test_expand_range_normalizes_corners():
    assert expand_range("B2", "A1") == ["A1", "B1", "A2", "B2"]
    assert expand_range("C3", "C3") == ["C3"]


def test_classify():
    assert classify("") is CellKind.EMPTY
    assert classify("   ") is CellKind.EMPTY
    assert classify("42") is CellKind.LITERAL
    assert classify("= A1 + 1") is CellKind.FORMULA
    assert classify("! echo hi") is CellKind.SHELL


def test_payload_strips_marker():
    assert Cell("A1", "= A1 + 1").payload == "A1 + 1"
    assert Cell("A1", "! echo hi").payload == "echo hi"
    assert Cell("A1", "plain").payload == "plain"


def test_coerce():
    assert coerce("7") == 7
    assert coerce(" 3.5 ") == 3.5
    assert coerce("abc") == "abc"
    assert coerce("") == ""
    assert coerce(5) == 5


def test_sheet_set_source_and_bounds():
    sheet = Sheet()
    sheet.set_source("A1", "x")
    sheet.set_source("C4", "= A1")
    assert sheet.bounds() == (3, 4)
    assert sheet.value_of("A1") == "x"
    assert sheet.value_of("Z99") == ""


def test_sheet_drops_emptied_cells():
    sheet = Sheet()
    sheet.set_source("A1", "x")
    sheet.set_source("A1", "")
    assert sheet.get("A1") is None
    assert sheet.bounds() == (0, 0)


def test_display_states():
    cell = Cell("A1", "! boom")
    cell.state = CellState.ERROR
    cell.error = "#EXIT 1"
    assert cell.display() == "#EXIT 1"
    cell.state = CellState.STALE
    assert cell.display() == "#STALE"


def test_shell_cells_ordering():
    sheet = Sheet()
    sheet.set_source("B2", "! two")
    sheet.set_source("A1", "! one")
    sheet.set_source("C1", "literal")
    assert [c.addr for c in sheet.shell_cells()] == ["A1", "B2"]
