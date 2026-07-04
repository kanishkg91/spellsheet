"""Dependency graph construction and reactive recalculation.

The engine turns a sheet into a DAG (cell -> cells it reads), schedules the
affected subgraph in topological generations, and recomputes each generation
in order. Shell cells within one generation run concurrently.
"""

from __future__ import annotations

import asyncio
from collections import deque
from collections.abc import Callable
from pathlib import Path

from . import executor, formulas
from .model import Cell, CellKind, CellState, Sheet

CellCallback = Callable[[Cell], None]


def cell_refs(cell: Cell) -> set[str]:
    """Addresses a cell reads, regardless of whether they exist yet."""
    kind = cell.kind
    if kind is CellKind.FORMULA:
        try:
            return formulas.extract_refs(cell.payload)
        except formulas.FormulaError:
            return set()
    if kind is CellKind.SHELL:
        return executor.extract_refs(cell.source)
    return set()


def build_deps(sheet: Sheet) -> dict[str, set[str]]:
    return {addr: cell_refs(cell) for addr, cell in sheet.cells.items()}


def dependents_map(sheet: Sheet) -> dict[str, set[str]]:
    """Reverse edges. Includes referenced addresses that hold no cell (yet),
    so clearing or creating a cell still reaches its dependents."""
    out: dict[str, set[str]] = {addr: set() for addr in sheet.cells}
    for addr, refs in build_deps(sheet).items():
        for ref in refs:
            out.setdefault(ref, set()).add(addr)
    return out


def affected(sheet: Sheet, changed: set[str]) -> set[str]:
    """``changed`` plus every transitive dependent that exists in the sheet."""
    dep_map = dependents_map(sheet)
    seen: set[str] = set()
    queue = deque(addr.upper() for addr in changed)
    while queue:
        addr = queue.popleft()
        if addr in seen:
            continue
        seen.add(addr)
        queue.extend(dep_map.get(addr, ()))
    return {addr for addr in seen if addr in sheet.cells}


def topo_generations(sheet: Sheet, nodes: set[str]) -> tuple[list[list[str]], set[str]]:
    """Kahn's algorithm by levels over ``nodes``.

    Dependencies outside ``nodes`` are treated as already satisfied. Returns
    ``(generations, blocked)`` where ``blocked`` are nodes that could not be
    scheduled because they sit in — or downstream of — a dependency cycle.
    """
    deps_all = build_deps(sheet)
    remaining = {n: {r for r in deps_all.get(n, set()) if r in nodes} for n in nodes}
    generations: list[list[str]] = []
    while remaining:
        ready = sorted(n for n, ds in remaining.items() if not ds)
        if not ready:
            break
        generations.append(ready)
        for n in ready:
            del remaining[n]
        for ds in remaining.values():
            ds.difference_update(ready)
    return generations, set(remaining)


def cycle_members(sheet: Sheet, blocked: set[str]) -> set[str]:
    """Which blocked nodes actually sit on a cycle (vs merely downstream of one)."""
    deps_all = build_deps(sheet)
    deps = {n: {r for r in deps_all.get(n, set()) if r in blocked} for n in blocked}
    members: set[str] = set()
    for start in blocked:
        seen: set[str] = set()
        stack = list(deps[start])
        while stack:
            node = stack.pop()
            if node == start:
                members.add(start)
                break
            if node in seen:
                continue
            seen.add(node)
            stack.extend(deps.get(node, ()))
    return members


def find_cycles(sheet: Sheet) -> set[str]:
    """All addresses participating in dependency cycles anywhere in the sheet."""
    _, blocked = topo_generations(sheet, set(sheet.cells))
    return cycle_members(sheet, blocked)


async def recalc(
    sheet: Sheet,
    changed: set[str] | None = None,
    *,
    timeout: float = executor.DEFAULT_TIMEOUT,
    cwd: str | Path | None = None,
    allow_shell: bool = True,
    on_cell_start: CellCallback | None = None,
    on_cell_done: CellCallback | None = None,
) -> None:
    """Recompute ``changed`` cells and everything downstream, in dependency order.

    ``changed=None`` recomputes the whole sheet. With ``allow_shell=False``
    (an untrusted sheet), shell cells are marked ``#UNTRUSTED`` instead of
    executing, and their dependents go stale.
    """
    targets = set(sheet.cells) if changed is None else affected(sheet, changed)
    generations, blocked = topo_generations(sheet, targets)
    cycles = cycle_members(sheet, blocked)

    for addr in blocked:
        cell = sheet.cells[addr]
        if addr in cycles:
            cell.state = CellState.ERROR
            cell.error = "#CYCLE"
        else:
            cell.state = CellState.STALE
        if on_cell_done:
            on_cell_done(cell)

    async def compute(cell: Cell) -> None:
        failed_dep = next(
            (
                ref
                for ref in cell_refs(cell)
                if (dep := sheet.get(ref)) is not None
                and dep.state in (CellState.ERROR, CellState.STALE)
            ),
            None,
        )
        if failed_dep is not None:
            cell.state = CellState.STALE
            if on_cell_done:
                on_cell_done(cell)
            return

        kind = cell.kind
        if kind is CellKind.SHELL:
            if not allow_shell:
                cell.state = CellState.ERROR
                cell.error = "#UNTRUSTED"
                if on_cell_done:
                    on_cell_done(cell)
                return
            cell.state = CellState.RUNNING
            if on_cell_start:
                on_cell_start(cell)
            command = executor.interpolate(cell.payload, sheet.value_of)
            result = await executor.run_shell(command, timeout=timeout, cwd=cwd)
            cell.stderr = result.stderr
            cell.exit_code = result.exit_code
            cell.duration = result.duration
            if result.timed_out:
                cell.state = CellState.ERROR
                cell.error = f"#TIMEOUT {timeout:g}s"
            elif result.exit_code != 0:
                cell.state = CellState.ERROR
                cell.error = f"#EXIT {result.exit_code}"
                cell.value = result.stdout.strip()
            else:
                cell.value = result.stdout.strip()
                cell.state = CellState.OK
                cell.error = None
        elif kind is CellKind.FORMULA:
            try:
                result_value = formulas.evaluate(cell.payload, sheet.value_of)
                cell.value = formulas.format_value(result_value)
                cell.state = CellState.OK
                cell.error = None
            except formulas.FormulaError as exc:
                cell.state = CellState.ERROR
                cell.error = f"#ERR {exc}"
        elif kind is CellKind.LITERAL:
            cell.value = cell.payload
            cell.state = CellState.OK
            cell.error = None
        else:  # EMPTY
            cell.value = ""
            cell.state = CellState.IDLE
            cell.error = None
        if on_cell_done:
            on_cell_done(cell)

    for generation in generations:
        cells = [sheet.cells[addr] for addr in generation]
        instant = [c for c in cells if c.kind is not CellKind.SHELL]
        shell = [c for c in cells if c.kind is CellKind.SHELL]
        for cell in instant:
            await compute(cell)
        if shell:
            await asyncio.gather(*(compute(cell) for cell in shell))
