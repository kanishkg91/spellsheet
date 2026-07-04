"""Spellsheet: a reactive terminal spreadsheet where every cell is a live shell command.

Cells hold literals, spreadsheet formulas (``= SUM(A1:A9)``), or shell
commands (``! git status --porcelain``). Spellsheet derives the dependency
graph between cells and re-executes downstream cells whenever an input
changes — spreadsheet recalculation, where recalc means process execution.
"""

__version__ = "0.1.0"
