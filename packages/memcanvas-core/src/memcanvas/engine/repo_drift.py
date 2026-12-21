from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any

from memcanvas.domain.errors import (
    InvalidReferenceError,
    RevisionConflictError,
)
from memcanvas.domain.models import Attachment
from memcanvas.engine.artifacts import (
    default_allowed_code_roots,
    load_workspace_repo_root,
)
from memcanvas.engine.composition import trace_canvas_node_impact

from .repo_git import (
    _GIT_DIFF_FLAGS,
    _change_label,
    _change_paths,
    _committed_changes,
    _dirty_files,
    _DirtyFile,
    _git,
    _is_git_repo,
)
from .repo_references import _code_impact, _code_refs, _drift_item, _repo_relative_path
from .repo_scan import _LANGUAGES, _MANIFESTS

if TYPE_CHECKING:
    from memcanvas.workspace import MemCanvasWorkspace


def analyze_canvas_drift(
    workspace: MemCanvasWorkspace,
    workspace_dir: Path,
    actor_id: str,
    canvas_id: str,
    *,
    base_ref: str | None = None,
    head_ref: str | None = None,
    changed_files: list[str] | None = None,
    checkout_root: Path | None = None,
) -> dict[str, Any]:
    canvas = workspace.canvas.get_canvas(actor_id, canvas_id)
    nodes = workspace.canvas.list_working_nodes(actor_id, canvas_id)
    edges = workspace.canvas.list_working_edges(actor_id, canvas_id)
    root = checkout_root or load_workspace_repo_root(workspace_dir)
    roots = [checkout_root] if checkout_root else default_allowed_code_roots(workspace_dir)
    items: dict[str, list[dict[str, Any]]] = {"stale": [], "missing": [], "untracked": []}
    mounted: dict[str, set[str]] = {}
    changed_paths: set[str] = set()
    missing_by_path: dict[str, list[dict[str, Any]]] = {}
    source_ids: set[str] = set()
    for node, attachment, drift in _code_refs(
        workspace_dir, nodes, roots, include_review_data=True, checkout_root=checkout_root
    ):
        status = drift["status"]
        path = _repo_relative_path(root, Path(drift["resolved_path"]))
        if status in items:
            item = _drift_item(node, attachment, drift)
            items[status].append(item)
            source_ids.add(node.id)
            if path is not None:
                changed_paths.add(path)
                if status == "missing":
                    missing_by_path.setdefault(path, []).append(item)
        if path is not None:
            mounted.setdefault(path, set()).add(node.id)

    tracked: list[_DirtyFile] = []
    untracked: list[_DirtyFile] = []
    diff_stat = ""
    code_impact: list[dict[str, Any]] = []
    renames: list[_DirtyFile] = []
    base_sha = head_sha = None
    if root is not None and _is_git_repo(root):
        committed, committed_stat, base_sha, head_sha = _committed_changes(root, base_ref, head_ref)
        explicit_paths = {path for item in committed for path in _change_paths(item)}
        changes_by_path = {_change_paths(item): item for item in [*committed, *_dirty_files(root)]}
        reported_paths = {path for paths in changes_by_path for path in paths}
        for raw_path in changed_files or ():
            relative = Path(raw_path)
            if relative.is_absolute() or ".." in relative.parts or not relative.parts:
                raise InvalidReferenceError("Changed files must be repository-relative paths.")
            path = relative.as_posix()
            explicit_paths.add(path)
            if path not in reported_paths:
                changes_by_path[(path,)] = {"path": path, "status": "changed"}
        for paths, item in changes_by_path.items():
            changed_paths.update(paths)
            if item["status"].strip().startswith("R") and "previous_path" in item:
                renames.append(item)
                for missing in missing_by_path.get(item["previous_path"], ()):
                    missing["renamed_to"] = item["path"]
            if any(path in mounted for path in paths):
                tracked.append(item)
            elif any(
                path in explicit_paths
                or Path(path).suffix.lower() in _LANGUAGES
                or Path(path).name in _MANIFESTS
                for path in paths
            ):
                untracked.append(item)
        code_impact = _code_impact(root, workspace_dir, mounted, changed_paths)
        diff_sections = [f"Committed\n{committed_stat}"] if committed_stat else []
        for label, flags in (("Unstaged", []), ("Staged", ["--cached"])):
            stat = (
                _git(
                    root,
                    "diff",
                    *flags,
                    "--stat=80,50,40",
                    *_GIT_DIFF_FLAGS,
                )
                or ""
            ).strip()
            if stat:
                diff_sections.append(f"{label}\n{stat}")
        diff_stat = "\n\n".join(diff_sections)
        if len(diff_stat) > 4000:
            diff_stat = diff_stat[:3984].rstrip() + "\n… (truncated)"

    affected_nodes = {row["node_id"] for row in code_impact}
    affected_edges: set[str] = set()
    for node_id in sorted(source_ids | affected_nodes):
        downstream, traversed, _, _ = trace_canvas_node_impact(nodes, edges, canvas_id, node_id)
        affected_nodes.update(downstream)
        affected_edges.update(traversed)

    has_drift = bool(source_ids or untracked or code_impact or renames)
    prompt = ""
    if has_drift:
        changes = [
            *(
                f"{status}: {item['uri']} on {item['node_id']}"
                for status, group in items.items()
                for item in group[:6]
            ),
            *(f"unmounted change: {_change_label(item)}" for item in untracked[:8]),
            *(f"renamed file: {_change_label(item)}" for item in renames if item in tracked),
            *(f"code impact on {row['node_id']}: {row['reason']}" for row in code_impact[:8]),
        ]
        prompt = (
            f"Review source changes on canvas {canvas_id} at revision {canvas.working_rev}. "
            "Propose updates to affected modules, references, and decisions. "
            "Request approval before mutating the graph.\n"
            + "\n".join(f"- {change}" for change in changes)
        )
    return {
        "canvas_id": canvas_id,
        "working_rev": canvas.working_rev,
        "repo_bound": root is not None,
        "base_ref": base_sha,
        "head_ref": head_sha,
        "has_drift": has_drift,
        "stale_items": items["stale"],
        "missing_items": items["missing"],
        "untracked_items": items["untracked"],
        "impact": {
            "source_node_ids": sorted(source_ids),
            "affected_node_ids": sorted(affected_nodes.difference(source_ids)),
            "affected_edge_ids": sorted(affected_edges),
            "affected_canvas_ids": workspace.scope.accessible_canvas_ids(
                actor_id, workspace.composition.trace_impact(canvas_id)
            )
            if source_ids or code_impact
            else [],
            "code_impact": code_impact,
        },
        "tracked_dirty_files": tracked,
        "untracked_repo_changes": untracked,
        "diff_stat": diff_stat,
        "suggested_sync_prompt": prompt,
    }


def refresh_canvas_code_refs(
    workspace: MemCanvasWorkspace,
    workspace_dir: Path,
    actor_id: str,
    canvas_id: str,
    *,
    node_ids: list[str] | None = None,
    expected_rev: int | None = None,
    expected_hashes: dict[str, str] | None = None,
    expected_file_hashes: dict[str, str] | None = None,
    mark_verified: bool = False,
) -> dict[str, Any]:
    workspace.scope.require(actor_id, canvas_id, "write")
    canvas = workspace.canvas.get_canvas(actor_id, canvas_id)
    if expected_rev is not None and expected_rev != canvas.working_rev:
        raise RevisionConflictError(canvas_id, expected_rev, canvas.working_rev)
    nodes = workspace.canvas.list_working_nodes(actor_id, canvas_id)
    if node_ids is not None:
        selected = set(node_ids)
        nodes = [node for node in nodes if node.id in selected]

    roots = default_allowed_code_roots(workspace_dir)
    updates: dict[str, dict[str, Attachment]] = {}
    skipped_missing: list[dict[str, Any]] = []
    mismatches: list[dict[str, Any]] = []
    for node, attachment, drift in _code_refs(
        workspace_dir, nodes, roots, include_review_data=True
    ):
        status = drift["status"]
        key = f"{node.id}:{attachment.id}"
        reviewed = (expected_hashes or {}).get(key, (expected_hashes or {}).get(attachment.id))
        reviewed_file = (expected_file_hashes or {}).get(
            key, (expected_file_hashes or {}).get(attachment.id)
        )
        if status == "missing":
            skipped_missing.append(_drift_item(node, attachment, drift))
        if (
            (reviewed is not None and reviewed != drift["current_sha256"])
            or (reviewed_file is not None and reviewed_file != drift.get("current_file_sha256"))
            or (
                expected_hashes is not None
                and reviewed is None
                and status in {"stale", "untracked"}
            )
        ):
            mismatches.append(
                {
                    **_drift_item(node, attachment, drift),
                    "reviewed_sha256": reviewed,
                    "reviewed_file_sha256": reviewed_file,
                }
            )
            continue
        if status in {"stale", "untracked"}:
            updates.setdefault(node.id, {})[attachment.id] = attachment.model_copy(
                update={
                    "sha256": drift["current_sha256"],
                    "excerpt": drift["excerpt"],
                    "metadata": {**attachment.metadata, "total_lines": drift["total_lines"]},
                }
            )

    incomplete_nodes = {item["node_id"] for item in [*skipped_missing, *mismatches]}
    batch = [
        {
            **node.model_dump(),
            "node_id": node.id,
            "attachments": [updates[node.id].get(att.id, att) for att in node.attachments],
            "progress": "verified"
            if (mark_verified and node.progress == "stale" and node.id not in incomplete_nodes)
            else node.progress,
        }
        for node in nodes
        if node.id in updates
    ]
    saved, _, working_rev = workspace.canvas.mutate_graph_batch(
        actor_id, canvas_id, expected_rev=canvas.working_rev, nodes=batch, links=[]
    )
    return {
        "updated_node_ids": [node.id for node in saved],
        "refreshed_attachment_count": sum(len(attachments) for attachments in updates.values()),
        "skipped_missing": skipped_missing,
        "hash_mismatches": mismatches,
        "working_rev": working_rev,
    }


# Workbench inspection is confined to the binding, independent of attachment roots.
