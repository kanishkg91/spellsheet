"""Asynchronous shell execution and ``{REF}`` interpolation."""

from __future__ import annotations

import asyncio
import contextlib
import os
import re
import shlex
import signal
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

# {A1} interpolates a cell's value raw; {A1:q} shell-quotes it first.
INTERP_RE = re.compile(r"\{([A-Za-z]+[1-9][0-9]*)(:q)?\}")

DEFAULT_TIMEOUT = 30.0


@dataclass
class ExecResult:
    stdout: str = ""
    stderr: str = ""
    exit_code: int | None = None
    duration: float = 0.0
    timed_out: bool = False


def quote_arg(value: str) -> str:
    """Quote a value for the platform shell (cmd.exe on Windows, sh elsewhere)."""
    if sys.platform == "win32":
        return '"' + value.replace('"', '""') + '"'
    return shlex.quote(value)


def interpolate(command: str, resolver: Callable[[str], object]) -> str:
    """Replace ``{A1}`` / ``{A1:q}`` markers with referenced cell values."""

    def substitute(m: re.Match) -> str:
        value = str(resolver(m.group(1).upper()))
        return quote_arg(value) if m.group(2) else value

    return INTERP_RE.sub(substitute, command)


def extract_refs(command: str) -> set[str]:
    return {m.group(1).upper() for m in INTERP_RE.finditer(command)}


def _env() -> dict[str, str]:
    """The inherited environment, with the running interpreter's directory
    prepended to PATH so that ``python`` is always resolvable in shell cells,
    even on machines where Python isn't globally installed."""
    env = os.environ.copy()
    py_dir = str(Path(sys.executable).parent)
    env["PATH"] = py_dir + os.pathsep + env.get("PATH", "")
    return env


async def _kill_tree(proc: asyncio.subprocess.Process) -> None:
    """Kill the shell *and* its descendants — a plain kill() leaves the real
    command alive under the shell, and its open pipes would block wait()."""
    if sys.platform == "win32":
        killer = await asyncio.create_subprocess_exec(
            "taskkill", "/PID", str(proc.pid), "/T", "/F",
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL,
        )
        await killer.wait()
    else:
        try:
            os.killpg(proc.pid, signal.SIGKILL)  # new session => pgid == pid
        except (ProcessLookupError, PermissionError):
            with contextlib.suppress(ProcessLookupError):
                proc.kill()
    with contextlib.suppress(TimeoutError):
        await asyncio.wait_for(proc.wait(), 5)


async def run_shell(
    command: str,
    *,
    timeout: float = DEFAULT_TIMEOUT,
    cwd: str | Path | None = None,
) -> ExecResult:
    """Run one command through the platform shell and capture everything."""
    start = time.perf_counter()
    proc = await asyncio.create_subprocess_shell(
        command,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        cwd=str(cwd) if cwd else None,
        env=_env(),
        start_new_session=(sys.platform != "win32"),
    )
    try:
        stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout)
    except TimeoutError:
        duration = time.perf_counter() - start
        await _kill_tree(proc)
        return ExecResult(
            timed_out=True,
            exit_code=proc.returncode,
            duration=duration,
        )
    return ExecResult(
        stdout=stdout.decode("utf-8", errors="replace"),
        stderr=stderr.decode("utf-8", errors="replace"),
        exit_code=proc.returncode,
        duration=time.perf_counter() - start,
    )
