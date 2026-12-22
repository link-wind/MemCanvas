"""Import and restore operations sharing the server workspace switch lock."""

from __future__ import annotations

import hashlib
import os
import shutil
import uuid
from collections.abc import Iterator
from contextlib import contextmanager, nullcontext
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from memcanvas.domain.errors import InvalidReferenceError, PermissionDeniedError
from memcanvas.engine.artifacts import load_workspace_repo_root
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
from pydantic import ValidationError

from memcanvas_server.file_lock import lock_exclusive


class WorkspaceTransfer:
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
            self.record_binding(binding)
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
                    info = self.scoped_info(opened, target)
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
