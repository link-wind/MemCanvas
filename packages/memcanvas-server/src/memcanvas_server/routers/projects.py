from __future__ import annotations

import asyncio
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Annotated, Any

from fastapi import (
    APIRouter,
    File,
    Form,
    HTTPException,
    Response,
    UploadFile,
)
from memcanvas.domain.errors import InvalidReferenceError
from memcanvas.domain.models import NodeRef
from memcanvas.engine.artifacts import load_workspace_repo_root
from memcanvas.engine.code_symbols import query_symbol_impact
from memcanvas.engine.export_backup import (
    MAX_BACKUP_BYTES,
    create_workspace_backup_zip,
    restore_workspace_backup_zip,
    safe_download_stem,
)
from memcanvas.engine.memory import memory_file_path, read_workspace_memory, write_workspace_memory
from memcanvas.engine.repo_sync import (
    get_repo_status,
    read_workspace_meta,
)

from memcanvas_server.contracts import artifacts, workspace
from memcanvas_server.routers.common import (
    _ensure_canvas_role,
    _read_upload_limited,
)
from memcanvas_server.schemas import (
    BindRepoRequest,
    CodingPreferences,
    ImportRepoRequest,
    OpenWorkspaceRequest,
    UpdateCodingPreferencesRequest,
    UpdateMemoryRequest,
)
from memcanvas_server.state import ServerState

_MAX_BACKUP_UPLOAD_BYTES = MAX_BACKUP_BYTES + 2 * 1024 * 1024


def router(state: ServerState, workspace_change_lock: asyncio.Lock) -> APIRouter:
    from .project_api import router as project_router
    api = APIRouter()
    api.include_router(project_router(state, workspace_change_lock))

    @api.get(
        "/api/workspace", response_model=None, responses={200: {"model": workspace.WorkspaceInfo}}
    )
    def get_workspace() -> dict[str, Any]:
        return state.workspace_info()

    @api.get(
        "/api/workspace/tree",
        response_model=None,
        responses={200: {"model": workspace.WorkspaceTreeResponse}},
    )
    def get_workspace_tree(include_search: bool = False) -> dict[str, Any]:
        ws = state.workspace
        canvases_payload: list[dict[str, Any]] = []
        for cvs in ws.store.list_canvases():
            nodes = [n for n in ws.store.list_working_nodes(cvs.id) if n.status != "archived"]
            active_ids = {n.id for n in nodes}
            edges = []
            for e in ws.store.list_working_edges(cvs.id):
                if e.status != "active":
                    continue
                src = NodeRef.parse(e.src_ref)
                dst = NodeRef.parse(e.dst_ref)
                if (
                    src.canvas_id == cvs.id
                    and dst.canvas_id == cvs.id
                    and src.node_id in active_ids
                    and dst.node_id in active_ids
                ):
                    edges.append(
                        {
                            "id": e.id,
                            "src_id": src.node_id,
                            "dst_id": dst.node_id,
                            "relation": str(e.relation),
                        }
                    )
            canvases_payload.append(
                {
                    "id": cvs.id,
                    "title": cvs.title,
                    "description": cvs.description,
                    "working_rev": cvs.working_rev,
                    "latest_version": cvs.latest_version,
                    "nodes": [
                        {
                            "id": n.id,
                            "kind": n.kind,
                            "title": n.title,
                            "progress": n.progress,
                            "capsule_id": n.metadata.get("capsule_id"),
                            "attachment_count": len(n.attachments),
                            **(
                                {
                                    "content": n.content,
                                    "attachment_paths": [att.uri for att in n.attachments],
                                }
                                if include_search
                                else {}
                            ),
                        }
                        for n in nodes
                    ],
                    "edges": edges,
                }
            )
        return {"workspace": state.workspace_info(), "canvases": canvases_payload}

    @api.get("/api/workspace/activity")
    async def workspace_activity() -> dict[str, str]:
        async with workspace_change_lock:
            return state.run_manager.workspace_activity()

    async def drain_confirmed(confirmed: list[str]) -> None:
        activity = state.run_manager.workspace_activity()
        if set(activity) - set(confirmed):
            raise HTTPException(409, "Activity changed. Review active work before switching.")
        await state.run_manager.stop_workspace_runs()

    @api.post(
        "/api/workspace/open",
        response_model=None,
        responses={200: {"model": workspace.WorkspaceInfo}},
    )
    async def open_workspace(req: OpenWorkspaceRequest) -> dict[str, Any]:
        async with workspace_change_lock:
            target = await asyncio.to_thread(state.resolve_workspace_target, req.workspace_dir)
            await drain_confirmed(req.confirmed_activity)
            return await asyncio.to_thread(state.switch_workspace, target)

    @api.get(
        "/api/workspace/memory",
        response_model=None,
        responses={200: {"model": artifacts.WorkspaceMemory}},
    )
    def get_workspace_memory() -> dict[str, Any]:
        with state.repo_workspace() as (_, directory):
            path = memory_file_path(directory)
            return {
                "content": read_workspace_memory(directory, max_chars=None),
                "path": str(path),
                "exists": path.is_file(),
            }

    @api.put("/api/workspace/memory")
    def update_workspace_memory(req: UpdateMemoryRequest) -> dict[str, Any]:
        with state.repo_workspace() as (_, directory):
            path = write_workspace_memory(directory, req.content)
            return {"content": req.content, "path": str(path), "bytes": path.stat().st_size}

    @api.get("/api/workspace/coding-preferences")
    def get_coding_preferences() -> CodingPreferences:
        return state.coding_preferences()

    @api.put("/api/workspace/coding-preferences")
    def update_coding_preferences(req: UpdateCodingPreferencesRequest) -> CodingPreferences:
        return state.update_coding_preferences(req)

    @api.get("/api/workspace/backup")
    def backup_workspace() -> Response:
        with state.repo_workspace() as (ws, directory):
            filename = f"{safe_download_stem(directory.name, 'memcanvas')}_backup.zip"
            data = create_workspace_backup_zip(ws, state.workspace_dir)
        return Response(
            data,
            media_type="application/zip",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )

    @api.post(
        "/api/workspace/restore",
        response_model=None,
        responses={200: {"model": artifacts.RestoreWorkspaceResponse}},
    )
    async def restore_workspace(
        file: Annotated[UploadFile, File()],
        target_name: Annotated[str | None, Form()] = None,
        overwrite_current: Annotated[bool, Form()] = False,
    ) -> dict[str, Any]:
        data = await _read_upload_limited(file, _MAX_BACKUP_UPLOAD_BYTES)
        async with workspace_change_lock:
            if overwrite_current:
                active = dict(state.run_manager.workspace_activity())
                ws = state.workspace
                for row in ws.store._conn.execute(
                    "SELECT id FROM agent_runs WHERE status='running'"
                ).fetchall():
                    active.setdefault(row["id"], "running")
                for row in ws.store._conn.execute(
                    "SELECT id, status FROM plan_item_attempts "
                    "WHERE status IN ('running','claiming','uncertain')"
                ).fetchall():
                    active.setdefault(row["id"], row["status"])
                if active:
                    raise HTTPException(
                        status_code=409,
                        detail={
                            "reason": "active_runs_block_downgrade",
                            "message": (
                                "Cannot overwrite or downgrade workspace while unfinished "
                                "runs exist. Cancel or settle active runs first."
                            ),
                            "active": active,
                        },
                    )
            try:
                target = state.restore_target(target_name, overwrite_current)
                target.parent.mkdir(parents=True, exist_ok=True)
                with TemporaryDirectory(dir=target.parent, prefix=".memcanvas-upload-") as tmp:
                    staged = Path(tmp) / "workspace"
                    summary = await asyncio.to_thread(restore_workspace_backup_zip, data, staged)
                    sanitized = await asyncio.to_thread(state.sanitize_restored_metadata, staged)
                    for child in (staged / "projects").glob("prj_*"):
                        if child.is_dir():
                            flags = state.sanitize_restored_metadata(child)
                            sanitized = {k: value or flags[k] for k, value in sanitized.items()}
                    await state.run_manager.stop_workspace_runs()
                    info = await asyncio.to_thread(
                        state.activate_restored_workspace,
                        staged,
                        target,
                        overwrite_current=overwrite_current,
                    )
            except FileExistsError as exc:
                raise HTTPException(
                    status_code=409, detail="Restore target already exists."
                ) from exc
        return {**info, "file_count": summary["file_count"], **sanitized}

    @api.post(
        "/api/workspace/bind-repo",
        response_model=None,
        responses={200: {"model": workspace.WorkspaceInfo}},
    )
    def bind_repo(req: BindRepoRequest) -> dict[str, Any]:
        return state.bind_repo(**req.model_dump())

    @api.post(
        "/api/workspace/import-repo",
        response_model=None,
        responses={200: {"model": workspace.ImportRepoResponse}},
    )
    async def import_repo(req: ImportRepoRequest) -> dict[str, Any]:
        async with workspace_change_lock:
            await drain_confirmed(req.confirmed_activity)
            return await asyncio.to_thread(
                state.import_repo_workspace, **req.model_dump(exclude={"confirmed_activity"})
            )

    @api.get(
        "/api/workspace/code-symbols",
        response_model=None,
        responses={200: {"model": artifacts.CodeSymbolsImpactResponse}},
    )
    async def get_code_symbols(
        file_path: str | None = None,
        symbol: str | None = None,
        max_depth: int = 2,
    ) -> dict[str, Any]:
        depth = max(0, min(4, max_depth))
        with state.repo_workspace() as (_, directory):
            repo_root = load_workspace_repo_root(directory)
            if repo_root is None:
                return {
                    "repo_bound": False,
                    "repo_root": None,
                    "file_path": file_path,
                    "symbol_name": symbol,
                    "matched_symbols": [],
                    "direct_imports": [],
                    "direct_importers": [],
                    "transitive_importers": [],
                    "affected_files": [],
                    "total_files_indexed": 0,
                    "total_symbols": 0,
                    "truncated": False,
                }
            meta = read_workspace_meta(directory)
            repo_cfg = meta.get("repo") if isinstance(meta.get("repo"), dict) else {}
            ignored = repo_cfg.get("ignored_globs")
            ignored_globs = [str(g) for g in ignored] if isinstance(ignored, list) else None
        try:
            impact = await asyncio.to_thread(
                query_symbol_impact,
                repo_root,
                file_path=file_path,
                symbol_name=symbol,
                ignored_globs=ignored_globs,
                max_depth=depth,
            )
        except ValueError as exc:
            raise InvalidReferenceError(str(exc)) from exc
        return {"repo_bound": True, **impact}

    @api.get(
        "/api/workspace/repo-status",
        response_model=None,
        responses={200: {"model": workspace.RepoStatusResponse}},
    )
    def repo_status(canvas_id: str | None = None) -> dict[str, Any]:
        with state.repo_workspace() as (ws, directory):
            scope_ids = (
                [canvas_id]
                if canvas_id is not None
                else [canvas.id for canvas in ws.store.list_canvases()]
            )
            for cid in scope_ids:
                _ensure_canvas_role(ws, "human", cid, "read")
            return get_repo_status(ws, directory, canvas_id=canvas_id)

    return api
