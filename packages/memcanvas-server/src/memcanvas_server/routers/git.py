from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

from fastapi import APIRouter
from memcanvas.domain.errors import MemCanvasError
from memcanvas.engine.artifacts import load_workspace_repo_root
from memcanvas.engine.repo_sync import (
    inspect_git_diff,
    inspect_git_status,
    inspect_repo_files,
)

from memcanvas_server.coding.integration import (
    LineFeedbackRequest,
    MarkRetestedRequest,
    MergeWorktreeRequest,
    ReleaseExecutorRequest,
    ReuseCheckoutRequest,
    SelectedCommitRequest,
    commit_selected_files,
    create_reconciled_candidate,
    mark_candidate_retested,
    merge_checkout_safe,
    preflight_checkout,
    reconcile_git_operation,
    release_checkout_executor,
    reuse_checkout_for_attempt,
    send_line_feedback,
)
from memcanvas_server.coding.worktree import (
    checkout_diff,
    checkout_for,
    describe_checkout,
    discard_checkout,
)
from memcanvas_server.contracts import artifacts, git
from memcanvas_server.orchestration.coordinator import Coordinator
from memcanvas_server.routers.common import _ensure_canvas_role
from memcanvas_server.schemas import DiscardCheckoutRequest
from memcanvas_server.state import ServerState


def router(
    state: ServerState, coordinator: Coordinator, workspace_change_lock: asyncio.Lock
) -> APIRouter:
    api = APIRouter()

    @api.get(
        "/api/checkouts",
        response_model=None,
        responses={200: {"model": list[artifacts.ManagedCheckout]}},
    )
    def list_checkouts() -> list[dict[str, Any]]:
        with state.repo_workspace() as (ws, directory):
            root = load_workspace_repo_root(directory)
            visible = ws.scope.accessible_canvas_ids("human")
            items = []
            for record in ws.runs.list_checkouts(repo_root=str(root)):
                if record.canvas_id not in visible:
                    continue
                try:
                    checkout_for(ws, directory, record.id)
                    items.append(describe_checkout(ws, record))
                except MemCanvasError as exc:
                    items.append({**record.model_dump(), "error": exc.message})
            return items

    @api.get(
        "/api/checkouts/{checkout_id}/diff",
        response_model=None,
        responses={200: {"model": git.GitDiff}},
    )
    def managed_diff(
        checkout_id: str, path: str | None = None, compare: str | None = None
    ) -> dict[str, Any]:
        with state.repo_workspace() as (ws, directory):
            return checkout_diff(checkout_for(ws, directory, checkout_id), path, compare=compare)

    @api.post(
        "/api/checkouts/{checkout_id}/preflight",
        response_model=None,
        responses={200: {"model": git.CheckoutPreflight}},
    )
    def checkout_preflight(checkout_id: str) -> dict[str, Any]:
        with state.repo_workspace() as (ws, directory):
            return preflight_checkout(ws, directory, checkout_id)

    @api.post("/api/checkouts/{checkout_id}/commit")
    def checkout_selected_commit(checkout_id: str, req: SelectedCommitRequest) -> dict[str, Any]:
        with state.repo_workspace() as (ws, directory):
            result = commit_selected_files(ws, directory, checkout_id, req)
            if not req.preview:
                state.hub.publish_raw(
                    {"event_type": "workspace.repo_updated", "payload": state.workspace_info()}
                )
            return result

    @api.post("/api/checkouts/{checkout_id}/reconcile-candidate")
    def checkout_reconcile_candidate(checkout_id: str) -> dict[str, Any]:
        with state.repo_workspace() as (ws, directory):
            result = create_reconciled_candidate(ws, directory, checkout_id)
            state.hub.publish_raw(
                {"event_type": "workspace.repo_updated", "payload": state.workspace_info()}
            )
            coordinator.poll()
            return result

    @api.post("/api/checkouts/{checkout_id}/mark-retested")
    def checkout_mark_retested(checkout_id: str, req: MarkRetestedRequest) -> dict[str, Any]:
        with state.repo_workspace() as (ws, directory):
            return mark_candidate_retested(ws, directory, checkout_id, req)

    @api.post("/api/checkouts/{checkout_id}/merge")
    async def merge_worktree(
        checkout_id: str, req: MergeWorktreeRequest | None = None
    ) -> dict[str, Any]:
        async with workspace_change_lock:
            with state.repo_workspace() as (ws, directory):
                result = merge_checkout_safe(
                    ws,
                    directory,
                    checkout_id,
                    expected_source_sha=req.expected_source_sha if req else None,
                    expected_target_sha=req.expected_target_sha if req else None,
                )
            state.hub.publish_raw(
                {"event_type": "workspace.repo_updated", "payload": state.workspace_info()}
            )
            coordinator.poll()
            return result

    @api.post("/api/checkouts/{checkout_id}/reuse")
    def reuse_worktree(checkout_id: str, req: ReuseCheckoutRequest) -> dict[str, Any]:
        with state.repo_workspace() as (ws, directory):
            return reuse_checkout_for_attempt(
                ws, directory, checkout_id, req, owner_instance_id=state.instance_id
            )

    @api.post("/api/checkouts/{checkout_id}/release")
    def release_worktree(
        checkout_id: str, req: ReleaseExecutorRequest | None = None
    ) -> dict[str, Any]:
        with state.repo_workspace() as (ws, directory):
            return release_checkout_executor(
                ws, directory, checkout_id, req or ReleaseExecutorRequest()
            )

    @api.post("/api/checkouts/{checkout_id}/feedback")
    async def checkout_line_feedback(checkout_id: str, req: LineFeedbackRequest) -> dict[str, Any]:
        async with workspace_change_lock:
            result = send_line_feedback(state, checkout_id, req)
            state.hub.publish_raw(
                {
                    "event_type": "task.updated",
                    "canvas_id": state.workspace.coordination.get(
                        "coordination_tasks", req.task_id
                    )["canvas_id"],
                    "payload": {"task_id": req.task_id},
                }
            )
            return result

    @api.get("/api/checkouts/{checkout_id}/operations")
    def checkout_operations(checkout_id: str) -> list[dict[str, Any]]:
        with state.repo_workspace() as (ws, directory):
            checkout_for(ws, directory, checkout_id)
            return ws.runs.list_git_operations(checkout_id)

    @api.post("/api/git-operations/{op_id}/reconcile")
    def reconcile_operation(op_id: str) -> dict[str, Any]:
        with state.repo_workspace() as (ws, directory):
            return reconcile_git_operation(ws, directory, op_id)

    @api.post("/api/checkouts/{checkout_id}/discard")
    def discard_worktree(
        checkout_id: str,
        req: DiscardCheckoutRequest | None = None,
        force: bool = False,
    ) -> dict[str, str]:
        with state.repo_workspace() as (ws, directory):
            result = discard_checkout(ws, directory, checkout_id, force=req.force if req else force)
            state.hub.publish_raw({"event_type": "workspace.repo_updated", "payload": {}})
            return result

    @api.get("/api/repo/files", response_model=None, responses={200: {"model": git.RepoFiles}})
    def repo_files(
        canvas_id: str | None = None,
        path: str | None = None,
        checkout_id: str | None = None,
    ) -> dict[str, Any]:
        with state.repo_workspace() as (ws, directory):
            if canvas_id is not None:
                _ensure_canvas_role(ws, "human", canvas_id, "read")
            root = None
            if checkout_id is not None:
                record = checkout_for(ws, directory, checkout_id, canvas_id=canvas_id)
                root = Path(record.worktree_path)
                canvas_id = record.canvas_id
            return inspect_repo_files(ws, directory, canvas_id, folder=path, checkout_root=root)

    @api.get("/api/repo/file", response_model=None, responses={200: {"model": git.RepoFile}})
    def repo_file(
        path: str,
        canvas_id: str | None = None,
        checkout_id: str | None = None,
    ) -> dict[str, Any]:
        with state.repo_workspace() as (ws, directory):
            if canvas_id is not None:
                _ensure_canvas_role(ws, "human", canvas_id, "read")
            root = None
            if checkout_id is not None:
                record = checkout_for(ws, directory, checkout_id, canvas_id=canvas_id)
                root = Path(record.worktree_path)
                canvas_id = record.canvas_id
            return inspect_repo_files(ws, directory, canvas_id, path, checkout_root=root)

    @api.get("/api/repo/git/status", response_model=None, responses={200: {"model": git.GitStatus}})
    def git_status(checkout_id: str | None = None) -> dict[str, Any]:
        with state.repo_workspace() as (ws, directory):
            if checkout_id is not None:
                record = checkout_for(ws, directory, checkout_id)
                return inspect_git_status(
                    directory,
                    checkout_root=Path(record.worktree_path),
                    base_sha=record.base_sha,
                    checkout_id=record.id,
                )
            return inspect_git_status(directory)

    @api.get("/api/repo/git/diff", response_model=None, responses={200: {"model": git.GitDiff}})
    def git_diff(
        path: str | None = None,
        run_id: str | None = None,
        staged: bool = False,
        checkout_id: str | None = None,
        compare: str | None = None,
    ) -> dict[str, Any]:
        with state.repo_workspace() as (ws, directory):
            if run_id:
                from memcanvas_server.coding.turn_diff import turn_diff

                return turn_diff(ws, directory, run_id, path, checkout_id, state.run_manager)
            if checkout_id is not None:
                record = checkout_for(ws, directory, checkout_id)
                eff_compare = compare or ("staged" if staged else "working")
                return checkout_diff(record, path, compare=eff_compare)
            return inspect_git_diff(directory, path, staged, compare=compare)

    return api
