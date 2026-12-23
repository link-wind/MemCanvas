"""Git lifecycle for registered, workspace-owned execution checkouts."""

from __future__ import annotations

import re
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, NoReturn

from memcanvas.domain.errors import InvalidReferenceError, NotFoundError, RunConflictError
from memcanvas.engine.artifacts import load_workspace_repo_root
from memcanvas.engine.repo_sync import analyze_canvas_drift, inspect_git_diff
from memcanvas.storage.run_repo import ExecutionCheckout
from memcanvas.workspace import MemCanvasWorkspace

from memcanvas_server.coding.checkout import (
    ExecutionEnv,
    _git,
    _head,
    _is_git_root,
    lock_repository,
)
from memcanvas_server.coding.worktree_cleanup import remove_staged


def _reject(reason: str, message: str, **details: Any) -> NoReturn:
    raise RunConflictError(message, details={"reason": reason, **details})


def managed_path(directory: Path, checkout_id: str) -> Path:
    # A generated component only. Never accept drive prefixes, ADS, device names,
    # separators, dots or trailing whitespace, even on non-Windows hosts.
    if not re.fullmatch(r"wt_[0-9a-f]{32}", checkout_id):
        raise InvalidReferenceError("Invalid managed checkout identifier.")
    parent = directory.resolve() / "checkouts"
    path = parent / checkout_id
    for part in (parent, path):
        if part.is_symlink() or part.is_junction() or part.resolve() != part:
            raise InvalidReferenceError("Managed checkout path was redirected.")
    return path


def _branch(root: Path) -> str:
    return (_git(root, "symbolic-ref", "--quiet", "HEAD") or "").strip().removeprefix("refs/heads/")


def _git_dir(root: Path, flag: str) -> Path:
    value = _git(root, "rev-parse", "--path-format=absolute", flag, required=True)
    return Path(value.rstrip("\n")).resolve()


def validate_checkout(directory: Path, record: ExecutionCheckout) -> Path:
    root = load_workspace_repo_root(directory)
    path = managed_path(directory, record.id)
    if (
        root is None
        or str(root) != record.repo_root
        or not _is_git_root(root)
        or str(path) != record.worktree_path
        or not _is_git_root(path)
        or record.branch_name != f"memcanvas/{record.id}"
        or not re.fullmatch(r"[0-9a-f]{40}(?:[0-9a-f]{24})?", record.base_sha)
        or (path / ".git").is_symlink()
        or _git_dir(path, "--git-dir")
        != _git_dir(root, "--git-common-dir") / "worktrees" / record.id
    ):
        raise InvalidReferenceError("Checkout does not match this workspace's Git registration.")
    listing = _git(root, "worktree", "list", "--porcelain", "-z", required=True)
    if f"worktree {path.as_posix()}" not in listing.split("\0"):
        raise InvalidReferenceError("Worktree is not registered at its managed path.")
    if listing.split("\0").count(f"branch refs/heads/{record.branch_name}") > 1:
        _reject("branch_busy", "The managed branch is also checked out in another worktree.")
    if _branch(path) != record.branch_name:
        _reject("wrong_branch", f"Switch the worktree back to {record.branch_name}.")
    return path


def check_prerequisites(root: Path, artifacts: dict[str, Any]) -> None:
    """Recheck receipts against the actual target under the Git lifecycle lock."""
    for sha, branch in artifacts.get("required_merges", {}).items():
        if (
            not re.fullmatch(r"[0-9a-f]{40}(?:[0-9a-f]{24})?", sha)
            or _branch(root) != branch
            or _git(root, "merge-base", "--is-ancestor", sha, "HEAD") is None
        ):
            _reject(
                "missing_prerequisite",
                f"Restore {branch} with upstream commit {sha} before retrying.",
            )


def create_worktree(
    ws: MemCanvasWorkspace, directory: Path, root: Path, run_id: str
) -> ExecutionEnv:
    run = ws.runs.get_run(run_id)
    checkout_id = f"wt_{uuid.uuid4().hex}"
    path = managed_path(directory, checkout_id)
    branch = f"memcanvas/{checkout_id}"
    with lock_repository(root, wait_seconds=10):
        if load_workspace_repo_root(directory) != root or path.exists():
            raise InvalidReferenceError("Repository binding or checkout path changed.")
        check_prerequisites(root, run.artifacts)
        target = _branch(root)
        base = _head(root)
        if not target or not base:
            _reject("no_target", "Check out a branch with an initial commit first.")
        path.parent.mkdir(exist_ok=True)
        managed_path(directory, checkout_id)
        now = datetime.now(UTC).isoformat()
        record = ExecutionCheckout(
            id=checkout_id,
            canvas_id=run.canvas_id,
            session_id=run.session_id,
            run_id=run_id,
            repo_root=str(root),
            worktree_path=str(path),
            branch_name=branch,
            base_sha=base,
            target_branch=target,
            created_at=now,
            updated_at=now,
        )
        _git(root, "worktree", "add", "-b", branch, str(path), base, required=True, timeout=60)
        try:
            ws.runs.create_checkout(record)
            ws.runs.acquire_checkout_lease(
                lease_id=f"lease_{uuid.uuid4().hex}",
                checkout_id=checkout_id,
                role="writer",
                run_id=run_id,
                owner_instance_id=run.owner_instance_id,
            )
        except Exception:
            # Never force-remove user edits, even when registration failed.
            if _git(root, "worktree", "remove", str(path)) is not None:
                _git(root, "update-ref", "-d", f"refs/heads/{branch}", base)
            raise
    return ExecutionEnv(
        run_id=run_id,
        repo_root=root,
        branch=branch,
        base_head=base,
        checkout_id=checkout_id,
        worktree_path=path,
    )


def checkout_for(
    ws: MemCanvasWorkspace,
    directory: Path,
    checkout_id: str,
    *,
    write: bool = False,
    canvas_id: str | None = None,
) -> ExecutionCheckout:
    record = ws.runs.get_checkout(
        checkout_id,
        repo_root=str(load_workspace_repo_root(directory)),
        canvas_id=canvas_id,
    )
    ws.scope.require("human", record.canvas_id, "write" if write else "read")
    run = ws.runs.get_run(record.run_id) if record.run_id else None
    if run is not None and (run.checkout_id, run.canvas_id, run.session_id) != (
        record.id,
        record.canvas_id,
        record.session_id,
    ):
        raise InvalidReferenceError("Checkout ownership mismatch.")
    if write:
        if run is not None and run.status == "running":
            _reject("run_active", "Stop the active coding run first.")
        for lease in ws.runs.list_checkout_leases(record.id, active_only=True):
            if lease["run_id"]:
                try:
                    lease_run = ws.runs.get_run(lease["run_id"])
                except NotFoundError:
                    continue
                if lease_run.status == "running":
                    _reject("run_active", "Stop the active coding run first.")
    validate_checkout(directory, record)
    return record


def _changes(path: Path, *, ignored: bool = False) -> list[str]:
    status = _git(
        path,
        "status",
        "--porcelain=v1",
        "--no-renames",
        "-z",
        "--untracked-files=all",
        "--ignore-submodules=none",
        *(["--ignored=matching"] if ignored else []),
        required=True,
    )
    return [entry[3:] for entry in status.split("\0") if entry]


def describe_checkout(ws: MemCanvasWorkspace, record: ExecutionCheckout) -> dict[str, Any]:
    path = Path(record.worktree_path)
    session = ws.runs.get_session(record.session_id)
    run = ws.runs.get_run(record.run_id) if record.run_id else None
    changes = _changes(path)
    count = _git(path, "rev-list", "--count", f"{record.base_sha}..HEAD", required=True)
    head_sha = _head(path)
    ids = set(session.bound_node_ids) | ({run.config.get("focused_node_id")} if run else set())
    leases = ws.runs.list_checkout_leases(record.id, active_only=True)
    running = bool(run and run.status == "running")
    if not running:
        for lease in leases:
            if lease["run_id"]:
                try:
                    if ws.runs.get_run(lease["run_id"]).status == "running":
                        running = True
                        break
                except Exception:
                    pass
    attempt_link = ws.coordination.one(
        """SELECT a.id AS attempt_id, a.item_id, a.attempt, p.task_id, p.draft_revision
           FROM plan_item_attempts a JOIN orchestration_plans p ON p.id=a.plan_id
           WHERE a.checkout_id=? ORDER BY a.rowid DESC LIMIT 1""",
        record.parent_checkout_id or record.id,
    )
    return {
        **record.model_dump(),
        "head_sha": head_sha,
        "session_title": session.title,
        "node_titles": [
            n.title for n in ws.store.list_working_nodes(record.canvas_id) if n.id in ids
        ],
        "running": running,
        "commit_count": int(count),
        "dirty": bool(changes),
        "uncommitted_files": changes,
        "active_leases": leases,
        "attempt_link": attempt_link,
    }


def checkout_diff(
    record: ExecutionCheckout, path: str | None = None, *, compare: str | None = None
) -> dict[str, Any]:
    workdir = Path(record.worktree_path)
    committed = _git(
        workdir,
        "diff",
        "--no-ext-diff",
        "--no-textconv",
        "--name-only",
        "-z",
        record.base_sha,
        "HEAD",
        "--",
        required=True,
    )
    return {
        **inspect_git_diff(
            workdir,
            path,
            compare == "staged",
            checkout_root=workdir,
            base_sha=record.base_sha,
            compare=compare,
            checkout_id=record.id,
        ),
        "committed_files": list(filter(None, committed.split("\0"))),
        "uncommitted_files": _changes(workdir),
    }


def _check_operation(path: Path) -> None:
    git_dir = _git_dir(path, "--git-dir")
    for name in (
        "MERGE_HEAD",
        "REBASE_HEAD",
        "REVERT_HEAD",
        "CHERRY_PICK_HEAD",
        "rebase-merge",
        "rebase-apply",
        "sequencer",
        "BISECT_LOG",
        "index.lock",
    ):
        if (git_dir / name).exists():
            _reject("git_operation", f"Finish the Git operation in {path} first ({name}).")


def _merge_heads(root: Path, path: Path, record: ExecutionCheckout) -> tuple[str, str]:
    _check_operation(path)
    _check_operation(root)
    if _branch(root) != record.target_branch:
        _reject("wrong_target", f"Check out {record.target_branch} in the bound repository.")
    if files := _changes(path):
        _reject("dirty_worktree", "Commit the worktree changes before merging.", files=files)
    if files := _changes(root):
        _reject("dirty_target", "Commit or stash changes on the target first.", files=files)
    target, source = _head(root), _head(path)
    if not source or not target or source in (target, record.base_sha):
        _reject("no_commits", "Create a new commit in the worktree before merging.")
    return target, source


def merge_checkout(ws: MemCanvasWorkspace, directory: Path, checkout_id: str) -> dict[str, Any]:
    root = load_workspace_repo_root(directory)
    if root is None:
        raise InvalidReferenceError("No bound repository.")
    with lock_repository(root):
        record = checkout_for(ws, directory, checkout_id, write=True)
        if record.status == "merged":
            _reject("already_merged", "Checkout already merged. Review and clean it up.")
        path = Path(record.worktree_path)
        target, source = _merge_heads(root, path, record)
        preview = _git(root, "merge-tree", "--write-tree", target, source)
        if _git(root, "merge-base", "--is-ancestor", target, source) is None:
            _reject(
                "non_fast_forward",
                "Branches diverged. Reconcile them manually first.",
                preflight_failed=preview is None,
            )
        if preview is None:
            _reject("preflight_failed", "Git merge-tree failed. Check Git support and conflicts.")
        validate_checkout(directory, record)
        if _merge_heads(root, path, record) != (target, source):
            _reject("head_changed", "A branch moved during preflight. Refresh and retry.")
        if (
            _git(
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
            _reject("merge_failed", "Git refused the fast-forward. Inspect the target checkout.")
        ws.runs.update_checkout_status(record, "merged", merged_sha=source)
    try:
        report = analyze_canvas_drift(
            ws, directory, "human", record.canvas_id, base_ref=target, head_ref=source
        )
    except Exception as exc:
        # Git has already advanced. Do not present a drift read failure as a failed merge.
        report = {"error": str(exc)}
    return {"status": "merged", "head_sha": source, "drift_report": report}


def discard_checkout(
    ws: MemCanvasWorkspace, directory: Path, checkout_id: str, *, force: bool
) -> dict[str, str]:
    root = load_workspace_repo_root(directory)
    if root is None:
        raise InvalidReferenceError("No bound repository.")
    with lock_repository(root):
        record = checkout_for(ws, directory, checkout_id, write=True)
        path = Path(record.worktree_path)
        _check_operation(path)
        if not force and (files := _changes(path, ignored=True)):
            _reject(
                "dirty_worktree",
                "Discard would delete local files. Review before forcing.",
                files=files,
            )
        head = _head(path)
        if not head or _branch(root) == record.branch_name:
            _reject("branch_busy", "Check out the target branch before removing the worktree.")
        if managed_path(directory, checkout_id) != path or not path.is_dir():
            _reject("invalid_path", "The managed worktree moved.")
        if (_git_dir(path, "--git-dir") / "locked").exists():
            _reject("branch_busy", "Unlock this worktree before removing it.")
        remove_staged(root, path, record.branch_name, head, _git_dir(path, "--git-dir"))
        ws.runs.update_checkout_status(record, "discarded")
    return {"status": "discarded"}
