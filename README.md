# Spellsheet

**A reactive terminal spreadsheet where every cell is a live shell command.**

[![CI](https://github.com/kanishkg91/spellsheet/actions/workflows/ci.yml/badge.svg)](https://github.com/kanishkg91/spellsheet/actions/workflows/ci.yml)
![Python 3.11+](https://img.shields.io/badge/python-3.11+-blue)
![License: MIT](https://img.shields.io/badge/license-MIT-green)
![Built with Textual](https://img.shields.io/badge/TUI-Textual-purple)

![Spellsheet running a release dashboard](docs/hero.svg)

Spreadsheets are the world's most successful programming model. The shell is
the world's most powerful environment. Spellsheet fuses them:

- A cell can be a **literal** (`42`), a **formula** (`= SUM(A1:A9)`), or a
  **shell command** (`! git status --porcelain`).
- A command's stdout becomes its cell's value. Other cells reference it — in
  formulas by address, in commands with `{B5}` interpolation.
- Spellsheet derives the **dependency graph** automatically. Change one cell
  and everything downstream re-executes in topological order. Spreadsheet
  recalc — except recalc means *process execution*.
- Cells can **auto-refresh** (`every = "5s"`), turning any sheet into a live
  dashboard.
- Sheets are **plain TOML files**: diffable, committable, shareable. And they
  run **headless** — the dashboard you edit interactively doubles as a cron
  job, CI step, or data pipeline.

<details>
<summary><b>🙋 Not a programmer? Click here for the plain-English version.</b></summary>
<br>

You know Excel: a grid of boxes. A box can hold a number, or a formula like
`=A1+B1` — and when you change one box, every box connected to it updates
by itself. That automatic updating is the magic that made spreadsheets the
most-used "programming" tool on Earth.

**Spellsheet keeps that magic, but adds one new trick: a box can also hold a
question for your computer.** Things like *"what time is it?"*, *"how much
disk space is left?"*, *"did my files change today?"* The computer answers,
the answer appears in the box — and just like Excel, every box that uses
that answer updates on its own. Some boxes re-ask their question every few
seconds, so a sheet becomes a **live dashboard** that keeps itself current.

A few more things in normal words:

- **A sheet is just a small text file.** You can email it, back it up, or
  put it on GitHub like any document.
- **Nothing runs without your OK.** When you open a sheet, Spellsheet shows
  you the exact list of questions it wants to ask your computer and waits
  for you to click *Run sheet*. Until then, it's read-only.
- **It lives in the terminal** — that black window programmers use — but
  you drive it with arrow keys, Enter, and your mouse. If you can use
  Excel, you can poke around a Spellsheet.

Why people are excited by the idea: programmers normally glue commands
together by writing scripts — code files that take real programming skill.
Spellsheet turns that into *filling in a grid*, the same way spreadsheets
once turned accounting software into something anyone could use.

</details>

## Quickstart

```bash
git clone https://github.com/kanishkg91/spellsheet
cd spellsheet
pip install -e .          # or: uv pip install -e .

spellsheet new hello.sheet.toml   # create a starter sheet
spellsheet hello.sheet.toml       # open it in the TUI
```

Try the bundled examples:

```bash
spellsheet examples/system-monitor.sheet.toml   # live clock, disk, host info
spellsheet examples/git-dashboard.sheet.toml    # branch, dirty files, commits today
spellsheet run examples/pipeline.sheet.toml --trust --json   # headless dataflow
```

## The cell language

| You type | Kind | What happens |
|---|---|---|
| `hello` or `42` | literal | value is the text; numbers coerce for math |
| `= B2 * 1.08` | formula | evaluated instantly, no `eval()` — a whitelisted AST walker |
| `! git rev-parse --abbrev-ref HEAD` | shell | runs in your platform shell; stdout becomes the value |

**Interpolation** — shell cells reference other cells with `{A1}` (raw) or
`{A1:q}` (shell-quoted):

```
! curl -s {A1}/health | jq .status
```

**Formula functions** — `SUM` `AVG` `MIN` `MAX` `COUNT` `LEN` `LINES` `ROUND`
`ABS` `IF` `CONCAT`, plus ranges (`A1:A9`), arithmetic, comparisons, and
boolean logic. `LINES()` is the shell-native one: count the lines of a
command's output.

**Reactivity** — this is the whole trick:

```toml
[cells.B5]
source = "! git status --porcelain"   # raw porcelain output
every  = "10s"                        # re-runs every 10 seconds

[cells.C5]
source = "= LINES(B5)"                # number of dirty files

[cells.D5]
source = "= IF(C5 > 0, 'DIRTY', 'clean')"
```

When `B5` refreshes, `C5` and `D5` recompute automatically. Cells in the same
dependency generation run **concurrently**; failures mark dependents `#STALE`
instead of feeding them garbage; cycles are detected and pinned with
`#CYCLE` while the rest of the sheet keeps working.

## Sheets are pipelines

The same file runs without a terminal UI at all:

```bash
$ spellsheet run examples/pipeline.sheet.toml --trust
   A        B                                    C  D
1  n        12                                      samples
2  squares  1,4,9,16,25,36,49,64,81,100,121,144     3
3  sum      650                                     8
4  mean     54.17                                   21
5  verdict  chunky                                  32
```

`--json` emits every cell's value, state, exit code, and duration for
scripting. The process exits non-zero if any cell errored — so a sheet can
*be* your CI healthcheck. Shell commands run relative to the sheet's own
directory, so a sheet is self-contained wherever you invoke it from.

## Safety

Opening a sheet **never executes anything**. Spellsheet lists every shell
command in the file and asks once before the first run (headless mode
requires an explicit `--trust` flag). Untrusted sheets are fully browsable —
shell cells display their command, and anything you try to run shows
`#UNTRUSTED` instead of executing. Formulas can't escape either: they're
parsed into an AST and only arithmetic, comparisons, and the spreadsheet
functions above are allowed. No `eval`, no attribute access, no imports.

## How it works

```
edit B1 ──▶ extract refs ──▶ dependency DAG ──▶ affected subgraph
                                                     │
        ┌────────────────────────────────────────────┘
        ▼
  topological generations:  [B2, B3]  →  [C5]  →  [D5]
        │                    (run concurrently)
        ▼
  shell cells spawn async subprocesses · formulas evaluate inline
  every completion repaints its cell · failures cascade as #STALE
```

The core is ~600 lines of dependency-graph engine
([engine.py](src/spellsheet/engine.py),
[formulas.py](src/spellsheet/formulas.py)) with no TUI imports — the
terminal app ([tui/](src/spellsheet/tui)) and the headless runner
([runner.py](src/spellsheet/runner.py)) are both thin clients over it.

## Why not…

| Tool | What it has | What it lacks |
|---|---|---|
| `watch`, viddy | live re-running | composition — one command, no dataflow between commands |
| `make`, task runners | dependency DAG over commands | liveness, values flowing between nodes, an interactive grid |
| sc-im, visidata | terminal spreadsheet | shell commands as first-class cells |
| Jupyter, marimo, Observable | reactive cells | shell-native, terminal-native, single plain-text file |

## Keyboard reference

| Key | Action |
|---|---|
| arrows | move around the grid |
| `Enter` | edit the current cell in the formula bar |
| `Esc` | cancel the edit |
| `F5` / `r` | re-run the current cell |
| `F6` / `Shift+A` | re-run the whole sheet |
| `e` | set a cell's auto-refresh interval |
| `i` | toggle the inspector (full output, stderr, timing, graph edges) |
| `t` | trust the sheet (allow shell execution) |
| `Ctrl+S` | save |
| `q` | quit (prompts if unsaved) |

## Roadmap

- File-watch triggers (`on_change = "src/**"`) — re-run cells when files change
- Spill ranges — one command's lines filling a column
- CSV import into a rectangle of literal cells
- Remote cells (`! ssh host ...` sugar with connection reuse)
- Multi-sheet workbooks

## Development

```bash
pip install -e ".[dev]"
pytest -q          # 88 tests: engine, formulas, executor, persistence, CLI, TUI
ruff check .
python scripts/make_screenshot.py   # regenerate docs/hero.svg deterministically
```

---

*This repository — concept, design, code, tests, examples, and this README —
was built end-to-end by [Claude](https://claude.com/claude-code) (Fable 5) in
a single session.*

MIT © 2026 Kanishk Mahajan
