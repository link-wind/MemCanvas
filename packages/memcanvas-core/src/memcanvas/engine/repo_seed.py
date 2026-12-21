from __future__ import annotations

from collections import Counter
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal
from uuid import uuid4

import networkx as nx
from pydantic import ValidationError

from memcanvas.atomic_files import atomic_write_text
from memcanvas.domain.errors import InvalidReferenceError
from memcanvas.domain.models import Attachment, NodeRef
from memcanvas.engine.artifacts import (
    default_allowed_code_roots,
    hydrate_code_ref_attachment,
    load_workspace_repo_root,
    resolve_code_ref_path,
)
from memcanvas.engine.code_symbols import build_repo_symbol_graph
from memcanvas.engine.compaction import analyze_canvas_compaction

from .repo_binding import RepoBindingConfig, read_workspace_meta
from .repo_git import _dirty_files, _git, _is_git_repo
from .repo_onboarding import (
    _agent_guides,
    _build_onboarding_prompt,
    _infer_blueprint_zone,
    _module_for_file,
    _readme_excerpt,
    _seed_memory_draft,
)
from .repo_scan import _RepositoryScan, scan_repository

if TYPE_CHECKING:
    from memcanvas.workspace import MemCanvasWorkspace


def _seed_repo_graph(
    workspace: MemCanvasWorkspace,
    workspace_dir: Path,
    actor_id: str,
    canvas_id: str,
    expected_rev: int,
    repo_root: Path,
    scan: _RepositoryScan,
    mode: Literal["new", "existing"],
    *,
    ignored_globs: list[str] | None = None,
) -> tuple[list[str], list[str], int]:
    nodes: list[dict[str, Any]] = []
    links: list[dict[str, Any]] = []

    def add_node(kind: str, title: str, content: str, **fields: Any) -> str:
        node_id = f"n_{uuid4().hex[:10]}"
        nodes.append(
            {"node_id": node_id, "kind": kind, "title": title, "content": content, **fields}
        )
        return node_id

    def link(src: str, dst: str, relation: str, rationale: str = "") -> None:
        item: dict[str, Any] = {
            "src_ref": NodeRef(canvas_id=canvas_id, node_id=src).to_uri(),
            "dst_ref": NodeRef(canvas_id=canvas_id, node_id=dst).to_uri(),
            "relation": relation,
        }
        if rationale:
            item["rationale"] = rationale
        links.append(item)

    allowed_roots = default_allowed_code_roots(workspace_dir)

    def mount(paths: list[str]) -> list[Attachment]:
        attachments = []
        for path in paths:
            try:
                target = (repo_root / path).resolve()
                if not target.is_relative_to(repo_root):
                    continue
                if resolve_code_ref_path(path, base_dir=workspace_dir) == target:
                    uri = path
                elif resolve_code_ref_path(str(target)) == target:
                    # Workspace-relative paths take precedence when both copies exist.
                    uri = str(target)
                else:
                    continue
            except (OSError, RuntimeError, ValueError):
                continue
            attachment = hydrate_code_ref_attachment(
                Attachment(type="code_ref", title=Path(path).name, uri=uri),
                base_dir=workspace_dir,
                allowed_roots=allowed_roots,
            )
            if attachment.sha256:
                attachments.append(attachment)
        return attachments

    readme_intro = (
        _readme_excerpt(repo_root)
        if mode == "existing" and "README.md" in scan["manifests"]
        else ""
    )
    root_content = (
        f"{readme_intro}\n\nProject architecture and top-level dependencies."
        if readme_intro
        else "Project architecture and top-level dependencies."
    )
    root_id = add_node(
        "module",
        repo_root.name,
        root_content,
        progress="planned" if mode == "new" else "building",
        attachments=mount(scan["root_entry_files"]) if mode == "existing" else [],
        metadata={
            "repo_init_root": str(repo_root),
            "repo_init_mode": mode,
            "zone": _infer_blueprint_zone(repo_root.name, is_root=True),
        },
    )
    recent_commits: list[str] = []
    dirty_count = 0
    if mode == "new":
        decision_id = add_node(
            "decision",
            "Initial architecture",
            "Start with one project module. Introduce boundaries when distinct responsibilities "
            "and their interfaces become clear.",
        )
        evidence_id = add_node(
            "evidence",
            "Initial quality constraints",
            "Record project constraints before selecting dependencies. Verify the main workflow "
            "before marking the architecture verified.",
            source_ref=repo_root.as_uri(),
        )
        link(decision_id, root_id, "depends_on")
        link(evidence_id, decision_id, "supports")
    else:
        is_git_repo = _is_git_repo(repo_root)
        symbol_graph = build_repo_symbol_graph(
            repo_root, ignored_globs=ignored_globs, max_files=300
        )
        sorted_mod_paths = sorted((m["path"] for m in scan["modules"]), key=len, reverse=True)
        symbols_by_mod: dict[str, list[str]] = {m["path"]: [] for m in scan["modules"]}
        file_count_by_mod: Counter[str] = Counter()
        mod_dep_counts: Counter[tuple[str, str]] = Counter()
        for fpath, summary in symbol_graph["files"].items():
            owner = _module_for_file(fpath, sorted_mod_paths)
            if owner is None:
                continue
            file_count_by_mod[owner] += 1
            for sym in summary.get("symbols", ()):
                if sym.get("parent") is None and sym.get("name"):
                    symbols_by_mod[owner].append(str(sym["name"]))
            for target_file in summary.get("imports", ()):
                target_mod = _module_for_file(target_file, sorted_mod_paths)
                if target_mod is not None and target_mod != owner:
                    mod_dep_counts[(owner, target_mod)] += 1

        module_ids: dict[str, str] = {}
        for module in scan["modules"]:
            mpath = module["path"]
            top_syms = list(dict.fromkeys(symbols_by_mod.get(mpath, [])))[:6]
            fcount = file_count_by_mod.get(mpath, 0)
            parts = [f"Repository module in `{mpath}`."]
            if fcount:
                parts.append(f"Indexed {fcount} source file(s).")
            if top_syms:
                parts.append(f"Key symbols: {', '.join(top_syms)}.")
            module_id = add_node(
                "module",
                mpath,
                " ".join(parts),
                progress="building",
                attachments=mount(module["entry_files"]),
                metadata={"zone": _infer_blueprint_zone(mpath)},
            )
            module_ids[mpath] = module_id

        # Prefer stronger imports when breaking cycles, then reduce the complete module DAG.
        imports = nx.DiGraph()
        imports.add_nodes_from(module_ids)
        for src, dst in sorted(mod_dep_counts, key=lambda pair: (-mod_dep_counts[pair], pair)):
            if not nx.has_path(imports, dst, src):
                imports.add_edge(src, dst)
        reduced = nx.transitive_reduction(imports)
        for path, module_id in module_ids.items():
            if reduced.in_degree(path) == 0:
                link(root_id, module_id, "depends_on")
        for src, dst in sorted(reduced.edges):
            weight = mod_dep_counts[src, dst]
            link(
                module_ids[src],
                module_ids[dst],
                "depends_on",
                rationale=f"Detected {weight} static import(s) from {src} to {dst}",
            )

        if scan["manifests"]:
            ref_id = add_node(
                "reference",
                "Repository manifests and README",
                "Project configuration and documentation detected by the repository scan.",
                attachments=mount(scan["manifests"][:12]),
            )
            link(root_id, ref_id, "references")

        if scan["documents"]:
            docs = scan["documents"][:12]
            doc_id = add_node(
                "reference",
                "Project documents",
                "\n".join(f"- `{path}`" for path in docs),
                attachments=mount(docs) if not is_git_repo else [],
            )
            link(root_id, doc_id, "references")

        if is_git_repo:
            log_out = _git(repo_root, "log", "-n", "5", "--format=%h %s") or ""
            recent_commits = [line.strip() for line in log_out.splitlines() if line.strip()]
            dirty_count = len(_dirty_files(repo_root))

        ev_parts = [
            f"The scan inspected {scan['scanned_file_count']} project paths "
            f"({symbol_graph['total_symbols']} symbols indexed).",
            "Module dependencies reflect static imports and directory layout; "
            "runtime coupling and design intent should be confirmed.",
        ]
        if recent_commits:
            ev_parts.append("Recent commits: " + " | ".join(recent_commits[:3]) + ".")
        if dirty_count:
            ev_parts.append(f"Uncommitted work-in-progress files detected: {dirty_count}.")
        evidence_id = add_node(
            "evidence",
            "Repository scan scope",
            " ".join(ev_parts),
            source_ref=repo_root.as_uri(),
        )
    link(evidence_id, root_id, "qualifies")
    saved, _, _ = workspace.canvas.mutate_graph_batch(
        actor_id, canvas_id, expected_rev=expected_rev, nodes=nodes, links=links
    )
    return [node.id for node in saved], recent_commits, dirty_count


def init_canvas_from_repo(
    workspace: MemCanvasWorkspace,
    workspace_dir: Path,
    actor_id: str,
    *,
    canvas_id: str | None = None,
    title: str | None = None,
    mode: Literal["auto", "new", "existing"] = "auto",
    write_agent_guides: bool = False,
    surface: Literal["desktop", "mcp"] = "desktop",
) -> dict[str, Any]:
    from memcanvas.engine.lint import run_epistemic_lint

    repo_root = load_workspace_repo_root(workspace_dir)
    if repo_root is None:
        raise InvalidReferenceError("Bind a repository to this workspace before initializing.")
    if canvas_id is not None:
        workspace.store.get_canvas(canvas_id)
        workspace.scope.require(actor_id, canvas_id, "admin")
    try:
        binding = RepoBindingConfig.model_validate(read_workspace_meta(workspace_dir).get("repo"))
    except ValidationError as exc:
        raise InvalidReferenceError("Invalid repository binding in workspace.json.") from exc
    scan = scan_repository(repo_root, ignored_globs=binding.ignored_globs)
    effective_mode = ("new" if scan["is_empty_project"] else "existing") if mode == "auto" else mode
    guide_updates = _agent_guides(repo_root, workspace_dir.resolve()) if write_agent_guides else {}
    canvas = (
        workspace.canvas.create_canvas(actor_id, title or repo_root.name)
        if canvas_id is None
        else workspace.canvas.get_canvas(actor_id, canvas_id)
    )
    canvas_id = canvas.id
    existing_nodes = workspace.canvas.list_working_nodes(actor_id, canvas_id)
    initialized = any(
        node.status == "active"
        and node.metadata.get("repo_init_root") == str(repo_root)
        and node.metadata.get("repo_init_mode") == effective_mode
        for node in existing_nodes
    )
    recent_commits: list[str] = []
    dirty_count = 0
    if initialized:
        seeded_node_ids: list[str] = []
    else:
        seeded_node_ids, recent_commits, dirty_count = _seed_repo_graph(
            workspace,
            workspace_dir,
            actor_id,
            canvas_id,
            canvas.working_rev,
            repo_root,
            scan,
            effective_mode,
            ignored_globs=binding.ignored_globs,
        )
    _seed_memory_draft(
        workspace_dir,
        repo_root,
        scan,
        effective_mode=effective_mode,
        default_branch=binding.default_branch,
    )
    written_guides = []
    for path, content in guide_updates.items():
        atomic_write_text(path, content)
        written_guides.append(str(path))

    canvas = workspace.canvas.get_canvas(actor_id, canvas_id)
    nodes = workspace.canvas.list_working_nodes(actor_id, canvas_id)
    edges = workspace.canvas.list_working_edges(actor_id, canvas_id)
    return {
        "canvas_id": canvas_id,
        "canvas": canvas.model_dump(mode="json"),
        "working_rev": canvas.working_rev,
        "effective_mode": effective_mode,
        "repo_root": str(repo_root),
        "scan": scan,
        "seeded_node_ids": seeded_node_ids,
        "lint": run_epistemic_lint(workspace, actor_id, canvas_id, base_dir=workspace_dir),
        "compaction": analyze_canvas_compaction(canvas_id, nodes, edges),
        "written_guides": written_guides,
        "suggested_onboarding_prompt": _build_onboarding_prompt(
            repo_root,
            canvas_id,
            scan,
            effective_mode=effective_mode,
            recent_commits=recent_commits,
            dirty_count=dirty_count,
            surface=surface,
        ),
    }
