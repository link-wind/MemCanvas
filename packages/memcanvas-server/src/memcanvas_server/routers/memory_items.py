"""Canvas and project routes share one authorized set of memory operations."""

import json
from contextlib import contextmanager
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException
from memcanvas.domain.errors import InvalidReferenceError, NotFoundError
from memcanvas.domain.models import utc_now
from memcanvas.engine.artifacts import (
    check_code_ref_drift,
    default_allowed_code_roots,
    load_workspace_repo_root,
)

from memcanvas_server.coding.auto_memory import (
    clear_matching,
    memory_metadata,
    normalized,
    save_node,
    unsafe,
)
from memcanvas_server.coding.ride_along import enqueue_memory, remove_pending_memory
from memcanvas_server.contracts.memory_items import (
    AddMemory,
    EditMemory,
    ForgetMemory,
    ForgetResult,
    ForgottenMemory,
    MemoryItems,
    RestoreResult,
    SavedMemory,
)


def _category(n):
    category = n.metadata.get("memory_category")
    if category in ("decision", "architecture", "constraint", "convention"):
        return category
    if n.metadata.get("constraint") or n.metadata.get("candidate_kind") == "constraint":
        return "constraint"
    return "architecture" if n.kind == "module" or n.metadata.get("architecture") else "decision"


def _item(n, directory):
    meta = n.metadata
    root = load_workspace_repo_root(directory) or directory
    roots = default_allowed_code_roots(directory)
    refs, drift = [], []
    for a in n.attachments:
        if a.type == "code_ref":
            refs.append(a.uri)
            if a.sha256 and check_code_ref_drift(a, base_dir=root, allowed_roots=roots)[
                "status"
            ] in ("stale", "missing"):
                drift.append(a.uri)
    files = meta.get("source_files")
    if isinstance(files, list):
        refs.extend(path for path in files if isinstance(path, str))
    if n.source_ref:
        refs.append(n.source_ref)
    auto = meta.get("auto_captured") is True or meta.get("provenance") == "auto_captured"
    analyzed = n.kind == "module" or meta.get("repo_init_root") or meta.get("repo_module_path")
    default = "code_analysis" if analyzed else "human_decision"
    return dict(
        id=n.id,
        title=n.title,
        content=n.content,
        kind=n.kind,
        category=_category(n),
        provenance=meta.get("provenance") or ("auto_captured" if auto else default),
        auto_captured=auto,
        source_run_id=meta.get("source_run_id"),
        source_refs=list(dict.fromkeys(refs)),
        drifted=bool(drift),
        drifted_files=list(dict.fromkeys(drift)),
        pinned=bool(meta.get("pinned")),
        created_at=n.created_at.isoformat(),
        updated_at=n.updated_at.isoformat(),
    )


def _active(ws, cid, nid):
    n = ws.store.get_working_node(cid, nid)
    if n.status != "active" or n.kind == "capsule":
        raise HTTPException(404, "Memory not found")
    return n


def _mark(db, cid, rid, nid, forgotten):
    if not rid:
        return
    row = db.execute(
        "SELECT cost_json FROM agent_runs WHERE id=? AND canvas_id=?", (rid, cid)
    ).fetchone()
    if not row:
        return
    cost = json.loads(row[0] or "{}")
    updates = (cost.get("coding_summary") or {}).get("memory_updates") or []
    for update in updates:
        if update.get("node_id") == nid:
            update["forgotten"] = forgotten
            db.execute(
                "UPDATE agent_runs SET cost_json=? WHERE id=? AND canvas_id=?",
                (json.dumps(cost, ensure_ascii=False), rid, cid),
            )


def _validate(*texts):
    if any(unsafe(t) for t in texts if t):
        raise HTTPException(422, "Remove credentials or unsafe instructions from memory")


def router(state, *, project=False):
    def canvas(canvas_id: str):
        return canvas_id

    def default(project_id: str):
        return state.default_canvas(project_id)

    prefix = "/{project_id}" if project else "/api/canvases/{canvas_id}"
    api = APIRouter(prefix=prefix + "/memory")
    target = Depends(default if project else canvas)

    @contextmanager
    def write(cid):
        with state.repo_workspace() as (ws, directory):
            ws.scope.require("human", cid, "write")
            with ws.store.transaction() as db:
                yield ws, directory, db
            state.hub.publish_raw({"event_type": "bot.updated", "canvas_id": cid, "payload": {}})

    @api.get("/items")
    def items(cid: str = target) -> MemoryItems:
        with state.repo_workspace() as (ws, directory):
            ws.scope.require("human", cid, "read")
            with ws.store.transaction() as db:
                rev = ws.store.get_canvas(cid).working_rev
                nodes = ws.store.list_working_nodes(cid)
                count = db.execute(
                    "SELECT count(*) FROM forgotten_memories WHERE canvas_id=?", (cid,)
                ).fetchone()[0]
            nodes.sort(key=lambda n: (bool(n.metadata.get("pinned")), n.updated_at), reverse=True)
            return dict(
                canvas_id=cid,
                working_rev=rev,
                forgotten_count=count,
                items=[
                    _item(n, directory)
                    for n in nodes
                    if n.status == "active" and n.kind != "capsule"
                ],
            )

    @api.post("/items")
    def add(req: AddMemory, cid: str = target) -> SavedMemory:
        _validate(req.title, req.content)
        with write(cid) as (ws, directory, db):
            clear_matching(db, cid, req.content)
            node, rev = save_node(
                ws,
                "human",
                cid,
                title=req.title or req.content.splitlines()[0][:80],
                content=req.content,
                metadata=memory_metadata(req.category),
            )
            enqueue_memory(db, cid, node)
            return dict(item=_item(node, directory), working_rev=rev)

    @api.patch("/items/{node_id}")
    def edit(node_id: str, req: EditMemory, cid: str = target) -> SavedMemory:
        changes = req.model_dump(exclude_none=True, exclude={"category"})
        if not changes and not req.category:
            raise HTTPException(422, "No changes")
        with write(cid) as (ws, directory, db):
            old = _active(ws, cid, node_id)
            _validate(req.content or old.content, req.title or old.title)
            node, rev = save_node(
                ws,
                "human",
                cid,
                old,
                metadata=memory_metadata(req.category or _category(old), old),
                **changes,
            )
            enqueue_memory(db, cid, node)
            return dict(item=_item(node, directory), working_rev=rev)

    @api.post("/items/{node_id}/forget")
    def forget(node_id: str, req: ForgetMemory | None = None, cid: str = target) -> ForgetResult:
        with write(cid) as (ws, _, db):
            n = _active(ws, cid, node_id)
            rid = (req and req.run_id) or n.metadata.get("source_run_id")
            remove_pending_memory(db, cid, n.id)
            key = uuid4().hex
            db.execute(
                """INSERT INTO forgotten_memories
                (id,canvas_id,node_id,title,content,normalized_text,source_run_id,forgotten_at)
                VALUES (?,?,?,?,?,?,?,?)""",
                (
                    key,
                    cid,
                    n.id,
                    n.title,
                    n.content,
                    normalized(n.content or n.title),
                    rid,
                    utc_now().isoformat(),
                ),
            )
            # Archiving a node archives its edges too. Undo must not revive edges
            # that the owner had already removed before forgetting this memory.
            uri = f"{cid}@HEAD:{n.id}"
            edges = [
                e.id
                for e in ws.store.list_working_edges(cid)
                if e.status == "active" and uri in (e.src_ref, e.dst_ref)
            ]
            _, rev = save_node(
                ws,
                "human",
                cid,
                n,
                status="archived",
                metadata={**n.metadata, "forgotten_edges": edges},
            )
            for source in {rid, n.metadata.get("source_run_id")}:
                _mark(db, cid, source, n.id, True)
            return dict(forgotten_id=key, node_id=n.id, working_rev=rev)

    @api.get("/forgotten")
    def forgotten(cid: str = target) -> list[ForgottenMemory]:
        with state.repo_workspace() as (ws, _):
            ws.scope.require("human", cid, "read")
            return [
                dict(row)
                for row in ws.store._conn.execute(
                    """SELECT id, canvas_id, node_id, title, content, source_run_id, forgotten_at
                FROM forgotten_memories WHERE canvas_id=? ORDER BY forgotten_at DESC""",
                    (cid,),
                )
            ]

    @api.post("/forgotten/{forgotten_id}/restore")
    def restore(forgotten_id: str, cid: str = target) -> RestoreResult:
        with write(cid) as (ws, _, db):
            row = db.execute(
                "SELECT * FROM forgotten_memories WHERE id=? AND canvas_id=?", (forgotten_id, cid)
            ).fetchone()
            if not row:
                raise HTTPException(404, "Forgotten memory not found")
            nid = row["node_id"]
            try:
                old = ws.store.get_working_node(cid, nid)
            except NotFoundError:
                old = None
            if old and (old.status != "archived" or old.kind == "capsule"):
                raise HTTPException(409, "Memory changed")
            fields = (
                {}
                if old
                else dict(
                    node_id=nid,
                    title=row["title"],
                    content=row["content"],
                    metadata={**memory_metadata("decision"), "source_run_id": row["source_run_id"]},
                )
            )
            if old:
                fields["metadata"] = dict(old.metadata)
            edge_ids = fields["metadata"].pop("forgotten_edges", [])
            node, rev = save_node(ws, "human", cid, old, status="active", **fields)
            if edge_ids:
                uri = f"{cid}@HEAD:{node.id}"
                for edge in ws.store.list_working_edges(cid):
                    if (
                        edge.status != "archived"
                        or edge.id not in edge_ids
                        or uri not in (edge.src_ref, edge.dst_ref)
                    ):
                        continue
                    try:
                        _, rev = ws.canvas.update_edge(
                            "human", cid, edge.id, expected_rev=rev, status="active"
                        )
                    except (InvalidReferenceError, NotFoundError):
                        # The other endpoint may itself have since been removed.
                        continue
            db.execute("DELETE FROM forgotten_memories WHERE id=?", (forgotten_id,))
            for source in {row["source_run_id"], node.metadata.get("source_run_id")}:
                _mark(db, cid, source, nid, False)
            enqueue_memory(db, cid, node)
            return dict(restored_node_id=node.id, working_rev=rev)

    return api
