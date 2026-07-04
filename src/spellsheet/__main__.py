"""Command-line interface.

- ``spellsheet SHEET``            open a sheet in the TUI
- ``spellsheet run SHEET``        execute headless (requires --trust for shell cells)
- ``spellsheet new SHEET``        create a starter sheet
"""

from __future__ import annotations

import argparse
import asyncio
import sys

from . import executor, persist, runner
from .model import SheetError

SUBCOMMANDS = {"open", "run", "new"}


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="spellsheet",
        description="A reactive terminal spreadsheet where every cell is a live shell command.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_open = sub.add_parser("open", help="open a sheet in the TUI (the default command)")
    p_open.add_argument("sheet", help="path to a .sheet.toml file")
    p_open.add_argument(
        "--timeout", type=float, default=executor.DEFAULT_TIMEOUT,
        help="per-cell timeout in seconds (default: %(default)s)",
    )

    p_run = sub.add_parser("run", help="run the whole sheet once, headless")
    p_run.add_argument("sheet", help="path to a .sheet.toml file")
    p_run.add_argument("--json", action="store_true", help="emit results as JSON")
    p_run.add_argument(
        "--trust", action="store_true",
        help="allow the sheet's shell commands to execute",
    )
    p_run.add_argument(
        "--timeout", type=float, default=executor.DEFAULT_TIMEOUT,
        help="per-cell timeout in seconds (default: %(default)s)",
    )

    p_new = sub.add_parser("new", help="create a starter sheet")
    p_new.add_argument("sheet", help="path for the new .sheet.toml file")
    p_new.add_argument("--title", help="sheet title (default: derived from filename)")

    return parser


def _cmd_open(args: argparse.Namespace) -> int:
    from .tui.app import SpellsheetApp  # deferred: keep headless use TUI-free

    sheet = persist.load_sheet(args.sheet)
    app = SpellsheetApp(sheet, timeout=args.timeout)
    app.run()
    return 0


def _cmd_run(args: argparse.Namespace) -> int:
    sheet = persist.load_sheet(args.sheet)
    shell_cells = sheet.shell_cells()
    if shell_cells and not args.trust:
        print(
            f"'{sheet.title}' contains {len(shell_cells)} shell command(s):\n",
            file=sys.stderr,
        )
        for cell in shell_cells:
            print(f"  {cell.addr:>4}  {cell.payload}", file=sys.stderr)
        print(
            "\nNothing was executed. Re-run with --trust to allow execution.",
            file=sys.stderr,
        )
        return 2
    asyncio.run(runner.run_sheet(sheet, timeout=args.timeout))
    print(runner.to_json(sheet) if args.json else runner.format_table(sheet))
    errors = runner.error_count(sheet)
    if errors:
        print(f"\n{errors} cell(s) in error state", file=sys.stderr)
        return 1
    return 0


def _cmd_new(args: argparse.Namespace) -> int:
    path = persist.create_sheet(args.sheet, title=args.title)
    print(f"created {path} — open it with: spellsheet {path}")
    return 0


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    # `spellsheet mysheet.toml` is shorthand for `spellsheet open mysheet.toml`
    if argv and argv[0] not in SUBCOMMANDS and not argv[0].startswith("-"):
        argv.insert(0, "open")
    args = _build_parser().parse_args(argv)
    try:
        if args.command == "open":
            return _cmd_open(args)
        if args.command == "run":
            return _cmd_run(args)
        return _cmd_new(args)
    except FileNotFoundError as exc:
        print(f"spellsheet: {exc}", file=sys.stderr)
        return 1
    except SheetError as exc:
        print(f"spellsheet: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
