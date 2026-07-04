import pytest

from spellsheet.model import Sheet, SheetError
from spellsheet.persist import (
    create_sheet,
    format_every,
    load_sheet,
    parse_every,
    save_sheet,
)


def test_parse_every():
    assert parse_every(None) is None
    assert parse_every("5s") == 5.0
    assert parse_every("2m") == 120.0
    assert parse_every("1h") == 3600.0
    assert parse_every("250ms") == 0.25
    assert parse_every("1.5s") == 1.5
    assert parse_every(7) == 7.0
    assert parse_every("10") == 10.0
    assert parse_every(0) is None


@pytest.mark.parametrize("bad", ["fast", "5x", "s5", "-3s"])
def test_parse_every_rejects_garbage(bad):
    with pytest.raises(SheetError):
        parse_every(bad)


def test_format_every_roundtrip():
    for text in ["5s", "90s", "2m", "1h", "1.5s"]:
        assert format_every(parse_every(text)) == text


def test_load_save_roundtrip(tmp_path):
    sheet = Sheet(title="Roundtrip")
    sheet.set_source("A1", "label")
    sheet.set_source("B1", "! echo hi")
    sheet.cells["B1"].every = 10.0
    sheet.set_source("C2", "= LEN(B1)")

    path = tmp_path / "rt.sheet.toml"
    save_sheet(sheet, path)
    loaded = load_sheet(path)

    assert loaded.title == "Roundtrip"
    assert set(loaded.cells) == {"A1", "B1", "C2"}
    assert loaded.cells["B1"].source == "! echo hi"
    assert loaded.cells["B1"].every == 10.0
    assert loaded.cells["C2"].source == "= LEN(B1)"

    # saving the loaded sheet again produces identical bytes (stable diffs)
    path2 = tmp_path / "rt2.sheet.toml"
    save_sheet(loaded, path2)
    assert path.read_text(encoding="utf-8") == path2.read_text(encoding="utf-8")


def test_load_rejects_bad_addresses(tmp_path):
    path = tmp_path / "bad.toml"
    path.write_text('[cells.NOPE]\nsource = "x"\n', encoding="utf-8")
    with pytest.raises(SheetError):
        load_sheet(path)


def test_load_rejects_missing_source(tmp_path):
    path = tmp_path / "bad.toml"
    path.write_text('[cells.A1]\nevery = "5s"\n', encoding="utf-8")
    with pytest.raises(SheetError, match="source"):
        load_sheet(path)


def test_load_rejects_invalid_toml(tmp_path):
    path = tmp_path / "bad.toml"
    path.write_text("not [ toml", encoding="utf-8")
    with pytest.raises(SheetError, match="TOML"):
        load_sheet(path)


def test_default_title_from_filename(tmp_path):
    path = tmp_path / "my-dash.sheet.toml"
    path.write_text('[cells.A1]\nsource = "x"\n', encoding="utf-8")
    assert load_sheet(path).title == "my-dash"


def test_create_sheet_refuses_overwrite(tmp_path):
    path = tmp_path / "new.sheet.toml"
    create_sheet(path)
    loaded = load_sheet(path)
    assert loaded.cells  # template has starter cells
    with pytest.raises(SheetError, match="exists"):
        create_sheet(path)


def test_save_without_path_raises():
    with pytest.raises(SheetError):
        save_sheet(Sheet())
