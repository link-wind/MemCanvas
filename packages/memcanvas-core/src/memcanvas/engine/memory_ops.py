"""Bounded, reference-only edits to working memory, with a per-run inverse."""

import json
import re
from hashlib import sha256
from uuid import uuid4

from memcanvas.domain.errors import ConflictError, InvalidReferenceError, NotFoundError
from memcanvas.domain.models import Node, utc_now
from memcanvas.engine.artifacts import (
    check_code_ref_drift,
    default_allowed_code_roots,
    load_workspace_repo_root,
)
from memcanvas.engine.composition import extract_terms

from .auto_memory import save_node, unsafe
from .hooks import MemoryChangeEvent, MemoryChangeHook
from .memory_salvage import is_owner_decision, jaccard


def memory_snapshot(nodes):
    active = sorted(
        (n for n in nodes if n.status == "active" and n.kind != "capsule"), key=lambda n: n.id
    )
    snapshot = {}
    for i, n in enumerate(active, 1):
        digest = sha256((n.title + "\n" + n.content).strip().encode()).hexdigest()
        snapshot[f"L{i}#{digest[:4]}"] = n
    return snapshot


def is_protected(node, owner_names=()):
    return bool(
        node.metadata.get("pinned")
        or node.metadata.get("provenance") == "human_decision"
        or node.kind == "module"
        or is_owner_decision(node.title + " " + node.content, owner_names)
        or unsafe(node.title)
        or unsafe(node.content)
    )


def _cap(snapshot):
    return max(1, len(snapshot) // 4) if snapshot else 0


def _check(raw, snapshot, used, protected):
    if not isinstance(raw, dict):
        return "invalid_op"
    kind = raw.get("op")
    if kind == "retire":
        if raw.get("reason") not in ("stale", "done", "wrong", "not-a-lesson"):
            return "invalid_reason"
        refs = [raw.get("ref")]
        op = dict(op=kind, ref=refs[0], reason=raw["reason"])
        cost = 1
    elif kind in ("merge", "demote"):
        refs = raw.get("refs")
        if not isinstance(refs, list):
            return "invalid_refs"
        if kind == "merge":
            if not 2 <= len(refs) <= 8:
                return "invalid_refs"
            if raw.get("keep_ref") not in refs:
                return "invalid_keep_ref"
            op = dict(op=kind, refs=refs, keep_ref=raw["keep_ref"])
            cost = len(refs) - 1
        else:
            if not 1 <= len(refs) <= 20:
                return "invalid_refs"
            topic = raw.get("topic")
            if (
                not isinstance(topic, str)
                or not re.fullmatch(r"[\w一-鿿][\w一-鿿 .-]{0,47}", topic)
                or topic.strip().lower() == "archive"
                or unsafe(topic)
            ):
                return "invalid_topic"
            op = dict(op=kind, refs=refs, topic=topic)
            cost = 0
    else:
        return "unknown_op"
    if any(not isinstance(ref, str) or ref not in snapshot for ref in refs):
        return "unknown_or_stale_ref"
    if len(set(refs)) != len(refs):
        return "duplicate_ref"
    if used.intersection(refs):
        return "consumed_ref"
    if protected.intersection(refs):
        return "protected_owner_or_secret"
    return op, refs, cost


def validate_tidy_ops(nodes, raw_ops, owner_names=()):
    snapshot = memory_snapshot(nodes)
    protected = {r for r, n in snapshot.items() if is_protected(n, owner_names)}
    used, ops, skipped = set(), [], []
    remaining = _cap(snapshot)
    for index, raw in enumerate(raw_ops):
        checked = _check(raw, snapshot, used, protected)
        if isinstance(checked, str):
            skipped.append(dict(index=index, reason=checked))
            continue
        op, refs, cost = checked
        if cost > remaining:
            skipped.append(dict(index=index, reason="loss_cap_25pct"))
            remaining = 0
            continue
        remaining -= cost
        used.update(refs)
        ops.append(op)
    return ops, skipped


def propose_deterministic_tidy_ops(ws, ws_dir, cid, owner_names=()):
    rev = ws.store.get_canvas(cid).working_rev
    nodes = ws.store.list_working_nodes(cid)
    snapshot = memory_snapshot(nodes)
    root = load_workspace_repo_root(ws_dir) or ws_dir
    roots = default_allowed_code_roots(ws_dir)
    terms, protected = {}, []
    for ref, n in snapshot.items():
        if is_protected(n, owner_names):
            protected.append(dict(ref=ref, reason="protected_owner_or_secret"))
        elif n.metadata.get("auto_captured") or n.metadata.get("provenance") == "auto_captured":
            terms[ref] = set(extract_terms(n.content or n.title))

    def rank(ref):
        node = snapshot[ref]
        return len(node.content), node.updated_at, node.id

    raw, grouped = [], set()
    ordered = sorted(terms, key=rank, reverse=True)
    for i, keep in enumerate(ordered):
        if keep in grouped:
            continue
        refs = [keep]
        for ref in ordered[i + 1 :]:
            if ref not in grouped and jaccard(terms[keep], terms[ref]) >= 0.60:
                refs.append(ref)
                if len(refs) == 8:
                    break
        if len(refs) > 1:
            grouped.update(refs)
            raw.append(dict(op="merge", refs=refs, keep_ref=keep))
    for ref in terms:
        if ref in grouped:
            continue
        node = snapshot[ref]
        if any(
            a.type == "code_ref"
            and check_code_ref_drift(a, base_dir=root, allowed_roots=roots)["status"]
            in ("stale", "missing")
            for a in node.attachments
        ):
            raw.append(dict(op="retire", ref=ref, reason="stale"))
        elif len(node.content) > 220 and not (
            node.metadata.get("demoted") or node.metadata.get("topic")
        ):
            raw.append(dict(op="demote", refs=[ref], topic="notes"))
    ops, skipped = validate_tidy_ops(nodes, raw, owner_names)
    for op in ops:
        refs = op.get("refs") or [op["ref"]]
        op["titles"] = [(snapshot[r].title or snapshot[r].content)[:100] for r in refs]
    return dict(
        snapshot_rev=rev,
        total_active=len(snapshot),
        max_loss=_cap(snapshot),
        ops=ops,
        skipped=skipped + protected,
    )


def apply_tidy_ops(
    ws,
    ws_dir,
    cid,
    ops=None,
    *,
    expected_rev=None,
    owner_names=(),
    on_change: MemoryChangeHook | None = None,
    on_archive=None,
):
    with ws.store.transaction() as db:
        rev = start = ws.store.get_canvas(cid).working_rev
        if expected_rev is not None and expected_rev != rev:
            raise ConflictError("Memory changed. Preview again.")
        nodes = ws.store.list_working_nodes(cid)
        snapshot = memory_snapshot(nodes)
        if ops is None:
            plan = propose_deterministic_tidy_ops(ws, ws_dir, cid, owner_names)
            ops, skipped = plan["ops"], plan["skipped"]
        else:
            ops, skipped = validate_tidy_ops(nodes, ops, owner_names)
        if not ops:
            return dict(
                run_id=None, applied_rev=rev, applied_count=0, skipped=skipped, can_undo=False
            )
        run_id = uuid4().hex
        edges = [e for e in ws.store.list_working_edges(cid) if e.status == "active"]
        before, after, archived, pending = [], {}, set(), {}
        for op in ops:
            for ref in op.get("refs") or [op["ref"]]:
                if ref == op.get("keep_ref"):
                    continue
                node = snapshot[ref]
                before.append(node.model_dump(mode="json"))
                meta = dict(node.metadata)
                status = "active"
                if op["op"] == "demote":
                    meta.update(topic=op["topic"], demoted=True)
                else:
                    archived.add(f"{cid}@HEAD:{node.id}")
                    status = "archived"
                    if on_archive:
                        pending[node.id] = on_archive(cid, node.id)
                    if op["op"] == "merge":
                        meta["merged_into"] = snapshot[op["keep_ref"]].id
                    else:
                        meta["retired_reason"] = op["reason"]
                saved, rev = save_node(ws, "human", cid, node, metadata=meta, status=status)
                after[node.id] = saved.updated_at.isoformat()
        undo = dict(
            nodes=before,
            versions=after,
            pending=pending,
            edge_ids=[e.id for e in edges if e.src_ref in archived or e.dst_ref in archived],
        )
        now = utc_now().isoformat()
        db.execute(
            """INSERT INTO memory_tidy_runs
            (id,canvas_id,snapshot_rev,applied_rev,status,ops_json,skipped_json,
             undo_snapshot_json,created_at,updated_at) VALUES (?,?,?,?,'applied',?,?,?,?,?)""",
            (
                run_id,
                cid,
                start,
                rev,
                json.dumps(ops),
                json.dumps(skipped),
                json.dumps(undo),
                now,
                now,
            ),
        )
        if on_change:
            kept = len(before) - len(archived)
            summary = f"项目记忆已整理，归档 {len(archived)} 条，归类 {kept} 条。"
            on_change(MemoryChangeEvent(cid, "tidy", summary, {"tidy_run": run_id}))
        return dict(
            run_id=run_id, applied_rev=rev, applied_count=len(ops), skipped=skipped, can_undo=True
        )


def undo_tidy_run(ws, cid, run_id, *, on_undo=None):
    with ws.store.transaction() as db:
        row = db.execute(
            "SELECT * FROM memory_tidy_runs WHERE canvas_id=? AND id=?", (cid, run_id)
        ).fetchone()
        if not row:
            raise NotFoundError("Unknown tidy run")
        if row["status"] != "applied":
            raise ConflictError("Tidy run is not applied")
        undo = json.loads(row["undo_snapshot_json"])
        # Compare only affected nodes. Unrelated edits or removed neighbours are safe.
        current = {n.id: n for n in ws.store.list_working_nodes(cid)}
        for nid, version in undo["versions"].items():
            if nid not in current or current[nid].updated_at.isoformat() != version:
                raise ConflictError("An affected memory has since changed")
        for item in undo["nodes"]:
            _, rev = save_node(ws, "human", cid, Node.model_validate(item))
        for eid in undo["edge_ids"]:
            try:
                _, rev = ws.canvas.update_edge("human", cid, eid, expected_rev=rev, status="active")
            except (InvalidReferenceError, NotFoundError):
                continue
        db.execute(
            "UPDATE memory_tidy_runs SET status='undone',updated_at=? WHERE id=?",
            (utc_now().isoformat(), run_id),
        )
        if on_undo:
            on_undo(cid, run_id, undo)
        return dict(run_id=run_id, working_rev=rev, restored_count=len(undo["nodes"]))
