"""Project and canvas routes share identical authorization and revision semantics."""

import json
from contextlib import contextmanager

from fastapi import APIRouter, Depends

from memcanvas_server.coding import memory_ops, memory_salvage
from memcanvas_server.contracts.memory_governance import (
    SalvageDismissal,
    SalvageList,
    TidyPreview,
    TidyRequest,
    TidyResult,
    TidyRun,
    TidyUndo,
)
from memcanvas_server.contracts.memory_items import RestoreResult


def router(state, *, project=False):
    def canvas(canvas_id: str):
        return canvas_id

    def default(project_id: str):
        return state.default_canvas(project_id)

    prefix = "/{project_id}" if project else "/api/canvases/{canvas_id}"
    api = APIRouter(prefix=prefix + "/memory")
    target = Depends(default if project else canvas)

    @contextmanager
    def access(cid, *, write=False):
        with state.repo_workspace() as (ws, directory):
            ws.scope.require("human", cid, "write" if write else "read")
            with ws.store.transaction():
                yield ws, directory
            if write:
                state.hub.publish_raw(
                    {"event_type": "bot.updated", "canvas_id": cid, "payload": {}}
                )

    @api.post("/tidy/preview")
    def preview(cid: str = target) -> TidyPreview:
        with access(cid) as (ws, directory):
            return memory_ops.propose_deterministic_tidy_ops(ws, directory, cid)

    @api.post("/tidy/apply")
    def apply(req: TidyRequest | None = None, cid: str = target) -> TidyResult:
        with access(cid, write=True) as (ws, directory):
            return memory_ops.apply_tidy_ops(
                ws, directory, cid, **(req or TidyRequest()).model_dump()
            )

    @api.post("/tidy/{run_id}/undo")
    def undo(run_id: str, cid: str = target) -> TidyUndo:
        with access(cid, write=True) as (ws, _):
            return memory_ops.undo_tidy_run(ws, cid, run_id)

    @api.get("/tidy/latest")
    def latest(cid: str = target) -> TidyRun | None:
        with access(cid) as (ws, _):
            row = ws.store._conn.execute(
                """SELECT id,applied_rev,status,created_at,json_array_length(ops_json) AS count,
                skipped_json FROM memory_tidy_runs WHERE canvas_id=? AND status!='preview'
                ORDER BY created_at DESC,rowid DESC LIMIT 1""",
                (cid,),
            ).fetchone()
            if row:
                return dict(
                    run_id=row["id"],
                    applied_rev=row["applied_rev"],
                    status=row["status"],
                    created_at=row["created_at"],
                    applied_count=row["count"],
                    skipped=json.loads(row["skipped_json"]),
                    can_undo=row["status"] == "applied",
                )
            return None

    @api.get("/salvage")
    def salvage(cid: str = target) -> SalvageList:
        with access(cid) as (ws, _):
            return dict(canvas_id=cid, candidates=memory_salvage.scan_salvage_candidates(ws, cid))

    @api.post("/salvage/{candidate_hash}/restore")
    def restore(candidate_hash: str, cid: str = target) -> RestoreResult:
        with access(cid, write=True) as (ws, _):
            return memory_salvage.restore_salvage_candidate(ws, cid, candidate_hash)

    @api.post("/salvage/{candidate_hash}/dismiss")
    def dismiss(candidate_hash: str, cid: str = target) -> SalvageDismissal:
        with access(cid, write=True) as (ws, _):
            return memory_salvage.dismiss_salvage_candidate(ws, cid, candidate_hash)

    return api
