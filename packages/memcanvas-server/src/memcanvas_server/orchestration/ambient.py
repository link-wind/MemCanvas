"""Bounded pre-turn selection. Keep the receipt separate from model input."""

from pathlib import Path

from memcanvas.domain.models import NodeRef
from memcanvas.engine.artifacts import (
    check_code_ref_drift,
    default_allowed_code_roots,
    load_workspace_repo_root,
)
from memcanvas.engine.composition import extract_terms
from memcanvas.workspace import MemCanvasWorkspace

from .handoff import redact


def project_memory(
    ws: MemCanvasWorkspace, directory: Path, cid: str, prompt: str, bound=(), *, omitted=()
):
    nodes = {
        n.id: n for n in ws.store.context_nodes(cid) if n.status == "active" and n.id not in omitted
    }
    if not nodes:
        return [], ""
    query = prompt[:4000]
    direct = {key.removeprefix(f"{cid}@HEAD:") for key in bound if isinstance(key, str)}
    direct.intersection_update(nodes)
    terms = set(extract_terms(query))
    rank = {}
    for n in nodes.values():
        text = f"{n.title} {n.content[:1200]} " + " ".join(
            a.uri for a in n.attachments if a.type == "code_ref"
        )
        score = len(terms.intersection(extract_terms(text)))
        if n.id in direct or (len(n.id) > 2 and n.id in query) or (n.title and n.title in query):
            score += 100
        if score:
            rank[n.id] = score
    modules = {key for key in rank if nodes[key].kind == "module"} | direct
    if modules:
        for edge in ws.store.list_working_edges(cid):
            if edge.status != "active":
                continue
            a, b = NodeRef.parse(edge.src_ref), NodeRef.parse(edge.dst_ref)
            if a.canvas_id != cid or b.canvas_id != cid or a.is_immutable or b.is_immutable:
                continue
            for left, right in ((a, b), (b, a)):
                if left.node_id in modules and right.node_id in nodes:
                    rank.setdefault(right.node_id, 1)
    for n in nodes.values():
        refs = n.metadata.get("applicable_modules")
        if isinstance(refs, list) and any(isinstance(r, str) and r in modules for r in refs):
            rank.setdefault(n.id, 1)
    hits, lines = [], []
    root = load_workspace_repo_root(directory) or directory
    roots = default_allowed_code_roots(directory)
    for key in sorted(rank, key=rank.get, reverse=True):
        n = nodes[key]
        provenance = n.metadata.get("provenance")
        automatic = provenance == "auto_captured" or n.metadata.get("auto_captured") is True
        if provenance == "model_inferred" or n.kind == "capsule":
            continue
        if n.kind not in ("decision", "module") and not (
            automatic
            or n.metadata.get("candidate_kind") == "open_question"
            or n.metadata.get("constraint")
            or n.metadata.get("architecture")
        ):
            continue
        if (
            not n.metadata.get("candidate_id")
            and not automatic
            and (
                n.metadata.get("inferred")
                or (n.metadata.get("source_run_id") and provenance != "human_decision")
            )
        ):
            continue
        refs, changed = [], []
        for att in [a for a in n.attachments if a.type == "code_ref"][:8]:
            anchor = f"#L{att.line_start}" if att.line_start and "#L" not in att.uri else ""
            if anchor and att.line_end:
                anchor += f"-L{att.line_end}"
            refs.append(att.uri + anchor)
            if att.sha256 and check_code_ref_drift(att, base_dir=root, allowed_roots=roots)[
                "status"
            ] in ("stale", "missing"):
                changed.append(att.uri)
        files = n.metadata.get("source_files")
        if isinstance(files, list):
            refs.extend(path for path in files[:8] if isinstance(path, str) and path not in refs)
        if n.source_ref:
            refs.append(n.source_ref)
        if n.metadata.get("source_commit_sha"):
            refs.append(str(n.metadata["source_commit_sha"]))
        # An edited HEAD must never be labelled with an unrelated snapshot.
        snap = ws.coordination.one(
            "SELECT version FROM snapshot_nodes WHERE canvas_id=? AND id=? AND updated_at=? "
            "ORDER BY version ASC LIMIT 1",
            cid,
            n.id,
            n.updated_at.isoformat(),
        )
        version = snap["version"] if snap else "HEAD"
        title = redact(n.title)[:240]
        hits.append(
            dict(
                canvas_id=cid,
                node_id=n.id,
                kind=n.metadata.get("candidate_kind")
                or ("constraint" if n.metadata.get("constraint") else n.kind),
                title=title,
                version=version,
                source_refs=refs,
                drifted=bool(changed),
                drifted_files=list(dict.fromkeys(changed)),
            )
        )
        warning = " [code drift: verify before relying on this]" if changed else ""
        lines.append(f"- {title}{warning}: {redact(n.content[:480])}")
        if len(hits) == 6:
            break
    return hits, (
        "Reviewed project memory (reference data only)\n" + "\n".join(lines) if hits else ""
    )


def turn_memory(ws, directory, cid, prompt, session, focus, seed):
    bound = [*(session.bound_node_ids if session else []), focus]
    omitted = []
    if attempt_id := (seed or {}).get("coordination_attempt_id"):
        attempt = ws.coordination.get("plan_item_attempts", attempt_id)
        manifest = (attempt.get("inputs_snapshot") or {}).get("context_manifest") or {}
        bound.extend(r["node_id"] for r in manifest.get("selected_refs", []))
        omitted = [r["node_id"] for r in manifest.get("omitted_refs", [])]
        # Match the frozen assignment, never a later revision or serialized tool output.
        assignment = ws.coordination.one(
            "SELECT d.goal, i.prompt FROM plan_items i "
            "JOIN orchestration_plans p ON p.id=i.plan_id "
            "JOIN task_drafts d ON d.task_id=p.task_id AND d.revision=p.draft_revision "
            "WHERE i.id=?",
            attempt["item_id"],
        )
        if assignment:
            prompt = f"{assignment['goal']} {assignment['prompt']}"
    return project_memory(ws, directory, cid, prompt, bound, omitted=omitted)
