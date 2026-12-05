"""Server runtime state, workspace manager, and thread-safe WebSocket EventHub."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

from fastapi import WebSocket
from memcanvas.domain.models import EventRecord
from memcanvas.runtime.gateway import ProviderGateway
from memcanvas.workspace import MemCanvasWorkspace

from memcanvas_server.run_manager import RunManager


class WebSocketEventHub:
    """Bridges synchronous SQLiteStore event callbacks onto FastAPI WebSocket subscribers."""

    def __init__(self) -> None:
        self._clients: set[WebSocket] = set()
        self._loop: asyncio.AbstractEventLoop | None = None

    def bind_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop

    async def connect(self, ws: WebSocket) -> None:
        await ws.accept()
        self._clients.add(ws)

    def disconnect(self, ws: WebSocket) -> None:
        self._clients.discard(ws)

    def publish_sync(self, event: EventRecord) -> None:
        if not self._clients or self._loop is None or self._loop.is_closed():
            return
        payload = event.model_dump_json()
        self._loop.call_soon_threadsafe(self._schedule_broadcast, payload)

    def publish_raw(self, payload_obj: dict[str, Any]) -> None:
        if not self._clients or self._loop is None or self._loop.is_closed():
            return
        payload = json.dumps(payload_obj, ensure_ascii=False)
        self._loop.call_soon_threadsafe(self._schedule_broadcast, payload)

    def _schedule_broadcast(self, payload: str) -> None:
        asyncio.create_task(self._broadcast(payload))

    async def _broadcast(self, payload: str) -> None:
        dead: list[WebSocket] = []
        for ws in list(self._clients):
            try:
                await ws.send_text(payload)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self._clients.discard(ws)


class ServerState:
    """Manages active local workspace directory, SQLite MemCanvasWorkspace, and ProviderGateway."""

    def __init__(
        self,
        workspace_dir: str | Path,
        *,
        auth_token: str | None = None,
        providers_toml: str | Path | None = None,
    ) -> None:
        self.auth_token = auth_token
        self.hub = WebSocketEventHub()
        if providers_toml and Path(providers_toml).exists():
            self.gateway = ProviderGateway.from_toml(providers_toml)
        elif Path("providers.local.toml").exists():
            self.gateway = ProviderGateway.from_toml("providers.local.toml")
        else:
            self.gateway = ProviderGateway()
        self.workspace_dir: Path = Path(workspace_dir).expanduser().resolve()
        self.workspace: MemCanvasWorkspace = self._open_workspace(self.workspace_dir)
        self.run_manager = RunManager(self)

    def _open_workspace(self, directory: Path) -> MemCanvasWorkspace:
        directory.mkdir(parents=True, exist_ok=True)
        (directory / "corpus").mkdir(exist_ok=True)
        (directory / "artifacts").mkdir(exist_ok=True)
        meta_file = directory / "workspace.json"
        if not meta_file.exists():
            meta = {"name": directory.name, "schema_version": 1, "default_actor": "human"}
            meta_file.write_text(json.dumps(meta, indent=2), encoding="utf-8")

        ws = MemCanvasWorkspace(directory / "memcanvas.db")
        ws.store.subscribe_events(self.hub.publish_sync)
        return ws

    def switch_workspace(self, new_dir: str | Path) -> dict[str, Any]:
        target = Path(new_dir).expanduser().resolve()
        old = self.workspace
        self.workspace = self._open_workspace(target)
        self.workspace_dir = target
        old.close()
        return self.workspace_info()

    def workspace_info(self) -> dict[str, Any]:
        canvases = self.workspace.store.list_canvases()
        capsules = self.workspace.store.list_capsules()
        return {
            "workspace_dir": str(self.workspace_dir),
            "name": self.workspace_dir.name,
            "canvas_count": len(canvases),
            "capsule_count": len(capsules),
        }

    def close(self) -> None:
        self.workspace.close()
