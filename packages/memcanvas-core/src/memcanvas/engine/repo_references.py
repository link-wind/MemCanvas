from __future__ import annotations

from collections import Counter
from collections.abc import Iterator
from contextlib import suppress
from pathlib import Path
from typing import TYPE_CHECKING, Any

from memcanvas.domain.errors import PermissionDeniedError
from memcanvas.domain.models import Attachment, Edge, Node
from memcanvas.engine.artifacts import (
    check_code_ref_drift,
    default_allowed_code_roots,
    load_workspace_repo_root,
    resolve_code_ref_path,
)
from memcanvas.engine.code_symbols import build_repo_symbol_graph, reverse_import_distances
from memcanvas.engine.composition import trace_canvas_node_impact

from .repo_binding import read_workspace_meta
from .repo_files import checkout_reference
from .repo_git import _dirty_files, _git, _is_git_repo

if TYPE_CHECKING:
    from memcanvas.workspace import MemCanvasWorkspace


def _code_refs(
    workspace_dir: Path,
    nodes: list[Node],
    roots: list[Path] | None,
    *,
    include_review_data: bool = False,
    checkout_root: Path | None = None,
) -> Iterator[tuple[Node, Attachment, dict[str, Any]]]:
    bound = load_workspace_repo_root(workspace_dir) if checkout_root else None
    for node in nodes:
        if node.status != "active":
            continue
        for attachment in node.attachments:
            if attachment.type == "code_ref":
                candidate = attachment
                if checkout_root and bound:
                    try:
                        candidate = checkout_reference(attachment, bound, checkout_root)
                    except (ValueError, OSError, PermissionDeniedError):
                        continue
                yield (
                    node,
                    attachment,
                    check_code_ref_drift(
                        candidate,
                        base_dir=workspace_dir,
                        allowed_roots=roots,
                        include_review_data=include_review_data,
                    ),
                )


def get_repo_status(
    workspace: MemCanvasWorkspace,
    workspace_dir: Path,
    actor_id: str = "human",
    *,
    canvas_id: str | None = None,
) -> dict[str, Any]:
    root = load_workspace_repo_root(workspace_dir)
    git_root = root if root is not None and _is_git_repo(root) else None
    canvas_ids = (
        [canvas_id] if canvas_id is not None else workspace.scope.accessible_canvas_ids(actor_id)
    )
    roots = default_allowed_code_roots(workspace_dir)
    counts: Counter[str] = Counter()
    for cid in canvas_ids:
        nodes = workspace.canvas.list_working_nodes(actor_id, cid)
        counts.update(drift["status"] for _, _, drift in _code_refs(workspace_dir, nodes, roots))
    return {
        "bound": root is not None,
        "repo": read_workspace_meta(workspace_dir).get("repo") if root is not None else None,
        "repo_root": str(root) if root is not None else None,
        "is_git_repo": git_root is not None,
        "branch": (_git(git_root, "branch", "--show-current") or "").strip() if git_root else "",
        "head_sha": (_git(git_root, "rev-parse", "--verify", "HEAD") or "").strip()
        if git_root
        else "",
        "dirty_files": _dirty_files(git_root) if git_root else [],
        "stale_code_ref_count": counts["stale"],
        "missing_code_ref_count": counts["missing"],
    }


def _drift_item(node: Node, attachment: Attachment, drift: dict[str, Any]) -> dict[str, Any]:
    return {
        "node_id": node.id,
        "node_title": node.title,
        "attachment_id": attachment.id,
        "title": attachment.title,
        "uri": attachment.uri,
        "status": drift["status"],
        "expected_sha256": drift["expected_sha256"],
        "current_sha256": drift["current_sha256"],
        "current_file_sha256": drift.get("current_file_sha256"),
        "line_start": attachment.line_start,
        "line_end": attachment.line_end,
    }


def _repo_relative_path(root: Path | None, resolved: Path) -> str | None:
    return resolved.relative_to(root).as_posix() if root and resolved.is_relative_to(root) else None


def _code_impact(
    root: Path,
    workspace_dir: Path,
    mounted: dict[str, set[str]],
    source_paths: set[str],
) -> list[dict[str, Any]]:
    if not source_paths or not mounted:
        return []
    repo = read_workspace_meta(workspace_dir).get("repo") or {}
    graph = build_repo_symbol_graph(root, ignored_globs=repo.get("ignored_globs"))
    impact: list[dict[str, Any]] = []
    for source in sorted(source_paths & graph["importers"].keys()):
        distances = reverse_import_distances(graph["importers"], source)
        for path in sorted(mounted.keys() & distances.keys()):
            depth = distances[path]
            for node_id in sorted(mounted[path] - mounted.get(source, set())):
                impact.append(
                    {
                        "node_id": node_id,
                        "source_path": source,
                        "dependent_path": path,
                        "depth": depth,
                        "reason": (
                            f"{path} {'directly' if depth == 1 else 'transitively'} "
                            f"imports {source}"
                        ),
                    }
                )
    return impact


def trace_bound_canvas_node_impact(
    workspace_dir: Path | None,
    nodes: list[Node],
    edges: list[Edge],
    canvas_id: str,
    node_id: str | None,
) -> dict[str, Any]:
    """Trace canvas edges and repo-local reverse imports from a mounted source node."""
    affected, traversed, total, dormant_ratio = trace_canvas_node_impact(
        nodes, edges, canvas_id, node_id
    )
    root = load_workspace_repo_root(workspace_dir)
    impact: list[dict[str, Any]] = []
    if workspace_dir is not None and node_id and root is not None and _is_git_repo(root):
        roots = default_allowed_code_roots(workspace_dir)
        mounted: dict[str, set[str]] = {}
        for node in nodes:
            if node.status != "active":
                continue
            for attachment in node.attachments:
                if attachment.type == "code_ref":
                    with suppress(OSError, ValueError):
                        resolved = resolve_code_ref_path(
                            attachment.uri, base_dir=workspace_dir, allowed_roots=roots
                        )
                        if (path := _repo_relative_path(root, resolved)) is not None:
                            mounted.setdefault(path, set()).add(node.id)
        sources = {path for path, ids in mounted.items() if node_id in ids}
        impact = [
            row
            for row in _code_impact(root, workspace_dir, mounted, sources)
            if row["node_id"] != node_id
        ]
        downstream_ids = dict.fromkeys(row["node_id"] for row in impact)
        for dependent_id in downstream_ids:
            downstream, edge_ids, _, _ = trace_canvas_node_impact(
                nodes, edges, canvas_id, dependent_id
            )
            affected = list(dict.fromkeys([*affected, dependent_id, *downstream]))
            traversed = list(dict.fromkeys([*traversed, *edge_ids]))
        if impact:
            affected = [nid for nid in affected if nid != node_id]
            dormant_ratio = round(max(0, total - 1 - len(affected)) / total, 4)
    return {
        "affected_node_ids": affected,
        "affected_edge_ids": traversed,
        "total_nodes": total,
        "dormant_ratio": dormant_ratio,
        "code_impact": impact,
    }
