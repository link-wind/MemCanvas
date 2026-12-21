"""M3A Git integration: preflight, selected-file commits, divergent candidate replay, leases & line feedback."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from fastapi import HTTPException
from memcanvas.domain.errors import InvalidReferenceError, RunConflictError
from memcanvas.engine.artifacts import load_workspace_repo_root
from memcanvas.engine.repo_sync import analyze_canvas_drift, inspect_git_diff
from memcanvas.storage.run_repo import ExecutionCheckout
from memcanvas.workspace import MemCanvasWorkspace
from pydantic import BaseModel, Field

from memcanvas_server.coding import worktree as _wt
from memcanvas_server.coding.checkout import (
    _dirty_paths,
    _git_fingerprints,
    _git_result,
    _head,
    _is_git_root,
    lock_repository,
)
from memcanvas_server.coding.worktree import (
    _branch,
    _changes,
    _check_operation,
    _merge_heads,
    _reject,
    checkout_diff,
    checkout_for,
    describe_checkout,
    managed_path,
    validate_checkout,
)
from memcanvas_server.orchestration import inbox
from memcanvas_server.orchestration.handoff import redact


class SelectedCommitRequest(BaseModel, extra="forbid"):
    files: list[str] = Field(min_length=1)
    message: str = Field(default="", max_length=4000)
    preview: bool = False
    expected_fingerprints: dict[str, str] | None = None


class MergeWorktreeRequest(BaseModel, extra="forbid"):
    expected_source_sha: str | None = None
    expected_target_sha: str | None = None


class MarkRetestedRequest(BaseModel, extra="forbid"):
    tested_sha: str = Field(min_length=7)
    test_summary: str = Field(default="", max_length=1200)


class ReuseCheckoutRequest(BaseModel, extra="forbid"):
    task_id: str | None = None
    item_id: str | None = None
    attempt_id: str | None = None
    run_id: str | None = None
    role: Literal["writer", "reader"] = "writer"


class ReleaseExecutorRequest(BaseModel, extra="forbid"):
    lease_id: str | None = None


class LineFeedbackRequest(BaseModel, extra="forbid"):
    task_id: str
    item_id: str
    attempt_id: str
    plan_revision: int
    path: str = Field(min_length=1)
    compare: Literal["working", "staged", "unstaged", "untracked", "branch"] = "working"
    side: Literal["old", "new"] = "new"
    line_start: int = Field(ge=1)
    line_end: int = Field(ge=1)
    expected_fingerprint: str = Field(min_length=16)
    content: str = Field(min_length=1, max_length=16000)
    idempotency_key: str | None = None


def preflight_checkout(
    ws: MemCanvasWorkspace, directory: Path, checkout_id: str
) -> dict[str, Any]:
    root = load_workspace_repo_root(directory)
    if root is None or not _is_git_root(root):
        raise InvalidReferenceError("No bound Git repository.")
    record = checkout_for(ws, directory, checkout_id, write=False)
    path = Path(record.worktree_path)
    reasons: list[dict[str, Any]] = []
    next_steps: list[str] = []

    desc = describe_checkout(ws, record)
    if desc["running"]:
        reasons.append({"code": "run_active", "message": "Stop the active coding run first."})
        next_steps.append("Stop the running executor before integrating.")
    if record.status == "merged":
        reasons.append({"code": "already_merged", "message": "Checkout is already merged."})
    if _branch(root) != record.target_branch:
        reasons.append(
            {
                "code": "wrong_target",
                "message": f"Target repo must be on branch {record.target_branch}.",
            }
        )
        next_steps.append(f"Switch main repo to {record.target_branch}.")

    src_dirty = _changes(path)
    if src_dirty:
        reasons.append(
            {"code": "dirty_worktree", "message": "Worktree has uncommitted changes.", "files": src_dirty}
        )
        next_steps.append("Commit or discard uncommitted worktree changes.")
    dst_dirty = _changes(root)
    if dst_dirty:
        reasons.append(
            {"code": "dirty_target", "message": "Target checkout has uncommitted changes.", "files": dst_dirty}
        )
        next_steps.append("Commit or stash target checkout changes.")

    source_sha = _head(path)
    target_sha = _head(root)
    if not source_sha or not target_sha or source_sha in (target_sha, record.base_sha):
        reasons.append({"code": "no_commits", "message": "No new commits to merge."})

    diverged = False
    clean_merge_preview = False
    if source_sha and target_sha and source_sha != target_sha:
        is_ff = _wt._git(root, "merge-base", "--is-ancestor", target_sha, source_sha) is not None
        if not is_ff:
            diverged = True
            reasons.append(
                {
                    "code": "non_fast_forward",
                    "message": "Target branch advanced; fast-forward is no longer possible.",
                }
            )
            next_steps.append("Create a reconciled candidate worktree on the latest target baseline.")
        clean_merge_preview = _wt._git(root, "merge-tree", "--write-tree", target_sha, source_sha) is not None
        if not clean_merge_preview:
            reasons.append(
                {"code": "merge_conflict_likely", "message": "Merge preflight detected conflicts."}
            )

    if record.parent_checkout_id and (not record.candidate_verified or record.candidate_tested_sha != source_sha):
        reasons.append(
            {
                "code": "candidate_retest_required",
                "message": "Reconciled candidate must be re-tested and re-reviewed at its current HEAD before merging.",
            }
        )
        next_steps.append("Run regression tests on the candidate worktree and confirm re-review.")

    return {
        "checkout_id": record.id,
        "branch_name": record.branch_name,
        "target_branch": record.target_branch,
        "base_sha": record.base_sha,
        "source_sha": source_sha,
        "target_sha": target_sha,
        "parent_checkout_id": record.parent_checkout_id,
        "origin_sha": record.origin_sha,
        "candidate_verified": bool(record.candidate_verified and record.candidate_tested_sha == source_sha),
        "diverged": diverged,
        "clean_merge_preview": clean_merge_preview,
        "can_fast_forward": len(reasons) == 0,
        "reasons": reasons,
        "next_steps": next_steps,
    }


def commit_selected_files(
    ws: MemCanvasWorkspace,
    directory: Path,
    checkout_id: str,
    req: SelectedCommitRequest,
) -> dict[str, Any]:
    root = load_workspace_repo_root(directory)
    if root is None:
        raise InvalidReferenceError("No bound repository.")
    with lock_repository(root):
        record = checkout_for(ws, directory, checkout_id, write=True)
        path = Path(record.worktree_path)
        _check_operation(path)

        selected = list(dict.fromkeys(req.files))
        for p in selected:
            if p.startswith("/") or ".." in Path(p).parts:
                raise InvalidReferenceError(f"Invalid relative file path: {p}")

        dirty = _dirty_paths(path)
        fingerprints = _git_fingerprints(path, dirty)
        currently_staged = sorted(p for p, st in dirty.items() if st[0] not in " ?")
        other_staged = [p for p in currently_staged if p not in selected]
        if other_staged:
            _reject(
                "other_staged_changes",
                "Other files are already staged in this worktree. Commit or unstage them first so your index is preserved.",
                other_staged=other_staged,
            )

        missing = [p for p in selected if p not in dirty]
        if missing:
            _reject("no_changes_for_selected", "Selected files have no uncommitted changes.", files=missing)

        selected_fps = {p: fingerprints[p] for p in selected}
        if req.expected_fingerprints is not None:
            mismatched = [
                p for p in selected if req.expected_fingerprints.get(p) != selected_fps.get(p)
            ]
            if mismatched:
                _reject(
                    "fingerprint_changed",
                    "Selected files changed after review. Re-preview before committing.",
                    files=mismatched,
                    current_fingerprints=selected_fps,
                )

        unselected_dirty = sorted(p for p in dirty if p not in selected)
        if req.preview:
            return {
                "preview": True,
                "checkout_id": record.id,
                "selected_files": selected,
                "unselected_files": unselected_dirty,
                "fingerprints": selected_fps,
                "head_sha": _head(path),
                "will_push": False,
            }

        if not req.message.strip():
            raise InvalidReferenceError("A commit message is required.")

        before_sha = _head(path)
        op_id = f"gitop_{uuid.uuid4().hex}"
        ws.runs.create_git_operation(
            {
                "id": op_id,
                "checkout_id": record.id,
                "canvas_id": record.canvas_id,
                "op_type": "local_commit",
                "status": "pending",
                "target_branch": record.branch_name,
                "expected_source_sha": before_sha,
                "selected_files": selected,
            }
        )
        # Stage ONLY the explicitly selected files and commit with `--only` to preserve everything else!
        add_res = _git_result(path, "add", "--", *selected, timeout=30)
        if add_res.returncode != 0:
            ws.runs.update_git_operation(op_id, status="failed", details={"stderr": add_res.stderr})
            _reject("stage_failed", f"Failed to stage selected files: {add_res.stderr.strip()}")
        commit_res = _git_result(
            path,
            "commit",
            "--no-verify",
            "-m",
            req.message.strip(),
            "--only",
            "--",
            *selected,
            timeout=30,
        )
        if commit_res.returncode != 0:
            ws.runs.update_git_operation(op_id, status="failed", details={"stderr": commit_res.stderr})
            _reject("commit_failed", f"Local commit failed: {commit_res.stderr.strip()}")
        after_sha = _head(path)
        ws.runs.update_git_operation(
            op_id,
            status="committed",
            resulting_sha=after_sha,
            details={"unselected_preserved": unselected_dirty},
        )
        return {
            "preview": False,
            "operation_id": op_id,
            "checkout_id": record.id,
            "commit_sha": after_sha,
            "before_sha": before_sha,
            "selected_files": selected,
            "unselected_files": unselected_dirty,
            "pushed": False,
        }


def create_reconciled_candidate(
    ws: MemCanvasWorkspace, directory: Path, checkout_id: str
) -> dict[str, Any]:
    """Replay linear commits from a diverged worktree B onto latest target H1 in a fresh candidate worktree B'."""
    root = load_workspace_repo_root(directory)
    if root is None:
        raise InvalidReferenceError("No bound repository.")
    with lock_repository(root, wait_seconds=10):
        record = checkout_for(ws, directory, checkout_id, write=True)
        orig_path = Path(record.worktree_path)
        target_sha, source_sha = _merge_heads(root, orig_path, record)

        if _wt._git(root, "merge-base", "--is-ancestor", target_sha, source_sha) is not None:
            _reject("already_fast_forward", "Worktree can already fast-forward without creating a candidate.")

        merges = (_wt._git(orig_path, "rev-list", "--merges", f"{record.base_sha}..{source_sha}") or "").strip()
        if merges:
            _reject(
                "merge_commits_unsupported",
                "Branch contains merge commits. Reconcile manually; original worktree is preserved.",
                merge_commits=merges.splitlines(),
            )

        commits = [
            c
            for c in (_wt._git(orig_path, "rev-list", "--reverse", f"{record.base_sha}..{source_sha}", required=True) or "").splitlines()
            if c.strip()
        ]
        if not commits:
            _reject("no_commits", "No linear commits to replay.")

        cand_id = f"wt_{uuid.uuid4().hex}"
        cand_path = managed_path(directory, cand_id)
        cand_branch = f"memcanvas/{cand_id}"
        cand_path.parent.mkdir(exist_ok=True)
        op_id = f"gitop_{uuid.uuid4().hex}"
        ws.runs.create_git_operation(
            {
                "id": op_id,
                "checkout_id": record.id,
                "canvas_id": record.canvas_id,
                "op_type": "reconcile_candidate",
                "status": "pending",
                "target_branch": record.target_branch,
                "expected_source_sha": source_sha,
                "expected_target_sha": target_sha,
                "details": {"candidate_id": cand_id, "commits": commits},
            }
        )

        _wt._git(root, "worktree", "add", "-b", cand_branch, str(cand_path), target_sha, required=True, timeout=60)
        for commit_sha in commits:
            cp = _git_result(cand_path, "cherry-pick", "--no-edit", commit_sha, timeout=60)
            if cp.returncode != 0:
                conflicted = [
                    p
                    for p in (_wt._git(cand_path, "diff", "--name-only", "--diff-filter=U") or "").splitlines()
                    if p.strip()
                ]
                _git_result(cand_path, "cherry-pick", "--abort", timeout=30)
                # Clean up failed temporary candidate while keeping ORIGINAL worktree B completely intact!
                _git_result(root, "worktree", "remove", "--force", str(cand_path), timeout=30)
                _git_result(root, "update-ref", "-d", f"refs/heads/{cand_branch}", target_sha, timeout=30)
                ws.runs.update_git_operation(
                    op_id,
                    status="failed",
                    details={
                        "reason": "conflict",
                        "conflicted_commit": commit_sha,
                        "conflicted_files": conflicted,
                        "original_checkout_preserved": record.id,
                    },
                )
                _reject(
                    "reconcile_conflict",
                    "Conflict while replaying commits onto the updated target. Original worktree is preserved untouched.",
                    operation_id=op_id,
                    conflicted_commit=commit_sha,
                    conflicted_files=conflicted,
                    original_checkout_id=record.id,
                    original_worktree_path=record.worktree_path,
                    recovery_steps=[
                        f"Original branch {record.branch_name} at {source_sha[:8]} is intact.",
                        "Resolve conflicts manually or create a new plan item targeting the latest baseline.",
                    ],
                )

        cand_head = _head(cand_path)
        assert cand_head is not None
        now_iso = datetime.now(UTC).isoformat()
        cand_record = ExecutionCheckout(
            id=cand_id,
            canvas_id=record.canvas_id,
            session_id=record.session_id,
            run_id=None,
            initial_run_id=record.initial_run_id or record.run_id,
            parent_checkout_id=record.id,
            origin_sha=source_sha,
            candidate_tested_sha=None,
            candidate_verified=False,
            repo_root=record.repo_root,
            worktree_path=str(cand_path),
            branch_name=cand_branch,
            base_sha=target_sha,
            target_branch=record.target_branch,
            status="ready",
            created_at=now_iso,
            updated_at=now_iso,
        )
        ws.runs.create_checkout(cand_record)
        orig_patch = _wt._git(orig_path, "diff", "--no-color", record.base_sha, source_sha) or ""
        cand_patch = _wt._git(cand_path, "diff", "--no-color", target_sha, cand_head) or ""
        ws.runs.update_git_operation(
            op_id,
            status="committed",
            resulting_sha=cand_head,
            details={
                "candidate_id": cand_id,
                "chain": [source_sha, cand_head],
                "retest_required": True,
            },
        )
        return {
            "operation_id": op_id,
            "original_checkout_id": record.id,
            "original_sha": source_sha,
            "candidate": describe_checkout(ws, cand_record),
            "candidate_sha": cand_head,
            "target_baseline_sha": target_sha,
            "retest_required": True,
            "provenance_chain": {
                "origin_checkout_id": record.id,
                "origin_sha": source_sha,
                "candidate_checkout_id": cand_id,
                "candidate_sha": cand_head,
            },
            "origin_patch": orig_patch[:60000],
            "candidate_patch": cand_patch[:60000],
        }


def mark_candidate_retested(
    ws: MemCanvasWorkspace, directory: Path, checkout_id: str, req: MarkRetestedRequest
) -> dict[str, Any]:
    record = checkout_for(ws, directory, checkout_id, write=True)
    if not record.parent_checkout_id:
        _reject("not_a_candidate", "Only reconciled candidate worktrees require re-test confirmation.")
    head = _head(Path(record.worktree_path))
    if not head or not head.startswith(req.tested_sha):
        _reject(
            "head_mismatch",
            "Candidate HEAD does not match tested SHA. Re-run tests on the current commit.",
            current_head=head,
        )
    if record.status == "merged" or _changes(Path(record.worktree_path)):
        _reject("candidate_not_clean", "Retest an unmerged candidate with a clean worktree.")
    summary = redact(req.test_summary.strip())
    ws.runs.mark_checkout_retested(record.id, head, summary)
    updated = ws.runs.get_checkout(record.id, repo_root=record.repo_root, canvas_id=record.canvas_id)
    return {
        "checkout": describe_checkout(ws, updated),
        "candidate_tested_sha": head,
        "candidate_verified": True,
        "test_summary": summary,
    }


def merge_checkout_safe(
    ws: MemCanvasWorkspace,
    directory: Path,
    checkout_id: str,
    *,
    expected_source_sha: str | None = None,
    expected_target_sha: str | None = None,
) -> dict[str, Any]:
    """Serial target-branch fast-forward integration with intent journal, drift separation & no auto-cleanup/push."""
    root = load_workspace_repo_root(directory)
    if root is None:
        raise InvalidReferenceError("No bound repository.")
    with lock_repository(root, wait_seconds=10):
        record = checkout_for(ws, directory, checkout_id, write=True)
        if record.status == "merged":
            _reject("already_merged", "Checkout already merged. Review and clean it up.")
        path = Path(record.worktree_path)
        target, source = _merge_heads(root, path, record)
        if expected_source_sha and source != expected_source_sha:
            _reject(
                "source_changed",
                "Reviewed source commit changed. Re-review before merging.",
                expected=expected_source_sha,
                actual=source,
            )
        if expected_target_sha and target != expected_target_sha:
            _reject(
                "target_changed",
                "Target branch moved after review. Re-run preflight before merging.",
                expected=expected_target_sha,
                actual=target,
            )
        if record.parent_checkout_id and (
            not record.candidate_verified or record.candidate_tested_sha != source
        ):
            _reject(
                "candidate_retest_required",
                "Reconciled candidate must be re-tested and verified before merging.",
                candidate_id=record.id,
            )
        preview = _wt._git(root, "merge-tree", "--write-tree", target, source)
        if _wt._git(root, "merge-base", "--is-ancestor", target, source) is None:
            _reject(
                "non_fast_forward",
                "Branches diverged. Create a reconciled candidate on the new baseline.",
                preflight_failed=preview is None,
            )
        if preview is None:
            _reject("preflight_failed", "Git merge-tree failed. Check conflicts.")
        validate_checkout(directory, record)
        if _merge_heads(root, path, record) != (target, source):
            _reject("head_changed", "A branch moved during preflight. Refresh and retry.")

        op_id = f"gitop_{uuid.uuid4().hex}"
        ws.runs.create_git_operation(
            {
                "id": op_id,
                "checkout_id": record.id,
                "canvas_id": record.canvas_id,
                "op_type": "merge_ff",
                "status": "pending",
                "target_branch": record.target_branch,
                "expected_source_sha": source,
                "expected_target_sha": target,
                "details": {
                    "parent_checkout_id": record.parent_checkout_id,
                    "origin_sha": record.origin_sha,
                },
            }
        )
        if (
            _wt._git(
                root,
                "merge",
                "--ff-only",
                "--no-squash",
                "--no-autostash",
                "--no-overwrite-ignore",
                source,
                timeout=60,
            )
            is None
            or _head(root) != source
        ):
            ws.runs.update_git_operation(op_id, status="failed", details={"reason": "merge_failed"})
            _reject("merge_failed", "Git refused the fast-forward. Inspect the target checkout.")

        ws.runs.update_checkout_status(record, "merged", merged_sha=source)
        ws.runs.update_git_operation(
            op_id,
            status="committed",
            resulting_sha=source,
            details={
                "git_merged": True,
                "parent_checkout_id": record.parent_checkout_id,
                "origin_sha": record.origin_sha,
                "receipt_chain": [x for x in (record.origin_sha, source) if x],
                "auto_cleaned": False,
                "auto_pushed": False,
                "memory_adopted": False,
            },
        )
    try:
        report = analyze_canvas_drift(
            ws, directory, "human", record.canvas_id, base_ref=target, head_ref=source
        )
        ws.runs.update_git_operation(op_id, status="reconciled", drift_status="ok")
    except Exception as exc:
        report = {"error": str(exc)}
        ws.runs.update_git_operation(
            op_id,
            status="needs_review",
            drift_status="error",
            details={"git_merged": True, "drift_error": str(exc)},
        )
    return {
        "operation_id": op_id,
        "status": "merged",
        "head_sha": source,
        "target_before_sha": target,
        "provenance_chain": [x for x in (record.origin_sha, source) if x],
        "drift_report": report,
        "worktree_preserved": True,
        "pushed": False,
        "memory_adopted": False,
    }


def reconcile_git_operation(
    ws: MemCanvasWorkspace, directory: Path, op_id: str
) -> dict[str, Any]:
    """Reconcile an interrupted Git operation against actual Git refs without replaying side effects."""
    root = load_workspace_repo_root(directory)
    if root is None or not _is_git_root(root):
        raise InvalidReferenceError("No bound Git repository.")
    op = ws.runs.get_git_operation(op_id)
    ws.scope.require("human", op["canvas_id"], "write")
    current_target = _head(root, op["target_branch"]) if op.get("target_branch") else _head(root)
    expected_source = op.get("expected_source_sha")
    expected_target = op.get("expected_target_sha")

    if op["op_type"] != "merge_ff":
        return {"operation": op, "replayed": False, "actual_target_sha": current_target}

    if current_target and expected_source and current_target == expected_source:
        git_outcome = "merged_on_disk"
        # Do NOT replay merge; record separate Git vs memory outcomes and mark needs_review until human confirms drift/receipt!
        updated = ws.runs.update_git_operation(
            op_id,
            status="needs_review",
            resulting_sha=current_target,
            drift_status=op.get("drift_status") or "unverified",
            details={
                **op["details"],
                "git_outcome": git_outcome,
                "memory_outcome": op.get("drift_status") or "unverified",
                "replayed": False,
                "can_unlock_downstream": False,
            },
        )
        return {
            "operation": updated,
            "git_outcome": git_outcome,
            "memory_outcome": updated["drift_status"],
            "replayed": False,
            "can_unlock_downstream": False,
        }
    if current_target and expected_target and current_target == expected_target:
        git_outcome = "not_applied"
        updated = ws.runs.update_git_operation(
            op_id,
            status="failed",
            details={**op["details"], "git_outcome": git_outcome, "replayed": False},
        )
        return {
            "operation": updated,
            "git_outcome": git_outcome,
            "memory_outcome": "unchanged",
            "replayed": False,
            "can_unlock_downstream": False,
        }
    updated = ws.runs.update_git_operation(
        op_id,
        status="needs_review",
        details={
            **op["details"],
            "git_outcome": "ambiguous_target_moved",
            "actual_target_sha": current_target,
            "replayed": False,
            "can_unlock_downstream": False,
        },
    )
    return {
        "operation": updated,
        "git_outcome": "ambiguous_target_moved",
        "memory_outcome": "unverified",
        "replayed": False,
        "can_unlock_downstream": False,
    }


def reuse_checkout_for_attempt(
    ws: MemCanvasWorkspace,
    directory: Path,
    checkout_id: str,
    req: ReuseCheckoutRequest,
    *,
    owner_instance_id: str,
) -> dict[str, Any]:
    """Explicitly acquire an exclusive lease to reuse an existing managed worktree for a new attempt."""
    if not ws.runs.is_migration_applied("checkout_lease_v1"):
        _reject(
            "migration_required",
            "Cross-run worktree reuse is disabled until checkout lease migration completes.",
        )
    record = checkout_for(ws, directory, checkout_id, write=True)
    if record.status != "ready":
        _reject("checkout_not_ready", f"Cannot reuse worktree in status '{record.status}'.")
    lease = ws.runs.acquire_checkout_lease(
        lease_id=f"lease_{uuid.uuid4().hex}",
        checkout_id=record.id,
        role=req.role,
        task_id=req.task_id,
        item_id=req.item_id,
        attempt_id=req.attempt_id,
        run_id=req.run_id,
        owner_instance_id=owner_instance_id,
    )
    return {"checkout": describe_checkout(ws, record), "lease": lease}


def release_checkout_executor(
    ws: MemCanvasWorkspace, directory: Path, checkout_id: str, req: ReleaseExecutorRequest
) -> dict[str, Any]:
    """Release an idle executor lease while keeping worktree files, history, and other sessions intact."""
    record = checkout_for(ws, directory, checkout_id, write=True)
    released = ws.runs.release_checkout_lease(record.id, lease_id=req.lease_id)
    return {
        "checkout_id": record.id,
        "released_count": released,
        "worktree_preserved": True,
        "checkout": describe_checkout(ws, record),
    }


def send_line_feedback(state: Any, checkout_id: str, req: LineFeedbackRequest) -> dict[str, Any]:
    """Attach precise diff-line feedback to an active attempt; refuse if file changed or target was retried."""
    ws = state.workspace
    directory = state.workspace_dir
    record = checkout_for(ws, directory, checkout_id, write=False)
    if req.line_end < req.line_start:
        raise InvalidReferenceError("line_end must be >= line_start")
    live_diff = checkout_diff(record, req.path, compare=req.compare)
    if live_diff["content_fingerprint"] != req.expected_fingerprint:
        raise HTTPException(
            409,
            {
                "reason": "diff_changed",
                "message": "File or diff changed since review. Re-anchor selection before sending feedback.",
                "current_fingerprint": live_diff["content_fingerprint"],
            },
        )
    repo = ws.coordination
    task = repo.get("coordination_tasks", req.task_id)
    ws.scope.require("human", task["canvas_id"], "write")
    attempt = repo.get("plan_item_attempts", req.attempt_id)
    latest = repo.latest(req.item_id)
    if not latest or latest["id"] != attempt["id"]:
        raise HTTPException(
            409,
            {
                "reason": "recipient_changed",
                "message": "Target attempt was retried or replaced. Re-select recipient; never auto-forwarded.",
                "latest_attempt_id": latest["id"] if latest else None,
            },
        )
    msg = inbox.Message(
        message_type="directed_message",
        sender_kind="user",
        sender_id="human",
        recipient_kind="attempt",
        recipient_id=req.attempt_id,
        plan_revision=req.plan_revision,
        item_id=req.item_id,
        attempt_id=req.attempt_id,
        idempotency_key=req.idempotency_key or f"linefb_{uuid.uuid4().hex[:12]}",
        content=req.content,
        payload={
            "feedback_kind": "diff_line",
            "checkout_id": record.id,
            "path": req.path,
            "compare": req.compare,
            "compare_from": live_diff["compare_from"],
            "compare_to": live_diff["compare_to"],
            "side": req.side,
            "line_start": req.line_start,
            "line_end": req.line_end,
            "content_fingerprint": live_diff["content_fingerprint"],
        },
        evidence_refs=[
            {
                "checkout_id": record.id,
                "path": req.path,
                "line_start": req.line_start,
                "line_end": req.line_end,
                "fingerprint": live_diff["content_fingerprint"],
            }
        ],
    )
    event = inbox.post_message(state, req.task_id, msg)
    if event["delivery_status"] == "undeliverable_stale_attempt":
        raise HTTPException(
            409,
            {
                "reason": "recipient_unavailable",
                "message": "Target attempt is no longer active; feedback was not forwarded.",
                "event": event,
            },
        )
    return {"event": event, "anchor": msg.payload}
