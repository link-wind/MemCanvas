"""Server runtime state, workspace manager, and thread-safe WebSocket EventHub."""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import threading
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from fastapi import WebSocket
from memcanvas.domain.errors import InvalidReferenceError, PermissionDeniedError
from memcanvas.domain.models import EventRecord
from memcanvas.engine.artifacts import default_allowed_code_roots, load_workspace_repo_root
from memcanvas.engine.export_backup import safe_download_stem
from memcanvas.engine.repo_sync import (
    RepoBindingConfig,
    bind_workspace_repo,
    read_workspace_meta,
    write_workspace_meta,
)
from memcanvas.runtime.gateway import ProviderGateway
from memcanvas.workspace import MemCanvasWorkspace
from pydantic import ValidationError

from memcanvas_server.coding.adapters import validate_cli_override
from memcanvas_server.run_manager import RunManager
from memcanvas_server.schemas import (
    CodingPreferences,
    ConfigureProviderRequest,
    UpdateCodingPreferencesRequest,
)

_REPO_PREFERENCES = (
    "preferred_coding_agent",
    "default_execution_mode",
    "auto_sync_drift_after_code_run",
)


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
        if providers_toml or env_providers:
            self.providers_toml = Path(providers_toml or env_providers).expanduser()
        elif Path("providers.local.toml").exists():
            self.providers_toml = Path("providers.local.toml").absolute()
        else:
            self.providers_toml = home_providers
        self.gateway = (
            ProviderGateway.from_toml(self.providers_toml)
            if self.providers_toml.exists() else ProviderGateway()
        )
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

    def configure_provider(self, request: ConfigureProviderRequest) -> dict[str, Any]:
        self.gateway.configure_provider(
            request.name,
            adapter=request.adapter,
            base_url=request.base_url,
            api_key=request.api_key,
            api_key_env=request.api_key_env,
            clear_api_key=request.clear_api_key,
            persist_to=self.providers_toml if request.persist else None,
        )
        return self.gateway.provider_summary(request.name)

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

    def restore_target(self, name: str | None, overwrite_current: bool) -> Path:
        if overwrite_current:
            if self.workspaces_root.is_relative_to(self.workspace_dir):
                raise PermissionDeniedError(message="Cannot overwrite the workspaces root.")
            return self.workspace_dir
        timestamp = datetime.now(UTC).strftime("%Y%m%d_%H%M%S")
        default = f"restored_{timestamp}_{uuid.uuid4().hex[:8]}"
        target = self.workspaces_root / safe_download_stem(name or "", default)
        if target.exists() or target.is_symlink():
            raise FileExistsError(target)
        return target

    def sanitize_restored_metadata(self, staging: Path) -> dict[str, bool]:
        meta = read_workspace_meta(staging)
        repo_cleared = False
        cli_cleared = False
        if "repo" in meta and meta["repo"] is not None:
            try:
                binding = RepoBindingConfig.model_validate(meta["repo"])
                root = Path(binding.root).expanduser()
                repo = root.resolve()
                self._require_repo_in_scope(staging)
                if not root.is_absolute() or repo == repo.parent or (
                    not self.allow_any_workspace and not repo.is_relative_to(self.workspaces_root)
                ):
                    raise PermissionDeniedError(message="Restored repository is outside scope.")
            except (PermissionDeniedError, ValidationError, OSError, ValueError, RuntimeError):
                meta.pop("repo")
                repo_cleared = True

        preferences = meta.get("coding_preferences")
        if isinstance(preferences, dict) and preferences.get("cli_overrides"):
            # Imported metadata must never choose a local executable on its own.
            preferences.pop("cli_overrides")
            cli_cleared = True
        self._coding_preferences(meta)
        if repo_cleared or cli_cleared:
            write_workspace_meta(staging, meta)
        return {"repo_binding_cleared": repo_cleared, "cli_overrides_cleared": cli_cleared}

    def activate_restored_workspace(
        self, staging: Path, target: Path, *, overwrite_current: bool
    ) -> dict[str, Any]:
        """Activate the validated workspace and roll back if its database fails to open."""
        with self._switch_lock:
            old, old_dir = self.workspace, self.workspace_dir
            old_seq = self._last_synced_seq
            previous = None
            if overwrite_current:
                old.close()
            try:
                if overwrite_current:
                    previous = target.parent / f".memcanvas-previous-{uuid.uuid4().hex}"
                    target.rename(previous)
                elif target.exists() or target.is_symlink():
                    raise FileExistsError(target)
                staging.rename(target)
                opened = None
                try:
                    opened = self._open_workspace(target)
                    info = self._workspace_info(opened, target)
                except Exception:
                    if opened is not None:
                        opened.close()
                    target.rename(staging)
                    raise
            except Exception:
                if overwrite_current:
                    if previous is not None and previous.exists():
                        previous.rename(target)
                    self.workspace = self._open_workspace(old_dir)
                self._last_synced_seq = old_seq
                raise

            self.workspace, self.workspace_dir = opened, target
            self._hybrid_embedder = None
            self.run_manager.cancel_all_runs(clear_finished=True)
            if not overwrite_current:
                old.close()
            if previous is not None:
                shutil.rmtree(previous, ignore_errors=True)
            self.hub.publish_raw({"event_type": "workspace.switched", "payload": info})
            return info

    def _discover_known_workspaces(self, directory: Path) -> list[dict[str, str]]:
        discovered: dict[str, dict[str, str]] = {}
        try:
            for child in sorted(self.workspaces_root.iterdir()):
                if not child.is_dir() or child.name.startswith(".memcanvas-previous-"):
                    continue
                resolved = child.resolve()
                if not resolved.is_relative_to(self.workspaces_root) or resolved == resolved.parent:
                    continue
                if (resolved / "memcanvas.db").exists() or (resolved / "workspace.json").exists():
                    key = str(resolved)
                    discovered[key] = {"name": resolved.name, "workspace_dir": key}
        except OSError:
            pass
        cur = str(directory)
        discovered.setdefault(cur, {"name": directory.name, "workspace_dir": cur})
        return sorted(discovered.values(), key=lambda item: item["name"].lower())

    def workspace_info(self) -> dict[str, Any]:
        with self._switch_lock:
            return self._workspace_info(self.workspace, self.workspace_dir)

    def _workspace_info(self, workspace: MemCanvasWorkspace, directory: Path) -> dict[str, Any]:
        repo = read_workspace_meta(directory).get("repo")
        repo_root = load_workspace_repo_root(directory)
        return {
            "workspace_dir": str(directory),
            "name": directory.name,
            "canvas_count": len(workspace.store.list_canvases()),
            "capsule_count": len(workspace.store.list_capsules()),
            "hierarchy_edges": workspace.store.list_active_hierarchy_edges(),
            "canvas_stats": workspace.store.list_canvas_stats(),
            "workspaces_root": str(self.workspaces_root),
            "known_workspaces": self._discover_known_workspaces(directory),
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

    @staticmethod
    def _coding_preferences(meta: dict[str, Any]) -> CodingPreferences:
        repo = meta.get("repo")
        values = (
            {key: repo[key] for key in _REPO_PREFERENCES if key in repo}
            if isinstance(repo, dict) else {}
        )
        stored = meta.get("coding_preferences")
        if isinstance(stored, dict):
            values.update(stored)
        try:
            return CodingPreferences.model_validate(values)
        except ValidationError as exc:
            raise InvalidReferenceError("Invalid workspace coding preferences.") from exc

    def coding_preferences(self) -> CodingPreferences:
        with self._switch_lock:
            return self._coding_preferences(read_workspace_meta(self.workspace_dir))

    def update_coding_preferences(
        self, request: UpdateCodingPreferencesRequest
    ) -> CodingPreferences:
        with self._switch_lock:
            meta = read_workspace_meta(self.workspace_dir)
            current = self._coding_preferences(meta)
            changes = request.model_dump(exclude_none=True)
            if request.cli_overrides is not None:
                changes["cli_overrides"] = {
                    agent: validate_cli_override(path)
                    for agent, path in request.cli_overrides.items()
                }
            preferences = current.model_copy(update=changes)
            values = preferences.model_dump(mode="json")
            meta["coding_preferences"] = values
            if isinstance(meta.get("repo"), dict):
                meta["repo"].update({key: values[key] for key in _REPO_PREFERENCES})
            write_workspace_meta(self.workspace_dir, meta)
            return preferences

    def allowed_code_roots(self) -> list[Path]:
        self._require_repo_in_scope(self.workspace_dir)
        return default_allowed_code_roots(self.workspace_dir) or [self.workspace_dir]

    def close(self) -> None:
        with self._switch_lock:
            self._closed = True
            self.run_manager.cancel_all_runs(clear_finished=True)
            self._hybrid_embedder = None
            self.workspace.close()
