"""Poll external workspace changes and drain live sessions on shutdown."""

from __future__ import annotations

import asyncio
import logging
import sqlite3
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress

from fastapi import FastAPI

from memcanvas_server.orchestration.coordinator import Coordinator
from memcanvas_server.state import ServerState

_LOGGER = logging.getLogger(__name__)


def workspace_lifespan(
    state: ServerState,
    coordinator: Coordinator,
    workspace_change_lock: asyncio.Lock,
    event_poll_interval: float,
):
    async def poll_workspace_events() -> None:
        while True:
            await asyncio.sleep(event_poll_interval)
            try:
                async with workspace_change_lock:
                    coordinator.poll()
            except Exception:
                _LOGGER.exception("Plan reconciliation failed")
            # Preserve events written before the first client connects.
            if state.hub.has_clients:
                try:
                    await asyncio.to_thread(state.poll_external_events)
                except sqlite3.Error:
                    _LOGGER.exception("Failed to poll workspace events")

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        state.hub.bind_loop(asyncio.get_running_loop())
        poll_task = asyncio.create_task(poll_workspace_events())
        try:
            yield
        finally:
            poll_task.cancel()
            try:
                with suppress(asyncio.CancelledError):
                    await poll_task
            finally:
                await state.run_manager.stop_workspace_runs()
                state.close()

    return lifespan
