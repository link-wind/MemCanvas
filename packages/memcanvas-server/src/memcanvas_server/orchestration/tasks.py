"""Goal, immutable draft revisions and atomic approval. No launches from a transaction."""
from fastapi import HTTPException
from memcanvas.domain.errors import MemCanvasError
from memcanvas.storage.coordination_repo import now, uid
from pydantic import Field

from memcanvas_server.bot_home import HomeRequest, bot_home

from .ambient import project_memory
from .cli_draft import planner_scope
from .drafting import Strict, validate_draft
from .handoff import baseline, digest
from .memory_cycle import _local_node_id


class Confirmation(Strict):
    confirmation_key:str=Field(min_length=1,max_length=256)
    draft_revision:int=Field(ge=1)
    plan_digest:str
    expected_base_sha:str|None=None
    expected_working_rev:int|None=None

def conflict(reason,**details):
    raise HTTPException(409,dict(reason=reason,**details))

def task_for(state,tid,write=False):
    ws=state.workspace
    task=ws.coordination.get("coordination_tasks",tid)
    ws.scope.require("human",task["canvas_id"],"write" if write else "read")
    return task

def editable(task):
    if task["cancel_requested"] or task["status"] in ("completed","cancelled"):
        conflict("Task closed")

def plan_diff(repo,task,draft):
    pid=task["active_plan_id"]
    if not pid:
        return None
    old={i["item_key"]:i for i in repo.items(pid)}
    new={i["item_key"]:i for i in draft["items"]}
    plan=repo.get("orchestration_plans",pid)
    source=repo.draft(task,plan["draft_revision"])
    def fingerprint(d,k):
        auth=d["authorization"]
        return (d["goal"],auth["baseline"],auth["references"],auth["files"],auth["nodes"],
                auth["item_nodes"].get(k),auth["models"].get(k))
    modified={k for k in old.keys()&new.keys() if old[k]["frozen"]!=new[k]
              or fingerprint(source,k)!=fingerprint(draft,k)}
    affected=modified|old.keys()^new.keys()
    while True:
        more={k for k,i in new.items() if affected.intersection(i["depends_on"])}
        if more<=affected:
            break
        affected.update(more)
    running={k for k,i in old.items() if repo.latest(i["id"])["status"] in ("running","claiming")}
    return dict(added_items=sorted(new.keys()-old.keys()),
        removed_items=sorted(old.keys()-new.keys()),
        modified_items=sorted(modified),affected_future_items=sorted(affected),
        unaffected_running_items=sorted(running-affected))

def save(state,task,items,limit,base,scope,raw=None,failure=None):
    repo=state.workspace.coordination
    tid=task["id"]
    prev=repo.draft(task)
    rev=task["active_draft_revision"]+1
    data=validate_draft(state,task,items,limit,base,scope)
    if failure:
        data["errors"].insert(0,failure)
    diff=plan_diff(repo,task,data)
    if prev and prev["status"]=="draft":
        repo.update("task_drafts",prev["id"],status="superseded")
    stored={k:v for k,v in data.items() if k not in ("ready_batch_item_keys","queued_item_keys")}
    repo.insert("task_drafts",id=uid("draft"),task_id=tid,revision=rev,status="draft",
        raw_model_output=raw,created_at=now(),updated_at=now(),**stored)
    status=task["status"] if task["active_plan_id"] else (
        "needs_revision" if failure or items and data["errors"] else "draft")
    repo.update("coordination_tasks",tid,active_draft_revision=rev,title=task["title"],
        goal=task["goal"],references=task["references"],status=status)
    task=repo.get("coordination_tasks",tid)
    repo.event(task,"plan_revised" if diff else "draft.saved",plan_revision=rev,
               content=task["goal"],payload={"diff":diff})
    cid = task["canvas_id"]
    refs = [*task["references"], *(ref for item in items for ref in item.get("node_refs", []))]
    hits, _ = project_memory(state.workspace, state.project_dir, cid, task["goal"],
                             [_local_node_id(cid, ref) for ref in refs])
    if hits or (prev and repo.one(
        "SELECT 1 FROM coordination_events WHERE task_id=? "
        "AND message_type='memory_context' LIMIT 1",
        tid,
    )):
        repo.event(task, "memory_context", plan_revision=rev, payload={"memory_hits": hits})
    draft={**repo.draft(task),**data}
    return dict(**draft,task=task,draft=draft,plan_diff=diff,error=failure)

def create(state,cid,req):
    ws=state.workspace
    ws.store.get_canvas(cid)
    ws.scope.require("human",cid,"write")
    repo=ws.coordination
    base=baseline(state.project_dir)
    prefs = state.coding_preferences()
    with ws.store.transaction():
        view=bot_home(ws,cid,HomeRequest(workspace_dir=str(state.project_dir),bot_id=req.bot_id),
                      prefs=prefs)
        bot=repo.get("workbench_bots",view["bot_id"])
        sid=req.source_session_id or bot["home_session_id"]
        session=ws.runs.get_session(sid)
        if session.canvas_id!=cid or session.archived or bot["archived"]:
            conflict("Unavailable source session or bot")
        tid=uid("task")
        number=repo.insert("workbench_tasks",bot_id=bot["id"],kind="task",source_id=tid)
        repo.insert("coordination_tasks",id=tid,task_number=number,canvas_id=cid,
            source_session_id=sid,bot_id=bot["id"],title=req.title or req.goal[:100],
            goal=req.goal,status="draft",active_draft_revision=0,
            references=[r.model_dump(exclude_none=True) for r in req.references],
            created_at=now(),updated_at=now())
        return save(state,repo.get("coordination_tasks",tid),[i.model_dump() for i in req.items],
                    req.max_concurrency,base,{})

def edit(state,tid,req,*,scope=None,raw=None,failure=None):
    ws=state.workspace
    repo=ws.coordination
    base=baseline(state.project_dir)
    with ws.store.transaction():
        task=task_for(state,tid,True)
        editable(task)
        prev=repo.draft(task)
        if req.expected_revision is not None and req.expected_revision!=prev["revision"]:
            conflict("Draft changed",diff={"revision":prev["revision"]})
        if req.action in ("reject","cancel"):
            if prev["status"]!="draft":
                conflict("No editable draft")
            status="rejected" if req.action=="reject" else "cancelled"
            repo.update("task_drafts",prev["id"],status=status)
            if task["active_plan_id"]:
                plan=repo.get("orchestration_plans",task["active_plan_id"])
                old=repo.draft(task,plan["draft_revision"])
                repo.update("coordination_tasks",tid,title=old["title"],goal=old["goal"],
                            references=old["authorization"]["references"])
            else:
                repo.update("coordination_tasks",tid,status="needs_revision")
            repo.event(task,"draft."+status,plan_revision=prev["revision"])
            return dict(task=task_for(state,tid),draft=repo.draft(task),status=status)
        for key in ("goal","title"):
            if getattr(req,key):
                task[key]=getattr(req,key)
        if req.references is not None:
            task["references"]=[r.model_dump(exclude_none=True) for r in req.references]
        items=prev["items"] if req.items is None else [i.model_dump() for i in req.items]
        return save(state,task,items,req.max_concurrency or prev["max_concurrency"],base,
                    scope or {},raw,failure)

def recheck(state,task,d,base):
    scope=d["model_scope"]
    if scope:
        if scope.get("classification") != "cli":
            conflict("Select a local agent and review the draft again")
        scope = planner_scope(state, scope["provider"], scope["model"])
    try:
        live=validate_draft(state,task,d["items"],d["max_concurrency"],base,scope)
    except MemCanvasError as exc:
        conflict("Authorization changed",errors=[exc.to_dict()])
    if live["errors"] or live["plan_digest"]!=d["plan_digest"]:
        conflict("Review changes before confirmation",errors=live["errors"],
            diff={k:live[k] for k in ("base_sha","frozen_rev","dirty_repo","plan_digest")
                  if live[k]!=d[k]})

def confirmation(repo,tid,key):
    record=repo.one("SELECT * FROM task_confirmations WHERE confirmation_key=?",key)
    if not record or record["task_id"]!=tid:
        raise HTTPException(404,"Unknown confirmation")
    plan=repo.get("orchestration_plans",record["plan_id"])
    items=repo.items(plan["id"])
    ids={i["id"] for i in items}
    attempts=[a for a in repo.attempts(tid) if a["item_id"] in ids]
    return {**record,"plan":plan,"plan_status":plan["status"],"items":items,"attempts":attempts}

def approve(state,tid,req):
    ws=state.workspace
    repo=ws.coordination
    base=baseline(state.project_dir)
    with ws.store.transaction():
        task=task_for(state,tid,True)
        prior=repo.one("SELECT * FROM task_confirmations WHERE confirmation_key=?",
                       req.confirmation_key)
        request_hash=digest(req.model_dump())
        if prior:
            if prior["task_id"]!=tid or prior["request_hash"]!=request_hash:
                conflict("Confirmation key reused with different payload")
            return None
        editable(task)
        d=repo.draft(task)
        if (d["status"]!="draft" or d["revision"]!=req.draft_revision
            or req.plan_digest!=d["plan_digest"] or d["errors"]
            or req.expected_base_sha is not None and req.expected_base_sha!=base["base_sha"]
            or req.expected_working_rev is not None and req.expected_working_rev!=d["frozen_rev"]):
            conflict("Invalid or stale draft",errors=d["errors"],
                     diff=dict(revision=d["revision"],plan_digest=d["plan_digest"],
                               base_sha=base["base_sha"],working_rev=d["frozen_rev"]))
        recheck(state,task,d,base)
        diff=plan_diff(repo,task,d)
        pid=uid("plan")
        carried={}
        if diff:
            old=repo.get("orchestration_plans",task["active_plan_id"])
            if old["owner_instance_id"] not in (None,state.instance_id):
                conflict("Plan owned by another sidecar")
            repo.update("orchestration_plans",old["id"],status="cancelled")
            for i in repo.items(old["id"]):
                a=repo.latest(i["id"])
                if i["item_key"] not in diff["affected_future_items"] and a["status"]!="pending":
                    carried[i["item_key"]]=i["id"]
                else:
                    repo.expire(a["id"])
                    if a["status"] in ("pending","awaiting_verification"):
                        repo.update("plan_item_attempts",a["id"],status="cancelled",error="revised")
        status="paused" if task["status"]=="paused" else "running"
        common=dict(task_id=tid,draft_revision=d["revision"],plan_digest=d["plan_digest"],
            confirmation_key=req.confirmation_key,created_at=now())
        repo.insert("orchestration_plans",id=pid,canvas_id=task["canvas_id"],plan_kind="coordination",
            status=status,owner_instance_id=state.instance_id,title=d["title"],confirmed_by="human",
            confirmed_at=now(),base_sha=d["base_sha"],max_concurrency=d["max_concurrency"],
            frozen_rev=d["frozen_rev"],checked_rev=d["frozen_rev"],updated_at=now(),**common)
        repo.insert("task_confirmations",plan_id=pid,status="confirmed",request_hash=request_hash,
                    **common)
        ids={i["item_key"]:uid("item") for i in d["items"]}|carried
        for pos,i in enumerate(d["items"]):
            k=i["item_key"]
            excluded = ("depends_on", "hard_path_isolation", "transport")
            fields = {key: v for key, v in i.items() if key not in excluded}
            fields["title"]=i["title"] or k
            repo.insert("plan_items",id=uid("item") if k in carried else ids[k],
                carried_item_id=carried.get(k),plan_id=pid,position=pos,base_sha=d["base_sha"],
                depends_on_item_ids=[ids[x] for x in i["depends_on"]],frozen=i,**fields)
            if k not in carried:
                repo.pending(pid,ids[k])
        repo.update("task_drafts",d["id"],status="confirmed")
        repo.update("coordination_tasks",tid,status=status,active_plan_id=pid)
        repo.event(task_for(state,tid),"plan.confirmed",payload={"diff":diff})
        return pid
