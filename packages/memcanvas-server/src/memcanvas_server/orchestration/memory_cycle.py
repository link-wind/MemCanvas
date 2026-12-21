"""M3B Project Deconstruction & Long-Term Memory Cycle: module index, context packing gate, worktree candidate impact, structured candidate review & provenance."""

from __future__ import annotations

import re
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from fastapi import HTTPException
from memcanvas.domain.errors import InvalidReferenceError, NotFoundError
from memcanvas.domain.models import NodeRef
from memcanvas.engine.artifacts import check_code_ref_drift, default_allowed_code_roots, load_workspace_repo_root
from memcanvas.engine.composition import estimate_tokens
from memcanvas.engine.repo_sync import inspect_repo_files
from memcanvas.workspace import MemCanvasWorkspace
from pydantic import AliasChoices, BaseModel, Field

from memcanvas_server.coding.checkout import _git, _is_git_root
from memcanvas_server.coding.worktree import checkout_diff, checkout_for
from memcanvas_server.orchestration.node_hash import content_hash
from memcanvas_server.orchestration.handoff import redact


class CandidateInput(BaseModel, extra="forbid"):
    kind: Literal["decision", "constraint", "open_question"] = "decision"
    title: str = Field(min_length=1, max_length=240)
    content: str = Field(min_length=1, max_length=240)
    applicable_modules: list[str] = Field(default_factory=list, max_length=64)
    target_node_id: str | None = None
    requires_merged_sha: str | None = Field(None, pattern=r"^[a-fA-F0-9]{7,64}$")
    source_commit_sha: str | None = Field(None, pattern=r"^[a-fA-F0-9]{7,64}$")
    test_summary: str = Field("", max_length=240)
    attempt_id: str | None = None


class GenerateCandidatesRequest(BaseModel, extra="forbid"):
    items: list[CandidateInput] | None = Field(None, max_length=32)


class ReviewCandidateRequest(BaseModel, extra="forbid"):
    action: Literal["accept", "reject", "defer", "edit"] = Field(validation_alias=AliasChoices("action", "decision"))
    expected_rev: int
    expected_target_hash: str | None = None
    update_decision_id: str | None = None
    title: str | None = Field(default=None, min_length=1, max_length=240)
    content: str | None = Field(default=None, min_length=1, max_length=240)
    kind: Literal["decision", "constraint", "evidence", "open_question"] | None = None
    applicable_modules: list[str] | None = None


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _node_provenance(node: Any) -> Literal["human_decision", "code_analysis", "model_inferred"]:
    meta = node.metadata or {}
    prov = str(meta.get("provenance") or "").lower()
    if prov in ("human_decision", "code_analysis", "model_inferred"):
        return prov  # type: ignore[return-value]
    if meta.get("repo_init_root") or meta.get("repo_module_path"):
        return "code_analysis"
    if meta.get("source_run_id") or meta.get("inferred"):
        return "model_inferred"
    return "human_decision"


def _local_node_id(canvas_id: str, ref: Any) -> str | None:
    """Do not resolve a snapshot, a bot, or another canvas to a same-named HEAD node."""
    if isinstance(ref, dict):
        if ref.get("kind", "node") != "node" or ref.get("version") is not None:
            return None
        if (ref.get("canvas_id") or canvas_id) != canvas_id:
            return None
        ref = ref.get("ref") or ref.get("node_id")
    if not isinstance(ref, str) or not ref:
        return None
    if "@" not in ref:
        return ref
    try:
        parsed = NodeRef.parse(ref)
    except InvalidReferenceError:
        return None
    return parsed.node_id if parsed.canvas_id == canvas_id and not parsed.is_immutable else None


def _attempt_scope(repo: Any, task: dict[str, Any], attempt: dict[str, Any]) -> list[str]:
    # A later plan revision may have changed the task-wide refs. Read the executed one.
    draft = repo.draft(task, attempt["plan_revision"])
    auth = (draft or {}).get("authorization") or {}
    manifest = (attempt.get("inputs_snapshot") or {}).get("context_manifest") or {}
    omitted = {row["node_id"] for row in manifest.get("omitted_refs", [])}
    refs = [*auth.get("nodes", []), *auth.get("item_nodes", {}).get(attempt["item_key"], [])]
    return list(dict.fromkeys(nid for ref in refs
                              if (nid := _local_node_id(task["canvas_id"], ref)) and nid not in omitted))


def module_index(
    ws: MemCanvasWorkspace,
    directory: Path,
    canvas_id: str,
    *,
    refresh_static: bool = False,
) -> dict[str, Any]:
    """Build project module index with entrypoints, dependencies, provenance & reverse task links without overwriting human layout or decisions."""
    ws.scope.require("human", canvas_id, "read")
    canvas = ws.store.get_canvas(canvas_id)
    all_nodes = ws.store.context_nodes(canvas_id)
    active_nodes = [n for n in all_nodes if n.status == "active"]
    active_edges = ws.store.context_edges(canvas_id, {node.id for node in active_nodes})
    view_states = {v.node_id: v for v in ws.store.list_view_states(canvas_id)}

    # A task can cite the same module in multiple items and also create evidence for it.
    task_links: dict[str, dict[str, dict[str, Any]]] = {}
    for row in ws.coordination.rows(
        """SELECT t.id AS task_id, t.task_number, t.title, t.status, t.references_json,
                  i.item_key, i.node_refs_json, NULL AS accepted_node_id
           FROM coordination_tasks t
           LEFT JOIN orchestration_plans p ON p.id=t.active_plan_id
           LEFT JOIN plan_items i ON i.plan_id=p.id
           WHERE t.canvas_id=?
           UNION ALL
           SELECT t.id, t.task_number, t.title, t.status, NULL, NULL, c.applicable_modules_json,
                  c.accepted_node_id
           FROM memory_candidates c JOIN coordination_tasks t ON t.id=c.task_id AND t.canvas_id=c.canvas_id
           WHERE c.canvas_id=? AND c.status='accepted'""",
        canvas_id, canvas_id,
    ):
        refs = [*(row.get("node_refs") or []), *(row.get("references") or []), row["accepted_node_id"]]
        for ref in refs:
            nid = _local_node_id(canvas_id, ref)
            if nid:
                task_links.setdefault(nid, {}).setdefault(row["task_id"], {
                    key: row[key] for key in ("task_id", "task_number", "title", "status", "item_key")
                })

    deps_by_node: dict[str, list[dict[str, str]]] = {}
    for edge in active_edges:
        src = NodeRef.parse(edge.src_ref)
        dst = NodeRef.parse(edge.dst_ref)
        if src.canvas_id == canvas_id and dst.canvas_id == canvas_id:
            deps_by_node.setdefault(src.node_id, []).append(
                {"target_node_id": dst.node_id, "relation": edge.relation, "rationale": edge.rationale}
            )

    repo_root = load_workspace_repo_root(directory)
    missing_info: list[str] = []
    if repo_root is None:
        missing_info.append("no_repo_bound")
    elif not refresh_static and not any(n.attachments for n in active_nodes):
        missing_info.append("static_index_deferred")

    modules: list[dict[str, Any]] = []
    covered_dirs: set[str] = set()
    for node in active_nodes:
        code_refs = [
            {
                "id": att.id,
                "uri": att.uri,
                "title": att.title,
                "line_start": att.line_start,
                "line_end": att.line_end,
                "sha256": att.sha256,
            }
            for att in node.attachments
            if att.type == "code_ref"
        ]
        for ref in code_refs:
            parts = ref["uri"].split("/")
            if len(parts) > 1:
                covered_dirs.add(parts[0])
        vs = view_states.get(node.id)
        modules.append(
            {
                "id": node.id,
                "kind": node.kind,
                "title": node.title,
                "purpose": node.content[:300],
                "provenance": _node_provenance(node),
                "status": node.status,
                "entrypoints": [ref["uri"] for ref in code_refs],
                "code_refs": code_refs,
                "dependencies": deps_by_node.get(node.id, []),
                "linked_tasks": list(task_links.get(node.id, {}).values()),
                "layout_pinned": bool(vs and vs.pinned_by_user),
                "position": {"x": vs.x, "y": vs.y} if vs else None,
                "content_hash": content_hash(node),
                "metadata": node.metadata,
            }
        )

    inferred_candidates: list[dict[str, Any]] = []
    if refresh_static and repo_root is not None and repo_root.is_dir():
        listing = inspect_repo_files(ws, directory, canvas_id)
        by_top: dict[str, list[str]] = {}
        for entry in listing.get("files", []):
            p = entry["path"]
            top = p.split("/")[0] if "/" in p else "."
            by_top.setdefault(top, []).append(p)
        for top, files in sorted(by_top.items()):
            if top in covered_dirs:
                continue
            entries = [
                f
                for f in files
                if Path(f).name in ("main.py", "app.py", "index.ts", "index.tsx", "__init__.py", "lib.rs", "README.md")
            ][:5] or files[:3]
            inferred_candidates.append(
                {
                    "module_key": top,
                    "title": top,
                    "provenance": "code_analysis",
                    "status": "candidate",
                    "file_count": len(files),
                    "entrypoints": entries,
                    "note": "Static scan candidate; never overwrites human decisions or manual layout.",
                }
            )

    return {
        "canvas_id": canvas_id,
        "working_rev": canvas.working_rev,
        "latest_version": canvas.latest_version,
        "repo_bound": repo_root is not None,
        "static_refreshed": refresh_static,
        "missing_info": missing_info,
        "modules": modules,
        "inferred_candidates": inferred_candidates,
    }


def compare_memory_version(
    ws: MemCanvasWorkspace,
    canvas_id: str,
    *,
    node_id: str,
    snapshot_version: int | None = None,
    attempt_id: str | None = None,
) -> dict[str, Any]:
    """Read-only comparison between a historical/runtime version of a memory node and its current state."""
    ws.scope.require("human", canvas_id, "read")
    canvas = ws.store.get_canvas(canvas_id)
    current = None
    try:
        current = ws.store.get_working_node(canvas_id, node_id)
    except NotFoundError:
        current = None

    historical: dict[str, Any] | None = None
    if attempt_id:
        att = ws.coordination.get("plan_item_attempts", attempt_id)
        plan = ws.coordination.get("orchestration_plans", att["plan_id"])
        task = ws.coordination.get("coordination_tasks", plan["task_id"])
        if task["canvas_id"] != canvas_id:
            raise HTTPException(404, "Attempt unavailable on this canvas.")
        manifest = (att.get("inputs_snapshot") or {}).get("context_manifest") or {}
        for ref in manifest.get("selected_refs", []):
            if ref.get("node_id") == node_id:
                historical = {
                    "source": "attempt_runtime",
                    "attempt_id": attempt_id,
                    "version": ref.get("working_rev"),
                    "hash": ref.get("hash"),
                    "title": ref.get("title"),
                    "content": ref.get("content"),
                }
                break
        if historical is None and not any(
            r.get("node_id") == node_id for r in manifest.get("omitted_refs", [])
        ):
            draft = ws.coordination.draft(task, plan["draft_revision"])
            for n in (draft.get("authorization") or {}).get("nodes", []):
                if _local_node_id(canvas_id, n) == node_id:
                    historical = {
                        "source": "draft_authorization",
                        "attempt_id": attempt_id,
                        "version": draft["frozen_rev"],
                        "hash": n.get("hash"),
                        "title": n.get("title"),
                        "content": n.get("summary"),
                    }
                    break

    if historical is None and snapshot_version is not None:
        snap = ws.store.get_snapshot(canvas_id, snapshot_version)
        snap_node = next((n for n in snap.nodes if n.id == node_id), None)
        if snap_node is None:
            raise NotFoundError(f"Node '{node_id}' not found in snapshot v{snapshot_version}.")
        historical = {
            "source": "canvas_snapshot",
            "version": snapshot_version,
            "hash": content_hash(snap_node),
            "title": snap_node.title,
            "content": snap_node.content,
            "metadata": snap_node.metadata,
        }

    current_hash = content_hash(current) if current else None
    return {
        "canvas_id": canvas_id,
        "node_id": node_id,
        "read_only": True,
        "historical": historical,
        "current": (
            {
                "working_rev": canvas.working_rev,
                "hash": current_hash,
                "title": current.title,
                "content": current.content,
                "status": current.status,
                "metadata": current.metadata,
                "attachments": [a.model_dump(mode="json") for a in current.attachments],
            }
            if current
            else None
        ),
        "changed": bool(historical and historical.get("hash") != current_hash),
    }


def pack_item_context(
    state: Any,
    task: dict[str, Any],
    item: dict[str, Any],
    draft: dict[str, Any],
    *,
    token_budget: int | None = None,
) -> dict[str, Any]:
    """Pack accepted memory for a coordination item right before dispatch, checking drift, contracts & required constraint budget."""
    ws: MemCanvasWorkspace = state.workspace
    cid = task["canvas_id"]
    ws.scope.require("human", cid, "read")
    budget = token_budget or int((item.get("frozen") or {}).get("context_budget") or 2400)
    canvas = ws.store.get_canvas(cid)
    repo_root = load_workspace_repo_root(state.workspace_dir)
    allowed_roots = default_allowed_code_roots(state.workspace_dir)

    auth = draft.get("authorization") or {}
    frozen_refs = [*auth.get("nodes", []), *auth.get("item_nodes", {}).get(item["item_key"], [])]
    raw_refs = [*frozen_refs, *(item.get("node_refs") or [])]
    expected_hashes = {nid: n["hash"] for n in frozen_refs if (nid := _local_node_id(cid, n))}

    selected_refs: list[dict[str, Any]] = []
    omitted_refs: list[dict[str, Any]] = []
    blocking_errors: list[dict[str, Any]] = []
    tokens_used = 0

    # Check mounted Capsule L1/L2 contract conflicts if any active capsule is mounted
    working_nodes = ws.store.context_nodes(cid)
    mounted_capsules = [n for n in working_nodes if n.kind == "capsule" and n.status == "active"]
    if mounted_capsules and (raw_refs or (draft.get("authorization") or {}).get("nodes")):
        findings = [
            f.model_dump(mode="json")
            for f in ws.service.validate_composition("human", cid)
            if f.tier in ("L1", "L2")
        ]
        if findings:
            blocking_errors.append(
                {"code": "contract_conflict", "findings": findings}
            )

    # Gather referenced active nodes (never proposed/rejected/archived!)
    seen_ids: set[str] = set()
    eligible_ids = {node.id for node in working_nodes}
    target_nodes = []
    for ref in raw_refs:
        nid = _local_node_id(cid, ref)
        if not nid or nid in seen_ids:
            continue
        seen_ids.add(nid)
        try:
            node = ws.store.get_working_node(cid, nid)
        except NotFoundError:
            blocking_errors.append({"code": "missing_node_ref", "node_id": nid})
            continue
        if node.status != "active" or node.id not in eligible_ids:
            blocking_errors.append({"code": "unaccepted_memory_ref", "node_id": nid, "status": node.status})
            continue
        target_nodes.append(node)

    # Also include active hard constraints linked to referenced modules via edges
    if target_nodes:
        active_by_id = {n.id: n for n in working_nodes if n.status == "active"}
        for edge in ws.store.list_working_edges(cid):
            if edge.status != "active":
                continue
            src = NodeRef.parse(edge.src_ref)
            dst = NodeRef.parse(edge.dst_ref)
            if src.canvas_id != cid or dst.canvas_id != cid:
                continue
            for a_id, b_id in ((src.node_id, dst.node_id), (dst.node_id, src.node_id)):
                if a_id in seen_ids and b_id not in seen_ids and b_id in active_by_id:
                    nbr = active_by_id[b_id]
                    if nbr.metadata.get("severity") == "hard" or nbr.metadata.get("constraint"):
                        seen_ids.add(b_id)
                        target_nodes.append(nbr)

    # Sort required constraints first so non-required items omit before constraints
    target_nodes.sort(
        key=lambda n: (
            0 if (n.metadata.get("severity") == "hard" or n.metadata.get("constraint")) else 1,
            n.id,
        )
    )

    for node in target_nodes:
        required = bool(node.metadata.get("severity") == "hard" or node.metadata.get("constraint"))
        node_hash = content_hash(node)
        if node.id in expected_hashes and expected_hashes[node.id] != node_hash:
            blocking_errors.append(
                {
                    "code": "context_version_drift",
                    "node_id": node.id,
                    "expected_hash": expected_hashes[node.id],
                    "current_hash": node_hash,
                }
            )
            continue

        # Check code_ref fingerprint drift on referenced nodes
        for att in node.attachments:
            if att.type == "code_ref" and att.sha256:
                drift = check_code_ref_drift(
                    att,
                    base_dir=repo_root or state.workspace_dir,
                    allowed_roots=allowed_roots,
                )
                if drift.get("status") in ("stale", "missing"):
                    blocking_errors.append(
                        {
                            "code": "code_ref_drift",
                            "node_id": node.id,
                            "uri": att.uri,
                            "drift_status": drift.get("status"),
                        }
                    )

        cost = estimate_tokens(f"{node.title}\n{node.content}")
        if tokens_used + cost > budget:
            if required:
                blocking_errors.append(
                    {
                        "code": "required_constraint_truncated",
                        "node_id": node.id,
                        "title": node.title,
                        "tokens_needed": cost,
                        "budget": budget,
                    }
                )
            else:
                omitted_refs.append(
                    {
                        "node_id": node.id,
                        "title": node.title,
                        "reason": "token_budget_exceeded",
                        "tokens_needed": cost,
                    }
                )
            continue

        tokens_used += cost
        selected_refs.append(
            {
                "node_id": node.id,
                "kind": node.kind,
                "title": redact(node.title),
                "content": redact(node.content),
                "hash": node_hash,
                "working_rev": canvas.working_rev,
                "required": required,
                "tokens": cost,
            }
        )

    return {
        "packed_at_rev": canvas.working_rev,
        "token_budget": budget,
        "tokens_used": tokens_used,
        "selected_refs": selected_refs,
        "omitted_refs": omitted_refs,
        "blocking_errors": blocking_errors,
    }


def worktree_candidate_impact(
    ws: MemCanvasWorkspace, directory: Path, canvas_id: str, checkout_id: str
) -> dict[str, Any]:
    """Compute candidate impact strictly inside an unmerged worktree without touching mainline canvas or fingerprints."""
    ws.scope.require("human", canvas_id, "read")
    record = checkout_for(ws, directory, checkout_id, write=False, canvas_id=canvas_id)
    diff_info = checkout_diff(record)
    changed_files = sorted(
        set(diff_info.get("committed_files", [])) | set(diff_info.get("uncommitted_files", []))
    )
    active_nodes = [n for n in ws.store.list_working_nodes(canvas_id) if n.status == "active"]
    direct_ids: list[str] = []
    for node in active_nodes:
        for att in node.attachments:
            if att.type == "code_ref" and any(
                att.uri == f or att.uri.endswith(f"/{f}") or f.endswith(att.uri)
                for f in changed_files
            ):
                direct_ids.append(node.id)
                break
    # Compute intra-canvas downstream dependents (read-only, never touching mainline)
    dependents_map: dict[str, set[str]] = {}
    for edge in ws.store.list_working_edges(canvas_id):
        if edge.status != "active":
            continue
        src = NodeRef.parse(edge.src_ref)
        dst = NodeRef.parse(edge.dst_ref)
        if src.canvas_id == canvas_id and dst.canvas_id == canvas_id:
            dependents_map.setdefault(dst.node_id, set()).add(src.node_id)
    downstream_ids: set[str] = set()
    frontier = list(direct_ids)
    while frontier:
        cur = frontier.pop()
        for dep in dependents_map.get(cur, ()):
            if dep not in direct_ids and dep not in downstream_ids:
                downstream_ids.add(dep)
                frontier.append(dep)
    node_titles = {n.id: n.title for n in active_nodes}
    return {
        "scope": "worktree_candidate",
        "checkout_id": record.id,
        "branch_name": record.branch_name,
        "mainline_untouched": True,
        "changed_files": changed_files,
        "directly_affected_nodes": [{"id": nid, "title": node_titles.get(nid, nid)} for nid in direct_ids],
        "downstream_affected_nodes": [
            {"id": nid, "title": node_titles.get(nid, nid)} for nid in sorted(downstream_ids)
        ],
    }


_LOG = re.compile(
    r"[\x00-\x1f\x7f\u2028\u2029]|\x60\x60\x60|[{}]|(?:^|\s)(?:[$>]\s|"
    r"(?:user|assistant|system|tool(?:_calls?)?|stdout|stderr|用户|助手|工具|日志|命令|输出)\s*[:：])"
    r"|\b(?:traceback|exit[_ ]code|tool_call_id|DEBUG|INFO|ERROR|WARN)\b|\[redacted\]|"
    r"^\s*(?:pytest\s|npm (?:run|test)|git\s+[a-z-]+\b|python[3 ]|bash |curl |\d{4}-\d\d-\d\d[T ])",
    re.I,
)
_RULE = re.compile(
    r"^(decision|constraint|architecture|open_question|决策|约束|架构|规则|未决问题)\s*[:：]\s*(.+)$",
    re.I,
)


def _clean(text: str, *, conclusion=False) -> bool:
    if not text.strip() or len(text) > 240 or _LOG.search(text) or redact(text) != text:
        return False
    if conclusion and text.strip(" .!。！").lower() in {
        "done",
        "completed",
        "success",
        "verified",
        "tests passed",
        "all tests passed",
        "测试通过",
        "验证通过",
        "已完成",
        "全部通过",
    }:
        return False
    if conclusion and (len(text.strip()) < 4 or re.search(r"[。！？!?].+|\.\s+\S", text.strip())):
        return False
    return True


def _test_result(text: str) -> bool:
    # Allow a compact test result, never persist the command or its output stream.
    return bool(
        re.search(r"\b(?:passed|passes|tests? ok|cold starts?)\b|通过|核对", text, re.I)
        and _clean(text.removeprefix("pytest "))
        and not re.search(r"(?<!0 )\bfailed\b|失败|[|;&]", text, re.I)
    )


def _distill(attempt):
    handoff = attempt["handoff"]
    text = str(handoff.get("summary") or "").strip()
    # Some direct CLI adapters prepend Git's two-line commit receipt.
    text = re.sub(r"^\[[^\n]+ [0-9a-f]{7,40}\] [^\n]+\n +\d+ files? changed[^\n]*\n", "", text)
    if not _clean(text, conclusion=True):
        return None
    kind = "decision"
    if match := _RULE.fullmatch(text):
        label, text = match.groups()
        kind = {
            "constraint": "constraint",
            "约束": "constraint",
            "open_question": "open_question",
            "未决问题": "open_question",
        }.get(label.lower(), "decision")
    elif not re.search(
        r"必须|禁止|不得|应当|仅在|抛出?|保持|采用|"
        r"\b(?:must|never|always|requires?|switched to|made lazy|keep)\b",
        text,
        re.I,
    ):
        return None
    if not _clean(text, conclusion=True):
        return None
    return CandidateInput(kind=kind, title=text[:100], content=text, attempt_id=attempt["id"])


def _files(handoff):
    return [
        path
        for path in handoff.get("changed_files", [])
        if isinstance(path, str)
        and _clean(path)
        and not path.startswith(("[", "/"))
        and ".." not in Path(path).parts
    ][:8]


def generate_memory_candidates(
    ws: MemCanvasWorkspace,
    directory: Path,
    task_id: str,
    req: GenerateCandidatesRequest,
    *,
    verified_id: str | None = None,
) -> list[dict[str, Any]]:
    repo = ws.coordination
    task = repo.get("coordination_tasks", task_id)
    cid = task["canvas_id"]
    ws.scope.require("human", cid, "write")
    created = []
    with ws.store.transaction():
        canvas = ws.store.get_canvas(cid)
        verified = {
            a["id"]: a
            for a in repo.attempts(task_id)
            if a["status"] == a["verification_status"] == "verified"
            and a["run_status"] == "completed"
            and a["handoff"]
            and a["handoff"].get("run_id") == a["run_id"]
            and (not verified_id or a["id"] == verified_id)
        }
        if not verified and verified_id:
            return []
        if not verified:
            raise HTTPException(409, {"reason": "no_verified_evidence"})
        auto = not req.items
        specs = req.items or [spec for a in verified.values() if (spec := _distill(a))]
        for spec in specs:
            att = verified.get(spec.attempt_id) if spec.attempt_id else list(verified.values())[-1]
            if not att:
                raise HTTPException(409, {"reason": "unverified_attempt"})
            if auto and repo.one(
                "SELECT id FROM memory_candidates WHERE task_id=? AND attempt_id=?",
                task_id,
                att["id"],
            ):
                continue
            h = att["handoff"]
            sha = h.get("merged_sha") or h.get("tested_sha")
            if spec.source_commit_sha and spec.source_commit_sha not in (
                h.get("merged_sha"),
                h.get("tested_sha"),
                h.get("candidate_tested_sha"),
            ):
                raise HTTPException(409, {"reason": "unverified_commit"})
            if spec.test_summary and not _test_result(spec.test_summary):
                raise HTTPException(422, {"reason": "invalid_test_summary"})
            summary = h.get("candidate_test_summary") or ""
            if not _test_result(summary):
                summary = ""
            tests = sum(
                1
                for cmd in h.get("commands", [])
                if cmd.get("exit_code") == 0
                and re.search(r"\b(?:pytest|vitest|test|unittest)\b", cmd.get("command", ""))
            )
            if tests and not summary:
                summary = f"{tests} test commands passed"
            if not (sha or summary or _files(h)):
                if auto:
                    continue
                raise HTTPException(409, {"reason": "no_verified_evidence"})
            if not _clean(spec.title) or not _clean(spec.content, conclusion=True):
                raise HTTPException(422, {"reason": "invalid_conclusion"})
            old_value = target_hash = None
            if spec.target_node_id:
                target = ws.store.get_working_node(cid, spec.target_node_id)
                if target.status != "active" or not ws.store.accepted_source(target):
                    raise HTTPException(409, {"reason": "invalid_target"})
                old_value, target_hash = target.content, content_hash(target)
            cand_id = f"mcand_{uuid.uuid4().hex[:12]}"
            repo.insert(
                "memory_candidates",
                id=cand_id,
                canvas_id=cid,
                task_id=task_id,
                item_id=att["item_id"],
                attempt_id=att["id"],
                run_id=att["run_id"],
                kind=spec.kind,
                title=spec.title.strip(),
                content=spec.content.strip(),
                old_value=old_value,
                applicable_modules=spec.applicable_modules
                if "applicable_modules" in spec.model_fields_set
                else _attempt_scope(repo, task, att),
                source_run_id=att["run_id"],
                source_commit_sha=spec.source_commit_sha or sha,
                requires_merged_sha=spec.requires_merged_sha or h.get("merged_sha"),
                test_summary=spec.test_summary or summary,
                base_working_rev=canvas.working_rev,
                target_node_id=spec.target_node_id,
                target_hash=target_hash,
                status="pending",
                created_at=_now(),
                updated_at=_now(),
            )
            created.append(repo.get("memory_candidates", cand_id))
    return created


def list_memory_candidates(
    ws: MemCanvasWorkspace, canvas_id: str, *, task_id: str | None = None
) -> list[dict[str, Any]]:
    ws.scope.require("human", canvas_id, "read")
    canvas = ws.store.get_canvas(canvas_id)
    rows = ws.coordination.rows(
        "SELECT * FROM memory_candidates WHERE canvas_id=? AND (? IS NULL OR task_id=?) ORDER BY created_at DESC",
        canvas_id,
        task_id,
        task_id,
    )
    out = []
    for row in rows:
        stale = row["status"] == "pending" and row["base_working_rev"] != canvas.working_rev
        target_changed = False
        if row.get("target_node_id"):
            try:
                live = ws.store.get_working_node(canvas_id, row["target_node_id"])
                target_changed = content_hash(live) != row.get("target_hash")
            except NotFoundError:
                target_changed = True
        out.append({**row, "stale_rev": stale, "target_changed": target_changed, "current_working_rev": canvas.working_rev})
    return out


def review_memory_candidate(
    ws: MemCanvasWorkspace,
    directory: Path,
    canvas_id: str,
    candidate_id: str,
    req: ReviewCandidateRequest,
) -> dict[str, Any]:
    """Per-item edit / accept / reject / defer with version, conflict, duplicate & merged-mainline guards."""
    ws.scope.require("human", canvas_id, "write")
    repo = ws.coordination
    with ws.store.transaction():
        cand = repo.get("memory_candidates", candidate_id)
        if cand["canvas_id"] != canvas_id:
            raise HTTPException(404, "Memory candidate not found on this canvas.")
        if cand["status"] in ("accepted", "rejected"):
            raise HTTPException(
                409,
                {
                    "reason": "already_reviewed",
                    "message": f"Candidate was already {cand['status']}.",
                    "candidate": cand,
                },
            )

        canvas = ws.store.get_canvas(canvas_id)
        if req.action in ("edit", "accept") and (
            not _clean(req.title or cand["title"]) or not _clean(req.content or cand["content"], conclusion=True)
            or (req.kind == "evidence" and cand["kind"] != "evidence")
        ):
            raise HTTPException(409, {"reason": "invalid_conclusion"})
        if req.action == "edit":
            patch: dict[str, Any] = {}
            if req.title is not None:
                patch["title"] = req.title
            if req.content is not None:
                patch["content"] = req.content
            if req.kind is not None:
                patch["kind"] = req.kind
            if req.applicable_modules is not None:
                patch["applicable_modules"] = req.applicable_modules
            if patch:
                repo.update("memory_candidates", candidate_id, **patch)
            return {"candidate": repo.get("memory_candidates", candidate_id), "working_rev": canvas.working_rev}

        if req.action == "defer":
            repo.update("memory_candidates", candidate_id, status="deferred", reviewed_by="human", reviewed_at=_now())
            return {"candidate": repo.get("memory_candidates", candidate_id), "working_rev": canvas.working_rev}

        if req.action == "reject":
            repo.update("memory_candidates", candidate_id, status="rejected", reviewed_by="human", reviewed_at=_now())
            return {"candidate": repo.get("memory_candidates", candidate_id), "working_rev": canvas.working_rev}

        # Accept: strict revision, target hash & merged-mainline guards!
        if req.expected_rev != canvas.working_rev:
            raise HTTPException(
                409,
                {
                    "reason": "stale_writeback",
                    "message": "Canvas revision changed during review. Refresh and re-verify before accepting.",
                    "expected_rev": req.expected_rev,
                    "current_rev": canvas.working_rev,
                },
            )
        target_id = cand.get("target_node_id")
        if req.update_decision_id:
            if target_id and target_id != req.update_decision_id:
                raise HTTPException(409, {"reason": "target_mismatch"})
            if req.kind != "decision" or not req.expected_target_hash or not req.content or not req.title:
                raise HTTPException(409, {"reason": "decision_review_required"})
            if req.update_decision_id not in cand.get("applicable_modules", []) and not target_id:
                raise HTTPException(409, {"reason": "target_outside_scope"})
            target_id = req.update_decision_id
        target = None
        if target_id:
            target = ws.store.get_working_node(canvas_id, target_id)
            live_hash = content_hash(target)
            if target.status != "active" or not ws.store.accepted_source(target) or (req.update_decision_id and (
                target.kind != "decision" or target.metadata.get("constraint") or target.metadata.get("severity") == "hard"
            )):
                raise HTTPException(409, {"reason": "invalid_target"})
            hashes = [h for h in (req.expected_target_hash, cand.get("target_hash")) if h]
            if not hashes or any(live_hash != h for h in hashes):
                raise HTTPException(409, {
                    "reason": "target_conflict",
                    "message": "Target memory node changed during review; preserving candidate without overwriting.",
                    "current_hash": live_hash,
                    "current_content": target.content,
                })
        if cand.get("requires_merged_sha"):
            root = load_workspace_repo_root(directory)
            if not root or not _is_git_root(root) or _git(
                root, "merge-base", "--is-ancestor", cand["requires_merged_sha"], "HEAD"
            ) is None:
                raise HTTPException(
                    409,
                    {
                        "reason": "unmerged_source",
                        "message": "Candidate claims mainline code that has not been merged yet.",
                        "requires_merged_sha": cand["requires_merged_sha"],
                    },
                )

        title = req.title or cand["title"]
        content = req.content or cand["content"]
        kind = req.kind or cand["kind"]
        # Map candidate kind onto MemCanvas NodeKind
        node_kind = (
            "question"
            if kind == "open_question"
            else "decision"
            if kind == "constraint"
            else kind
        )
        if target and target.kind != node_kind:
            raise HTTPException(409, {"reason": "target_kind_mismatch"})
        if target and node_kind == "decision":
            constraint = target.metadata.get("constraint") or target.metadata.get("severity") == "hard"
            if bool(constraint) != (kind == "constraint"):
                raise HTTPException(409, {"reason": "target_kind_mismatch"})
        modules = list(dict.fromkeys(req.applicable_modules
            if req.applicable_modules is not None else cand.get("applicable_modules", [])))
        for nid in modules:
            module = ws.store.get_working_node(canvas_id, nid)
            if module.status != "active" or not ws.store.accepted_source(module):
                raise HTTPException(409, {"reason": "inactive_module", "node_id": nid})
        attempt = repo.one("SELECT handoff_json FROM plan_item_attempts WHERE id=?", cand["attempt_id"])
        metadata = {
            **(target.metadata if target else {}),
            "source_files": _files((attempt or {}).get("handoff") or {}),
            "provenance": "human_decision",
            "candidate_id": candidate_id,
            "candidate_kind": kind,
            **({"constraint": True, "severity": "hard"} if kind == "constraint" else {}),
            "source_task_id": cand.get("task_id"),
            "source_item_id": cand.get("item_id"),
            "source_attempt_id": cand.get("attempt_id"),
            "source_run_id": cand.get("source_run_id"),
            "source_commit_sha": cand.get("source_commit_sha"),
            "test_summary": cand.get("test_summary"),
            "applicable_modules": list(dict.fromkeys([
                *((target.metadata.get("applicable_modules") or []) if target else []),
                *(nid for nid in modules if nid != target_id),
            ])),
        }
        write_rev = canvas.working_rev
        if target:
            previous = ws.store.get_snapshot(canvas_id, canvas.latest_version) if canvas.latest_version else None
            stored = next((n for n in previous.nodes if n.id == target.id), None) if previous else None
            if not stored or content_hash(stored) != content_hash(target):
                # The review transaction must also preserve a previously unsnapshotted decision.
                _, write_rev = ws.canvas.commit_snapshot(
                    "human", canvas_id, expected_rev=write_rev,
                    commit_msg=f"Before updating {target.title[:80]}",
                )
        node, new_rev = ws.canvas.upsert_node(
            "human",
            canvas_id,
            expected_rev=write_rev,
            node_id=target_id,
            attachments=target.attachments if target else None,
            source_ref=target.source_ref if target else None,
            progress=target.progress if target else None,
            kind=node_kind,  # type: ignore[arg-type]
            title=title,
            content=content,
            status="active",
            metadata=metadata,
        )
        if not target:
            for nid in modules:
                _, new_rev = ws.canvas.link_nodes(
                    "human", canvas_id, expected_rev=new_rev,
                    src_ref=NodeRef(canvas_id=canvas_id, node_id=node.id).to_uri(),
                    dst_ref=NodeRef(canvas_id=canvas_id, node_id=nid).to_uri(),
                    relation="references", rationale=f"Task evidence · {candidate_id}",
                )
        # Create immutable snapshot so prior versions remain readable even after future edits!
        snap, new_rev = ws.canvas.commit_snapshot(
            "human",
            canvas_id,
            expected_rev=new_rev,
            commit_msg=f"Accept memory candidate {candidate_id}: {title[:80]}",
        )
        repo.update(
            "memory_candidates",
            candidate_id,
            status="accepted",
            title=title,
            content=content,
            kind=kind,
            applicable_modules=modules,
            target_node_id=target_id,
            target_hash=content_hash(target) if target else None,
            old_value=target.content if target else None,
            accepted_node_id=node.id,
            snapshot_version=snap.version,
            reviewed_by="human",
            reviewed_at=_now(),
        )
        return {
            "candidate": repo.get("memory_candidates", candidate_id),
            "node": node.model_dump(mode="json"),
            "working_rev": new_rev,
            "snapshot_version": snap.version,
        }
