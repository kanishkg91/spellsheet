import asyncio
import json

from spellsheet import runner
from spellsheet.__main__ import main
from spellsheet.model import Sheet
from spellsheet.persist import save_sheet


def build_sheet(tmp_path, cells, title="test"):
    sheet = Sheet(title=title)
    for addr, source in cells.items():
        sheet.set_source(addr, source)
    path = tmp_path / "t.sheet.toml"
    save_sheet(sheet, path)
    return path


def test_run_sheet_and_records(tmp_path):
    sheet = Sheet(title="calc")
    sheet.set_source("A1", "4")
    sheet.set_source("B1", "= A1 * A1")
    asyncio.run(runner.run_sheet(sheet))
    records = runner.to_records(sheet)
    assert records["title"] == "calc"
    assert records["cells"]["B1"]["value"] == "16"
    assert records["cells"]["B1"]["state"] == "ok"
    assert runner.error_count(sheet) == 0


def test_format_table():
    sheet = Sheet()
    sheet.set_source("A1", "x")
    sheet.set_source("B2", "y")
    sheet.cells["A1"].value = "x"
    sheet.cells["B2"].value = "y"
    table = runner.format_table(sheet)
    lines = table.splitlines()
    assert lines[0].split() == ["A", "B"]
    assert lines[1].startswith("1")
    assert "x" in lines[1]
    assert "y" in lines[2]


def test_format_table_empty():
    assert "empty" in runner.format_table(Sheet())


def test_cli_run_json(tmp_path, capsys):
    path = build_sheet(tmp_path, {"A1": "3", "B1": "= A1 + 1"})
    code = main(["run", str(path), "--json"])
    assert code == 0
    data = json.loads(capsys.readouterr().out)
    assert data["cells"]["B1"]["value"] == "4"


def test_cli_run_refuses_untrusted_shell(tmp_path, capsys):
    path = build_sheet(tmp_path, {"A1": "! echo hi"})
    code = main(["run", str(path)])
    captured = capsys.readouterr()
    assert code == 2
    assert "echo hi" in captured.err
    assert "--trust" in captured.err
    assert "hi" not in captured.out  # nothing executed


def test_cli_run_trusted_shell(tmp_path, capsys):
    path = build_sheet(tmp_path, {"A1": '! python -c "print(11 * 11)"', "B1": "= A1 + 0"})
    code = main(["run", str(path), "--trust", "--json"])
    assert code == 0
    data = json.loads(capsys.readouterr().out)
    assert data["cells"]["A1"]["value"] == "121"
    assert data["cells"]["B1"]["value"] == "121"


def test_cli_run_reports_errors(tmp_path, capsys):
    path = build_sheet(tmp_path, {"A1": "= 1 / 0"})
    code = main(["run", str(path), "--json"])
    assert code == 1
    captured = capsys.readouterr()
    assert "error state" in captured.err


def test_cli_new_and_missing_file(tmp_path, capsys):
    target = tmp_path / "fresh.sheet.toml"
    assert main(["new", str(target)]) == 0
    assert target.exists()
    assert main(["new", str(target)]) == 1  # refuses overwrite
    assert main(["run", str(tmp_path / "nope.toml")]) == 1
