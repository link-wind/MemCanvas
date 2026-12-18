"""Server runtime state, workspace manager, and thread-safe WebSocket EventHub."""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import shutil
import threading
import uuid
from collections.abc import Iterator
from contextlib import contextmanager, nullcontext
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from fastapi import WebSocket
from memcanvas.domain.errors import InvalidReferenceError, PermissionDeniedError
from memcanvas.domain.models import EventRecord
from memcanvas.engine.artifacts import default_allowed_code_roots, load_workspace_repo_root
from memcanvas.engine.export_backup import safe_download_stem
from memcanvas.engine.repo_sync import (
    PROJECT_WORKSPACE_DIRNAME,
    RepoBindingConfig,
    bind_workspace_repo,
    ensure_project_workspace_gitignore,
    init_canvas_from_repo,
    read_workspace_meta,
    write_workspace_meta,
)
from memcanvas.runtime.gateway import ProviderGateway
from memcanvas.workspace import MemCanvasWorkspace
from pydantic import ValidationError

from memcanvas_server.coding.adapters import validate_cli_override
from memcanvas_server.file_lock import lock_exclusive
from memcanvas_server.run_manager import RunManager
from memcanvas_server.schemas import (
    CodingPreferences,
    ConfigureProviderRequest,
    UpdateCodingPreferencesRequest,
)

_REPO_PREFERENCES = (
    "preferred_coding_agent",
    "auto_sync_drift_after_code_run",
)


def _workspace_display_name(directory: Path) -> str:
    if directory.name == PROJECT_WORKSPACE_DIRNAME and directory.parent.name:
        return directory.parent.name
    return directory.name


class WebSocketEventHub:
    """Bridges synchronous SQLiteStore event callbacks onto FastAPI WebSocket subscribers."""

    def __init__(self) -> None:
        self._clients: set[WebSocket] = set()
        self._client_last_seq: dict[WebSocket, int] = {}
        self._loop: asyncio.AbstractEventLoop | None = None

    def bind_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop

    async def connect(
        self,
        ws: WebSocket,
        *,
        replay_events: list[EventRecord] | None = None,
        since_seq: int | None = None,
    ) -> None:
        await ws.accept()
        last_sent = since_seq if since_seq is not None else 0
        if replay_events:
            for event in replay_events:
                await ws.send_text(event.model_dump_json())
                if event.seq is not None and event.seq > last_sent:
                    last_sent = event.seq
        self._clients.add(ws)
        if since_seq is not None or replay_events:
            self._client_last_seq[ws] = last_sent

    def disconnect(self, ws: WebSocket) -> None:
        self._clients.discard(ws)
        self._client_last_seq.pop(ws, None)

    @property
    def has_clients(self) -> bool:
        return bool(self._clients)

    def publish_sync(self, event: EventRecord) -> None:
        if not self._clients or self._loop is None or self._loop.is_closed():
            return
        payload = event.model_dump_json()
        self._loop.call_soon_threadsafe(self._schedule_broadcast, payload, event.seq)

    def publish_raw(self, payload_obj: dict[str, Any]) -> None:
        if not self._clients or self._loop is None or self._loop.is_closed():
            return
        payload = json.dumps(payload_obj, ensure_ascii=False)
        self._loop.call_soon_threadsafe(self._schedule_broadcast, payload, None)

    def _schedule_broadcast(self, payload: str, seq: int | None = None) -> None:
        asyncio.create_task(self._broadcast(payload, seq=seq))

    async def _broadcast(self, payload: str, *, seq: int | None = None) -> None:
        dead: list[WebSocket] = []
        for ws in list(self._clients):
            if seq is not None:
                min_seq = self._client_last_seq.get(ws)
                if min_seq is not None and seq <= min_seq:
                    continue
            try:
                await ws.send_text(payload)
                if seq is not None and ws in self._client_last_seq:
                    self._client_last_seq[ws] = seq
            except Exception:
                dead.append(ws)
        for ws in dead:
            self._clients.discard(ws)
            self._client_last_seq.pop(ws, None)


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
        self._recent_workspaces: list[Path] = []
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
            meta = {
                "name": _workspace_display_name(directory),
                "schema_version": 1,
                "default_actor": "human",
            }
            write_workspace_meta(directory, meta)

        ws = MemCanvasWorkspace(directory / "memcanvas.db", local_owner_id="human")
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
        # If the user selects a project folder that contains `.memcanvas/`, open it directly.
        nested = target / PROJECT_WORKSPACE_DIRNAME
        if (
            target.is_dir()
            and not (target / "memcanvas.db").is_file()
            and not (target / "workspace.json").is_file()
            and not nested.is_symlink()
            and nested.is_dir()
            and ((nested / "memcanvas.db").is_file() or (nested / "workspace.json").is_file())
        ):
            resolved_nested = nested.resolve()
            if self.allow_any_workspace or resolved_nested.is_relative_to(self.workspaces_root):
                target = resolved_nested
        self._require_repo_in_scope(target)
        return target

    def _remember_recent_workspace(self, directory: Path) -> None:
        resolved = directory.resolve()
        self._recent_workspaces = [
            p for p in self._recent_workspaces if p != resolved
        ]
        self._recent_workspaces.insert(0, resolved)
        self._recent_workspaces = self._recent_workspaces[:12]

    def switch_workspace(self, new_dir: str | Path) -> dict[str, Any]:
        with self._switch_lock:
            target = self.resolve_workspace_target(new_dir)
            self.run_manager.cancel_all_runs(clear_finished=True)
            self._hybrid_embedder = None
            old = self.workspace
            self.workspace = self._open_workspace(target)
            self.workspace_dir = target
            self._remember_recent_workspace(target)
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

    @contextmanager
    def _lock_central_import(self) -> Iterator[None]:
        self.workspaces_root.mkdir(parents=True, exist_ok=True)
        with (self.workspaces_root / ".memcanvas-import.lock").open("a+b") as lock:
            lock_exclusive(lock)
            yield

    def _central_workspace_dir(self, repo: Path) -> Path:
        stem = safe_download_stem(repo.name, "project")
        digest = hashlib.sha256(os.fsencode(repo)).hexdigest()
        candidates = [
            self.workspaces_root / name
            for name in (stem, *(f"{stem}-{digest[:size]}" for size in (10, 20, 64)))
        ]
        first_free = None
        for candidate in candidates:
            if candidate.is_symlink():
                continue
            if not candidate.exists():
                first_free = first_free or candidate
                continue
            if candidate.is_dir() and load_workspace_repo_root(candidate) == repo:
                return candidate
        if first_free is None:
            raise InvalidReferenceError("Cannot assign a central workspace directory for the repo.")
        return first_free

    def import_repo_workspace(
        self,
        repo_root: str | Path,
        *,
        workspace_strategy: Literal["in_repo", "central"] = "in_repo",
        mode: Literal["auto", "new", "existing"] = "auto",
        title: str | None = None,
        write_agent_guides: bool = False,
        actor_id: str = "human",
    ) -> dict[str, Any]:
        """One-step onboarding: create/open `<repo>/.memcanvas/` (or central), bind & init."""
        try:
            repo = Path(repo_root).expanduser().resolve()
        except (OSError, RuntimeError, ValueError) as exc:
            raise InvalidReferenceError(f"Invalid repository path: {repo_root}") from exc
        if repo == repo.parent:
            raise PermissionDeniedError(message="Cannot import the filesystem root as a repo.")
        if not self.allow_any_workspace and not repo.is_relative_to(self.workspaces_root):
            raise PermissionDeniedError(
                message=f"Repository must be inside {self.workspaces_root}."
            )
        if not repo.is_dir():
            from memcanvas.domain.errors import NotFoundError

            raise NotFoundError(f"Repository directory does not exist: {repo}")

        if workspace_strategy == "in_repo":
            ws_dir = repo / PROJECT_WORKSPACE_DIRNAME
            if ws_dir.is_symlink():
                raise PermissionDeniedError(message=".memcanvas must be a local directory.")
            ws_dir = ws_dir.resolve()
            ensure_project_workspace_gitignore(ws_dir, repo)

        central = workspace_strategy == "central"
        with self._switch_lock, (self._lock_central_import() if central else nullcontext()):
            if central:
                ws_dir = self._central_workspace_dir(repo)
            self.run_manager.cancel_all_runs(clear_finished=True)
            self._hybrid_embedder = None
            old = self.workspace
            self.workspace = self._open_workspace(ws_dir)
            self.workspace_dir = ws_dir
            self._remember_recent_workspace(ws_dir)
            try:
                old.close()
            except Exception:
                pass

            binding = bind_workspace_repo(
                ws_dir,
                repo,
                allowed_repo_root=self.workspaces_root,
                allow_any_repo=self.allow_any_workspace,
            )
            target_canvas_id: str | None = None
            canvases = self.workspace.store.list_canvases()
            for cvs in canvases:
                nodes = self.workspace.store.list_working_nodes(cvs.id)
                if any(
                    n.status == "active" and n.metadata.get("repo_init_root") == str(repo)
                    for n in nodes
                ):
                    target_canvas_id = cvs.id
                    break
            if target_canvas_id is None and len(canvases) == 1:
                only = canvases[0]
                active_nodes = [
                    n for n in self.workspace.store.list_working_nodes(only.id)
                    if n.status != "archived"
                ]
                if not active_nodes:
                    target_canvas_id = only.id
            if target_canvas_id is not None and not self.workspace.scope.has_role(
                actor_id, target_canvas_id, "admin"
            ):
                self.workspace.scope.grant(actor_id, target_canvas_id, "admin")

            init_result = init_canvas_from_repo(
                self.workspace,
                ws_dir,
                actor_id,
                canvas_id=target_canvas_id,
                title=title or repo.name,
                mode=mode,
                write_agent_guides=write_agent_guides,
            )
            info = self.workspace_info()
            self.hub.publish_raw({"event_type": "workspace.switched", "payload": info})
            return {**info, **binding, "init": init_result}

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
            for sidecar in ("memcanvas.db-wal", "memcanvas.db-shm"):
                stale = staging / sidecar
                if stale.exists():
                    stale.unlink()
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
        discovered.setdefault(
            cur, {"name": _workspace_display_name(directory), "workspace_dir": cur}
        )
        if self.allow_any_workspace:
            for recent in self._recent_workspaces:
                if recent.is_dir() and (
                    (recent / "memcanvas.db").exists() or (recent / "workspace.json").exists()
                ):
                    key = str(recent)
                    discovered.setdefault(
                        key, {"name": _workspace_display_name(recent), "workspace_dir": key}
                    )
        return sorted(discovered.values(), key=lambda item: item["name"].lower())

    def workspace_info(self) -> dict[str, Any]:
        with self._switch_lock:
            return self._workspace_info(self.workspace, self.workspace_dir)

    def _workspace_info(self, workspace: MemCanvasWorkspace, directory: Path) -> dict[str, Any]:
        repo = read_workspace_meta(directory).get("repo")
        repo_root = load_workspace_repo_root(directory)
        return {
            "workspace_dir": str(directory),
            "name": _workspace_display_name(directory),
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
