"""Process-tree teardown shared by stream, ACP and app-server runs."""

import asyncio
import atexit
import os
import signal
import subprocess
import time
from contextlib import suppress
from pathlib import Path

from .events import _discard_stdout

_PROCESS_GROUPS: set[int] = set()


def _kill_windows_tree(pid: int) -> None:
    system = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32"
    subprocess.run(
        [str(system / "taskkill.exe"), "/PID", str(pid), "/T", "/F"],
        creationflags=subprocess.CREATE_NO_WINDOW,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        timeout=5,
        check=False,
    )


@atexit.register
def _kill_remaining_process_groups() -> None:
    for pid in _PROCESS_GROUPS:
        with suppress(OSError, subprocess.TimeoutExpired):
            if os.name == "nt":
                _kill_windows_tree(pid)
            else:
                os.killpg(pid, signal.SIGKILL)


async def _signal_group(pid: int, sig: int) -> None:
    try:
        os.killpg(pid, sig)
    except PermissionError:
        # On macOS a group in the middle of exiting can briefly report EPERM.
        # Only ESRCH on a subsequent existence check means cleanup is complete.
        await asyncio.sleep(0.05)
        os.killpg(pid, 0)
        raise


async def _terminate_group(
    process: asyncio.subprocess.Process,
    *,
    os_module=os,
    kill_windows_tree=_kill_windows_tree,
) -> None:
    if os_module.name == "nt":
        if process.returncode is None:
            with suppress(OSError, subprocess.TimeoutExpired):
                await asyncio.to_thread(kill_windows_tree, process.pid)
            if process.returncode is None:
                with suppress(ProcessLookupError):
                    process.kill()
        await process.wait()
        return

    try:
        await _signal_group(process.pid, signal.SIGTERM)
    except ProcessLookupError:
        await process.wait()
        return

    # The group can outlive the parent, including children that inherited neither pipe.
    deadline = time.monotonic() + 2.0
    while time.monotonic() < deadline:
        try:
            await _signal_group(process.pid, 0)
        except ProcessLookupError:
            break
        await asyncio.sleep(0.05)
    else:
        with suppress(ProcessLookupError):
            await _signal_group(process.pid, signal.SIGKILL)
    await process.wait()


async def _finish_process(
    process: asyncio.subprocess.Process,
    stdin_task: asyncio.Task[None] | None,
    stderr_task: asyncio.Task[str],
    *,
    graceful: bool,
) -> str:
    assert process.stdout is not None and process.stdin is not None
    drain = asyncio.create_task(_discard_stdout(process.stdout))
    try:
        if stdin_task is None:
            process.stdin.close()
        if graceful:
            with suppress(TimeoutError):
                await asyncio.wait_for(process.wait(), timeout=0.3)
        await _terminate_group(process)
        if stdin_task is not None:
            await asyncio.gather(stdin_task, return_exceptions=True)
        else:
            with suppress(BrokenPipeError, ConnectionResetError):
                await process.stdin.wait_closed()
        (stderr,) = await asyncio.gather(stderr_task, return_exceptions=True)
        return stderr if isinstance(stderr, str) else ""
    finally:
        drain.cancel()
        await asyncio.gather(drain, return_exceptions=True)
        _PROCESS_GROUPS.discard(process.pid)
