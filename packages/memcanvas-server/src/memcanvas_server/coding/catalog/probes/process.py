"""Bounded, serial stdio for non-interactive CLI discovery."""

import asyncio
import json
import os
import tempfile
from contextlib import asynccontextmanager
from dataclasses import dataclass

from ...events import _discard_stdout
from ..identity import probe_env
from ..models import AgentModelOption

MAX_FRAME = 1 << 20
MAX_OUTPUT = 4 << 20
PROBE_TIMEOUT = 6.0


class ProbeError(RuntimeError):
    """Only stable, locally defined reason codes may cross the probe boundary."""


@dataclass
class Listing:
    models: list[AgentModelOption]
    configured_model: str | None = None
    configured_effort: str | None = None


class Reader:
    def __init__(self, stream):
        self.stream = stream
        self.remaining = MAX_OUTPUT

    def _bounded(self, data):
        self.remaining -= len(data)
        if self.remaining < 0 or len(data) > MAX_FRAME:
            raise ProbeError("output_limit")
        return data

    async def readline(self):
        try:
            return self._bounded(await self.stream.readline())
        except ValueError as exc:
            raise ProbeError("output_limit") from exc

    async def read(self, size):
        return self._bounded(await self.stream.read(size))


class Peer:
    def __init__(self, process, env):
        self.process = process
        self.stdin = process.stdin
        self.stdout = Reader(process.stdout)
        self.env = env
        self.diagnostic = bytearray()

    async def drain_errors(self, check_error=None):
        # Drain independently so a noisy app-server cannot block protocol replies.
        while chunk := await self.process.stderr.read(8192):
            self.diagnostic.extend(chunk[: 8192 - len(self.diagnostic)])
            if check_error:
                check_error(self.diagnostic.decode(errors="replace"))
            self.stdout.remaining -= len(chunk)
            if self.stdout.remaining < 0:
                return

    async def send(self, **message):
        self.stdin.write(json.dumps(message).encode() + b"\n")
        await self.stdin.drain()

    async def frames(self):
        while line := await self.stdout.readline():
            try:
                frame = json.loads(line)
            except ValueError:
                continue
            if isinstance(frame, dict):
                yield frame


async def _finish(process, errors):
    from ...runner import _terminate_group

    if errors:
        errors.cancel()
        await asyncio.gather(errors, return_exceptions=True)
    if process.stdin:
        process.stdin.close()
    # Protocol reader has stopped. Drain only during termination to unblock wait().
    drains = [
        asyncio.create_task(_discard_stdout(s)) for s in (process.stdout, process.stderr) if s
    ]
    try:
        await _terminate_group(process)
    finally:
        for task in drains:
            task.cancel()
        await asyncio.gather(*drains, return_exceptions=True)


@asynccontextmanager
async def isolated(driver, command, *, account=False, capture_error=False, check_error=None):
    from ...instances import agy_cli_env

    env = probe_env(driver)
    if "acp" not in command[1:3]:
        env = agy_cli_env(driver, env)
    stderr = asyncio.subprocess.PIPE if capture_error else asyncio.subprocess.DEVNULL
    if account and driver.account_stderr:
        stderr = asyncio.subprocess.STDOUT
    with tempfile.TemporaryDirectory(prefix="memcanvas-catalog-") as cwd:
        spawn = asyncio.create_task(
            asyncio.create_subprocess_exec(
                *command,
                cwd=cwd,
                env=env,
                limit=MAX_FRAME,
                start_new_session=os.name == "posix",
                stdin=asyncio.subprocess.PIPE
                if not account or driver.account_stdin
                else asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE,
                stderr=stderr,
            )
        )
        errors = None
        try:
            try:
                process = await asyncio.shield(spawn)
            except asyncio.CancelledError:
                process = await spawn
                raise
            peer = Peer(process, env)
            if capture_error:
                errors = asyncio.create_task(peer.drain_errors(check_error))
                peer.errors = errors
            yield peer
        finally:
            if spawn.done() and not spawn.cancelled() and not spawn.exception():
                cleanup = asyncio.create_task(_finish(spawn.result(), errors))
                try:
                    await asyncio.shield(cleanup)
                except asyncio.CancelledError:
                    await cleanup
                    raise
