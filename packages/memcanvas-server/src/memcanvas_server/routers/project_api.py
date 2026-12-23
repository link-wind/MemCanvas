"""Registration and opening share one SQLite transaction with the initial conversation."""
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, HTTPException
from memcanvas.domain.errors import InvalidReferenceError, PermissionDeniedError
from memcanvas.engine.repo_sync import bind_workspace_repo
from memcanvas.storage.project_repo import ownership, project, project_scope, register
from pydantic import BaseModel, Field
from typing_extensions import TypedDict

from memcanvas_server.bot_home import HomeRequest, bot_home
from memcanvas_server.contracts.canvas import EdgeModel, NodeModel
from memcanvas_server.contracts.workspace import CanvasModel
from memcanvas_server.routers import memory_governance, memory_items
from memcanvas_server.schemas import CreateCanvasRequest


class ProjectMemory(TypedDict):
    canvas: CanvasModel
    nodes: list[NodeModel]
    edges: list[EdgeModel]


class Project(BaseModel):
    id: str
    name: str
    kind: Literal["folder", "git", "virtual"]
    root_path: str | None
    archived: bool
    default_canvas_id: str | None
    created_at: str
    updated_at: str


class AdoptAnswer(BaseModel):
    run_id: str
    content: str = Field(min_length=1, max_length=1200)


class Receipt(BaseModel):
    node_id: str
    version: int


class RegisterProject(BaseModel, extra="forbid"):
    root_path: str = Field(min_length=1)
    name: str | None = None


def open_project(state, pid=None, registration=None):
    with state._switch_lock:
        ws = state.workspace
        with ws.store.transaction() as db:
            if registration:
                root = Path(registration.root_path).expanduser().resolve()
                if root == root.parent or not (
                    state.allow_any_workspace or root.is_relative_to(state.workspaces_root)
                ):
                    raise PermissionDeniedError(message="Project outside workspace roots")
                if not root.is_dir():
                    raise InvalidReferenceError("Select an existing directory")
                existing = db.execute(
                    "SELECT id FROM projects WHERE root_path=? AND archived=0", (str(root),)
                ).fetchone()
                pid = existing[0] if existing else register(
                    db, (registration.name or "").strip() or root.name, str(root), "folder"
                )
                with project_scope(pid):
                    directory = state.project_dir
                    directory.mkdir(parents=True, exist_ok=True)
                    binding = bind_workspace_repo(directory, root)
                    state.record_binding(binding)
            item = project(db, pid)
            with project_scope(item["id"]):
                cid = item["default_canvas_id"]
                if not cid:
                    cid = ws.canvas.create_canvas("human", item["name"]).id
                if ownership(db, cid) != item["id"]:
                    raise HTTPException(409, "Invalid project graph")
                bot_home(ws, cid, HomeRequest(workspace_dir=str(state.workspace_dir)),
                         prefs=state.coding_preferences())
                return project(db, item["id"])


def router(state, lock):
    api = APIRouter(prefix="/api/projects")
    api.include_router(memory_governance.router(state, project=True))
    api.include_router(memory_items.router(state, project=True))

    @api.get("")
    def projects() -> list[Project]:
        return [dict(row) for row in state.workspace.store._conn.execute(
            "SELECT * FROM projects WHERE archived=0 ORDER BY rowid"
        )]

    @api.post("")
    async def create_project(req: RegisterProject) -> Project:
        async with lock:
            return open_project(state, registration=req)

    @api.get("/{project_id}")
    def detail(project_id: str) -> Project:
        return project(state.workspace.store._conn, project_id)

    @api.post("/{project_id}/switch")
    async def switch(project_id: str) -> Project:
        async with lock:
            return open_project(state, project_id)

    @api.get("/{project_id}/canvases")
    def graphs(project_id: str) -> list[CanvasModel]:
        return [c.model_dump(mode="json") for c in state.workspace.store.list_canvases()]

    @api.post("/{project_id}/canvases")
    def add_graph(project_id: str, req: CreateCanvasRequest) -> CanvasModel:
        return state.workspace.canvas.create_canvas(
            req.actor_id, req.title, canvas_id=req.canvas_id, description=req.description
        ).model_dump(mode="json")

    @api.get("/{project_id}/memory", response_model=None, responses={200: {"model": ProjectMemory}})
    def memory(project_id: str):
        ws = state.workspace
        cid = state.default_canvas(project_id)
        ws.scope.require("human", cid, "read")
        nodes = [n for n in ws.store.context_nodes(cid) if n.status == "active"]
        return {"canvas": ws.store.get_canvas(cid), "nodes": nodes,
                "edges": ws.store.context_edges(cid, {n.id for n in nodes})}

    @api.post("/{project_id}/memory")
    async def adopt(project_id: str, req: AdoptAnswer) -> Receipt:
        """Explicit human acceptance of the displayed excerpt, never a hidden suffix."""
        async with lock:
            ws = state.workspace
            with ws.store.transaction() as db:
                run = ws.runs.get_run(req.run_id)
                cid = run.canvas_id
                ws.scope.require("human", cid, "write")
                if ownership(db, cid) != project_id or run.status != "completed" or (
                    not req.content.strip() or run.final_answer[:1200] != req.content
                ):
                    raise HTTPException(409, "Review the completed answer first")
                prior = db.execute(
                    "SELECT id,version FROM snapshot_nodes WHERE canvas_id=? "
                    "AND json_extract(metadata_json,'$.adopted_run')=? ORDER BY version LIMIT 1",
                    (cid, run.id),
                ).fetchone()
                if prior:
                    return Receipt(node_id=prior[0], version=prior[1])
                node, rev = ws.canvas.upsert_node(
                    "human", cid, expected_rev=ws.store.get_canvas(cid).working_rev,
                    kind="decision", title=req.content.strip().splitlines()[0][:80],
                    content=req.content,
                    metadata={"adopted_run": run.id, "provenance": "human_decision"},
                )
                snapshot, _ = ws.canvas.commit_snapshot(
                    "human", cid, expected_rev=rev, commit_msg="Adopt reviewed answer"
                )
                return Receipt(node_id=node.id, version=snapshot.version)

    return api
