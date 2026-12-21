"""Collect observed execution facts and construct bounded, untrusted downstream inputs."""
import hashlib
import json
import re
from pathlib import Path

from memcanvas.engine.artifacts import load_workspace_repo_root
from memcanvas.storage.run_repo import ExecutionCheckout
from memcanvas_server.coding.checkout import _dirty_paths,_git_fingerprints,_head,_is_git_root,_git

def digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,allow_nan=False).encode()).hexdigest()

def redact(text):
    text=re.sub(r"(?i)(?:bearer\s+|(?:api[_-]?key|token|password|secret)\b[\"']?\s*[:=]\s*[\"']?)[^\s\"',}]+|(?:sk-|ghp_|github_pat_)[A-Za-z0-9_-]+","[redacted]",text)
    return re.sub(r"(?s)-----BEGIN [^-]*PRIVATE KEY-----.*?-----END [^-]*PRIVATE KEY-----","[redacted]",text)

def baseline(directory):
    root=load_workspace_repo_root(directory)
    git=root and _is_git_root(root)
    dirty=_git_fingerprints(root,_dirty_paths(root)) if git else {}
    return dict(root=digest(str(root)),base_sha=_head(root) if git else None,
                dirty={k:digest(v) for k,v in dirty.items()})

def changes(directory,before):
    after=baseline(directory)
    paths={k for k in before["dirty"].keys()|after["dirty"].keys()
           if before["dirty"].get(k)!=after["dirty"].get(k)}
    if before["root"]!=after["root"]:
        paths.add("[repository binding changed]")
    elif before["base_sha"]!=after["base_sha"]:
        if before["base_sha"] and after["base_sha"]:
            output=_git(load_workspace_repo_root(directory),"diff","--name-only","--no-renames",
                        "-z",before["base_sha"],after["base_sha"],"--",required=True)
            paths.update(filter(None,output.split("\0")))
        paths.add("[HEAD changed]")
    return sorted(paths)

def _load_checkout(ws, cid):
    if not cid or ws is None:
        return None
    row=ws.store._conn.execute(
        "SELECT * FROM execution_checkouts WHERE id=? AND status!='discarded'",
        (cid,),
    ).fetchone()
    return ExecutionCheckout(**dict(row)) if row else None

def resolve_attempt_merge(ws, attempt):
    """Resolve the merged checkout & SHA for an attempt (either direct or via reconciled candidate B')."""
    cid=attempt.get("checkout_id")
    rec=_load_checkout(ws,cid)
    if rec is None:
        return None,None
    if rec.status=="merged" and rec.merged_sha:
        return rec,rec.merged_sha
    # Look for a reconciled candidate child whose parent_checkout_id == cid and status == 'merged'
    rows=ws.store._conn.execute(
        """SELECT * FROM execution_checkouts
           WHERE parent_checkout_id=? AND status='merged' AND merged_sha IS NOT NULL
           ORDER BY updated_at DESC LIMIT 1""",
        (cid,),
    ).fetchall()
    if rows:
        child=ExecutionCheckout(**dict(rows[0]))
        if child.status=="merged" and child.merged_sha:
            return child,child.merged_sha
    return rec,None

def integration_receipt(ws, attempt):
    """Keep the original runner version separate from the reviewed, merged commit."""
    rec, sha = resolve_attempt_merge(ws, attempt)
    if not rec or not sha:
        return {}
    receipt = dict(merged_sha=sha, merged_checkout_id=rec.id, target_branch=rec.target_branch)
    if rec.origin_sha:
        receipt["origin_sha"] = rec.origin_sha
    if rec.candidate_verified and rec.candidate_tested_sha == sha:
        receipt["candidate_tested_sha"] = sha
        receipt["candidate_test_summary"] = redact(rec.candidate_test_summary or "")
    return receipt


def _worktree_changed_files(checkout):
    path=Path(checkout.worktree_path)
    if not path.is_dir() or not _is_git_root(path):
        return [],None
    wt_head=_head(path)
    changed=set(_dirty_paths(path))
    if checkout.base_sha and wt_head and checkout.base_sha!=wt_head:
        out=_git(path,"diff","--name-only","--no-renames","-z",checkout.base_sha,wt_head,"--")
        if out:
            changed.update(filter(None,out.split("\0")))
    return sorted(changed),wt_head

def evidence(run,attempt,draft,directory,ws=None):
    art=run.artifacts
    code=run.cost.get("coding_summary") or {}
    files=set(art.get("changed_files",[]))|set(code.get("changed_files",[]))
    item_cfg=next((i for i in draft.get("items",[]) if i.get("item_key")==attempt.get("item_key")),{})
    is_write=item_cfg.get("permission_mode","read-only")!="read-only"
    is_worktree=item_cfg.get("execution_location","direct")=="worktree"
    launch_base=(attempt.get("inputs_snapshot") or {}).get("launch_baseline") or draft["authorization"]["baseline"]

    wt_head=None
    checkout=None
    if run.checkout_id and ws is not None:
        checkout=_load_checkout(ws,run.checkout_id)
        if checkout is not None:
            wt_files,wt_head=_worktree_changed_files(checkout)
            files.update(wt_files)

    if is_write:
        observed=[] if is_worktree else changes(directory,launch_base)
        unexpected=[]
        runner_changes=[]
    else:
        if is_worktree and checkout is not None:
            observed=[]
            unexpected=sorted(files)
            runner_changes=sorted(files)
        else:
            observed=changes(directory,launch_base)
            unexpected=sorted(files|set(observed))
            runner_changes=sorted(files)

    commands=[]
    for cmd in art.get("commands",[]) or code.get("commands",[]):
        if isinstance(cmd,dict) and isinstance(cmd.get("command"),str):
            commands.append(dict(command=redact(cmd["command"]),exit_code=cmd.get("exit_code")))
    if code.get("coding_agent"):
        commands.append(dict(command=code["coding_agent"],exit_code=code.get("exit_code")))
    omissions=list(art.get("omissions",[]))
    if code.get("diff_error"):
        omissions.append("runner diff unavailable")
    for trace in run.traces:
        if trace.get("omitted_ref_count"):
            omissions.append({"omitted_ref_count":trace["omitted_ref_count"]})
    tested_sha=wt_head or launch_base.get("base_sha") or draft["base_sha"]
    merged_rec,merged_sha=resolve_attempt_merge(ws,{**attempt,"checkout_id":run.checkout_id})
    return dict(summary=redact(run.final_answer or art.get("summary","")),
        coding_agent=code.get("coding_agent") or run.config.get("coding_agent"),
        model=code.get("resolved_model") or run.config.get("model"),
        reasoning_effort=code.get("reasoning_effort"),
        changed_file_stats=code.get("changed_file_stats", []),
        changed_files=sorted(files|set(observed)),unexpected_source_changes=unexpected,
        runner_changes=runner_changes,commands=commands,tested_sha=tested_sha,
        checkout_id=run.checkout_id,
        merged_checkout_id=merged_rec.id if merged_rec and merged_sha else None,
        merged_sha=merged_sha,
        target_branch=merged_rec.target_branch if merged_rec else (checkout.target_branch if checkout else None),
        origin_sha=merged_rec.origin_sha if merged_rec else None,
        version=tested_sha or f"canvas:{run.canvas_id}@{draft['frozen_rev']}",
        omissions=omissions,open_risks=art.get("open_risks",[]),
        evidence_refs=[{"run_id":run.id},*art.get("evidence_refs",[])],
        run_id=run.id,attempt_id=attempt["id"])

def inputs_snapshot(dependencies,ws=None):
    result={"upstream":[],"omitted":[]}
    for a in dependencies:
        assert a["status"]=="verified"
        packet={k:v for k,v in a["handoff"].items() if k!="runner_changes"}
        packet.update(integration_receipt(ws, a))
        if a.get("checkout_id"):
            packet["checkout_id"]=a["checkout_id"]
        def clean(value):
            if isinstance(value,str):
                return redact(value)
            if isinstance(value,list):
                return [clean(v) for v in value]
            if isinstance(value,dict):
                return {k:clean(v) for k,v in value.items()
                        if not re.search(r"(?i)token|password|api[_-]?key|secret",k)}
            return value
        packet=clean(packet)
        packet.update(item_key=a["item_key"],upstream_attempt_id=a["id"],verified_by=a["verified_by"])
        if len(json.dumps(packet))>8192:
            packet["summary"]=packet["summary"][:512]
            result["omitted"].append(dict(item_key=a["item_key"],reason="packet size limit"))
        if len(json.dumps([*result["upstream"],packet]))>32768:
            result["omitted"].append(dict(item_key=a["item_key"],reason="total size limit"))
        else:
            result["upstream"].append(packet)
    return result
