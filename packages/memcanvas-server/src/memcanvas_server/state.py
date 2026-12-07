"""Server runtime state, workspace manager, and thread-safe WebSocket EventHub."""

from __future__ import annotations

import asyncio
import json
import os
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Literal

from fastapi import WebSocket
from memcanvas.domain.errors import PermissionDeniedError
from memcanvas.domain.models import EventRecord
from memcanvas.engine.artifacts import default_allowed_code_roots, load_workspace_repo_root
from memcanvas.engine.repo_sync import (
    bind_workspace_repo,
    read_workspace_meta,
    write_workspace_meta,
)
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

    @property
    def has_clients(self) -> bool:
        return bool(self._clients)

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
        workspaces_root: str | Path | None = None,
        allow_any_workspace: bool = False,
    ) -> None:
        self.auth_token = auth_token
        self.hub = WebSocketEventHub()
        self._switch_lock = threading.RLock()
        self._closed = False
        self._hybrid_embedder: Any | None = None
        env_providers = os.environ.get("MEMCANVAS_PROVIDERS_TOML")
        home_providers = Path.home() / ".memcanvas" / "providers.toml"
        if providers_toml and Path(providers_toml).exists():
            self.gateway = ProviderGateway.from_toml(providers_toml)
        elif env_providers and Path(env_providers).expanduser().exists():
            self.gateway = ProviderGateway.from_toml(Path(env_providers).expanduser())
        elif Path("providers.local.toml").exists():
            self.gateway = ProviderGateway.from_toml("providers.local.toml")
        elif home_providers.exists():
            self.gateway = ProviderGateway.from_toml(home_providers)
        else:
            self.gateway = ProviderGateway()
        self.workspace_dir: Path = Path(workspace_dir).expanduser().resolve()
        if workspaces_root is None:
            workspaces_root = (
                os.environ.get("MEMCANVAS_WORKSPACES_ROOT") or self.workspace_dir.parent
            )
        self.workspaces_root = Path(workspaces_root).expanduser().resolve()
        self.allow_any_workspace = allow_any_workspace
        self._last_synced_seq: int
        self.workspace: MemCanvasWorkspace = self._open_workspace(self.workspace_dir)
        self.run_manager = RunManager(self)

    def _open_workspace(self, directory: Path) -> MemCanvasWorkspace:
        self._require_repo_in_scope(directory)
        directory.mkdir(parents=True, exist_ok=True)
        (directory / "corpus").mkdir(exist_ok=True)
        (directory / "artifacts").mkdir(exist_ok=True)
        meta_file = directory / "workspace.json"
        if not meta_file.exists():
            meta = {"name": directory.name, "schema_version": 1, "default_actor": "human"}
            write_workspace_meta(directory, meta)

        ws = MemCanvasWorkspace(directory / "memcanvas.db")
        try:
            ws.runs.recover_orphaned_runs()
            self._last_synced_seq = ws.store.latest_event_seq()
        except Exception:
            ws.close()
            raise
        ws.store.subscribe_events(lambda event: self._publish_workspace_event(ws, event))
        return ws

    def _publish_workspace_event(self, ws: MemCanvasWorkspace, event: EventRecord) -> None:
        with self._switch_lock:
            if self._closed or ws is not self.workspace:
                return
            # Only send the next contiguous event. The poller fills gaps in order,
            # so the shared cursor also deduplicates callbacks that arrive after it.
            if event.seq == self._last_synced_seq + 1:
                self._last_synced_seq += 1
                self.hub.publish_sync(event)

    def poll_external_events(self, limit: int = 200) -> list[EventRecord]:
        """Forward committed events not already published by the local callback."""
        with self._switch_lock:
            if self._closed:
                return []
            events = self.workspace.store.list_events(since_seq=self._last_synced_seq, limit=limit)
            for event in events:
                self.hub.publish_sync(event)
            if events:
                assert events[-1].seq is not None
                self._last_synced_seq = events[-1].seq
            return events

    def resolve_workspace_target(self, new_dir: str | Path) -> Path:
        target = Path(new_dir).expanduser().resolve()
        if target == target.parent:
            raise PermissionDeniedError(message="Cannot open the filesystem root as a workspace")
        if not self.allow_any_workspace and not target.is_relative_to(self.workspaces_root):
            raise PermissionDeniedError(
                message=f"Workspace must be inside workspaces_root: {self.workspaces_root}"
            )
        self._require_repo_in_scope(target)
        return target

    def switch_workspace(self, new_dir: str | Path) -> dict[str, Any]:
        with self._switch_lock:
            target = self.resolve_workspace_target(new_dir)
            self.run_manager.cancel_all_runs(clear_finished=True)
            self._hybrid_embedder = None
            old = self.workspace
            self.workspace = self._open_workspace(target)
            self.workspace_dir = target
            try:
                old.close()
            except Exception:
                pass
            if not self.workspace.store.list_canvases():
                starter = self.workspace.canvas.create_canvas(
                    "human",
                    "主架构画布",
                    description="新项目工作区初始架构画布",
                )
                self.workspace.scope.grant("human", starter.id, "admin")
            info = self.workspace_info()
            self.hub.publish_raw({"event_type": "workspace.switched", "payload": info})
            return info

    def _discover_known_workspaces(self) -> list[dict[str, str]]:
        discovered: dict[str, dict[str, str]] = {}
        try:
            for child in sorted(self.workspaces_root.iterdir()):
                if not child.is_dir():
                    continue
                resolved = child.resolve()
                if not resolved.is_relative_to(self.workspaces_root) or resolved == resolved.parent:
                    continue
                if (resolved / "memcanvas.db").exists() or (resolved / "workspace.json").exists():
                    key = str(resolved)
                    discovered[key] = {"name": resolved.name, "workspace_dir": key}
        except OSError:
            pass
        cur = str(self.workspace_dir)
        discovered.setdefault(cur, {"name": self.workspace_dir.name, "workspace_dir": cur})
        return sorted(discovered.values(), key=lambda item: item["name"].lower())

    def workspace_info(self) -> dict[str, Any]:
        canvases = self.workspace.store.list_canvases()
        capsules = self.workspace.store.list_capsules()
        repo = read_workspace_meta(self.workspace_dir).get("repo")
        repo_root = load_workspace_repo_root(self.workspace_dir)
        return {
            "workspace_dir": str(self.workspace_dir),
            "name": self.workspace_dir.name,
            "canvas_count": len(canvases),
            "capsule_count": len(capsules),
            "hierarchy_edges": self.workspace.store.list_active_hierarchy_edges(),
            "canvas_stats": self.workspace.store.list_canvas_stats(),
            "workspaces_root": str(self.workspaces_root),
            "known_workspaces": self._discover_known_workspaces(),
            "repo": repo if isinstance(repo, dict) else None,
            "repo_root": str(repo_root) if repo_root is not None else None,
        }

    def _require_repo_in_scope(self, directory: Path) -> None:
        repo_root = load_workspace_repo_root(directory)
        if (
            not self.allow_any_workspace
            and repo_root is not None
            and not repo_root.is_relative_to(self.workspaces_root)
        ):
            raise PermissionDeniedError(
                message=f"Bound repository must be inside {self.workspaces_root}."
            )

    @contextmanager
    def repo_workspace(self) -> Iterator[tuple[MemCanvasWorkspace, Path]]:
        """Keep a repo operation on the same workspace while it reads or writes."""
        with self._switch_lock:
            self._require_repo_in_scope(self.workspace_dir)
            yield self.workspace, self.workspace_dir

    def bind_repo(
        self,
        repo_root: str | Path | None,
        *,
        default_execution_mode: Literal["direct", "worktree"] | None = None,
        preferred_coding_agent: str | None = None,
        auto_sync_drift_after_code_run: bool | None = None,
        ignored_globs: list[str] | None = None,
    ) -> dict[str, Any]:
        with self._switch_lock:
            binding = bind_workspace_repo(
                self.workspace_dir,
                repo_root,
                allowed_repo_root=self.workspaces_root,
                allow_any_repo=self.allow_any_workspace,
                default_execution_mode=default_execution_mode,
                preferred_coding_agent=preferred_coding_agent,
                auto_sync_drift_after_code_run=auto_sync_drift_after_code_run,
                ignored_globs=ignored_globs,
            )
            info = self.workspace_info()
            self.hub.publish_raw({"event_type": "workspace.repo_updated", "payload": info})
            return {**info, **binding}

    def allowed_code_roots(self) -> list[Path]:
        self._require_repo_in_scope(self.workspace_dir)
        return default_allowed_code_roots(self.workspace_dir) or [self.workspace_dir]

    def close(self) -> None:
        with self._switch_lock:
            self._closed = True
            self.run_manager.cancel_all_runs(clear_finished=True)
            self._hybrid_embedder = None
            self.workspace.close()
