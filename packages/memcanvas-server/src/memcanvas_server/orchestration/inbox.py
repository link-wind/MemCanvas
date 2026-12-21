"""Persistent coordination with explicit recipients. Chat never applies control actions."""
from typing import Literal
from fastapi import HTTPException
from memcanvas.storage.coordination_repo import uid,now
from pydantic import Field
from .drafting import Strict
from .tasks import task_for,conflict,editable

class Message(Strict):
    message_type:Literal["progress","question","escalation","completion_report","heartbeat",
                         "directed_message","chat","interrupted","agent_qa","memory_context","follow_up"]
    sender_kind:Literal["user","human","attempt","executor","bot","coordinator"]="user"
    sender_id:str="human"
    recipient_kind:Literal["attempt","executor","bot","coordinator","user"]="bot"
    recipient_id:str|None=None
    plan_revision:int
    item_id:str|None=None
    attempt_id:str|None=None
    run_id:str|None=None
    event_id:str|None=Field(None,min_length=1,max_length=256)
    idempotency_key:str|None=Field(None,min_length=1,max_length=256)
    content:str=Field("",max_length=16000)
    payload:dict={}
    evidence_refs:list=[]

class Decision(Strict):
    item_id:str
    attempt_id:str
    run_id:str
    plan_revision:int
    kind:str="question"
    prompt:str=Field(min_length=1,max_length=8000)
    options:list=[]
    blocking_item_ids:list[str]=[]
    source_sender:str|None=None

class Resolution(Strict):
    expected_version:int
    attempt_id:str
    resolution:dict|str|bool
    resolved_by:str="human"
    action:Literal["resolve","reject"]="resolve"

def unified(ws,live):
    by_id={}
    for row in live:
        if row.get("kind") not in ("question","approval"):
            continue
        item=dict(row)
        kind=item["kind"]
        item["interaction_id"]=f"{item['run_id']}:{kind}:{item[kind+'_id']}"
        link=ws.coordination.one("""SELECT p.task_id,a.item_id,a.id AS attempt_id
            FROM plan_item_attempts a JOIN orchestration_plans p ON p.id=a.plan_id
            WHERE a.run_id=?""",item["run_id"])
        if link:
            item.update(link)
        by_id[item["interaction_id"]]=item
    for d in ws.coordination.decisions():
        # One live question and its persisted escalation share an interaction.
        # Preserve the native question id for older clients answering via /answer.
        key=d["interaction_id"]
        by_id[key]={**by_id.get(key,{}),**d,"decision_id":d["id"],
                    "decision_kind":d["kind"],"kind":"decision"}
    return [i for i in by_id.values() if ws.scope.has_role("human",i["canvas_id"],"read")]

def bound(repo,task,req):
    a=repo.get("plan_item_attempts",req.attempt_id)
    p=repo.get("orchestration_plans",a["plan_id"])
    if (p["task_id"]!=task["id"] or a["item_id"]!=req.item_id or
        p["draft_revision"]!=req.plan_revision or req.run_id and req.run_id!=a["run_id"]):
        conflict("Invalid attempt context")
    return a

def current(repo,task,a):
    return (not task["cancel_requested"] and
        any(i["id"]==a["item_id"] for i in repo.items(task["active_plan_id"])) and
        repo.latest(a["item_id"])["id"]==a["id"])

def post_message(state,tid,req):
    repo=state.workspace.coordination
    with repo.store.transaction():
        task=task_for(state,tid,True)
        a=bound(repo,task,req) if req.attempt_id else None
        if not a:
            plan=task["active_plan_id"]
            revision=repo.get("orchestration_plans",plan)["draft_revision"] if plan else task[
                "active_draft_revision"]
            if req.item_id or req.run_id or revision!=req.plan_revision:
                conflict("Invalid plan context")
        sender=req.sender_kind
        worker=sender in ("attempt","executor")
        human=sender in ("human","user")
        if worker:
            if not a or not a["run_id"] or req.sender_id not in (a["id"],a["run_id"]):
                conflict("Invalid execution sender")
        elif req.sender_id!=("human" if human else task["bot_id"]):
            conflict("Invalid sender")
        if req.message_type in ("completion_report","heartbeat","interrupted") and not worker:
            conflict("Execution sender required")
        recipient=req.recipient_id
        targeted=req.recipient_kind in ("attempt","executor")
        if targeted:
            if not a or not recipient:
                conflict("Explicit recipient required")
            target=repo.get("plan_item_attempts",recipient)
            target_plan=repo.get("orchestration_plans",target["plan_id"])
            if not worker and target["id"]!=a["id"] or target_plan["task_id"]!=task["id"]:
                conflict("Wrong target")
        else:
            expected="human" if req.recipient_kind=="user" else task["bot_id"]
            if recipient not in (None,expected):
                conflict("Unknown recipient")
            recipient=expected
        existing=repo.rows("""SELECT * FROM coordination_events WHERE event_id=? OR
                            (task_id=? AND idempotency_key=?)""",req.event_id,tid,req.idempotency_key)
        if existing:
            old=existing[0]
            if len(existing)>1 or old["task_id"]!=tid or old["recipient_id"]!=recipient or any(
                old[k]!=getattr(req,k) for k in ("sender_kind","sender_id","recipient_kind",
                "message_type","content","item_id","attempt_id","payload","plan_revision",
                "evidence_refs")):
                conflict("Message key reused")
            return old
        status="recorded"
        if worker and (not current(repo,task,a) or a["status"]!="running"):
            status="audit_only_stale_attempt"
        elif targeted:
            if not current(repo,task,target) or target["status"] not in ("running","awaiting_verification"):
                status="undeliverable_stale_attempt"
            elif target["status"]=="awaiting_verification":
                status="recorded_review_feedback"
            else:
                status="pending_no_midrun_input"
        return repo.event(task,req.message_type,a,event_id=req.event_id or uid("evt"),
            idempotency_key=req.idempotency_key,sender_kind=sender,sender_id=req.sender_id,
            recipient_kind=req.recipient_kind,recipient_id=recipient,delivery_status=status,
            content=req.content,payload=req.payload,evidence_refs=req.evidence_refs)

def create_decision(state,tid,req,*,relay_payload=None,interaction=None,event_key=None):
    repo=state.workspace.coordination
    with repo.store.transaction():
        task=task_for(state,tid,True)
        editable(task)
        a=bound(repo,task,req)
        if not current(repo,task,a) or a["status"] not in ("running","awaiting_verification"):
            conflict("Expired attempt")
        if req.source_sender not in (None,a["id"],task["bot_id"],a["run_id"]):
            conflict("Unknown sender")
        ids={i["id"] for i in repo.items(task["active_plan_id"])}
        if not set(req.blocking_item_ids)<=ids:
            conflict("Unknown blocked item")
        key=uid("decision")
        repo.insert("coordination_decisions",id=key,interaction_id=interaction or key,canvas_id=task["canvas_id"],
            task_id=tid,plan_id=a["plan_id"],version=1,status="pending",created_at=now(),
            updated_at=now(),**{**req.model_dump(),"source_sender":req.source_sender or a["id"],
                "blocking_item_ids":req.blocking_item_ids or [a["item_id"]]})
        event=repo.event(task,"escalation",a,idempotency_key=event_key,content=req.prompt,recipient_kind="user",recipient_id="human",
                   payload={**(relay_payload or {}),"interaction_id":interaction or key,"decision_id":key})
        if relay_payload is not None:
            return event
        return repo.get("coordination_decisions",key)

def record_resolution(repo,task,d,a,status,answer):
    repo.update("coordination_decisions",d["id"],status=status,version=d["version"]+1,
                resolution=answer,resolved_at=now(),resolved_by="human")
    repo.event(task,"decision_resolved",a,sender_kind="user",sender_id="human",
               payload={"interaction_id":d["interaction_id"],"status":status,"resolution":answer})


def resolve(state,tid,key,req):
    if req.resolved_by!="human":
        raise HTTPException(403,"Only the user can resolve a decision")
    repo=state.workspace.coordination
    with repo.store.transaction():
        task=task_for(state,tid,True)
        d=repo.get("coordination_decisions",key)
        if d["task_id"]!=tid:
            raise HTTPException(404,"Decision not found")
        a=repo.get("plan_item_attempts",d["attempt_id"])
        if (d["status"]!="pending" or req.expected_version!=d["version"]
            or req.attempt_id!=a["id"] or not current(repo,task,a)):
            conflict("Decision no longer pending",actual=d)
        answer=req.resolution if isinstance(req.resolution,dict) else {"answer":req.resolution}
        status="rejected" if req.action=="reject" else "resolved"
        record_resolution(repo,task,d,a,status,answer)
        prefix=f"{d['run_id']}:question:"
        if d["interaction_id"].startswith(prefix):
            qid=d["interaction_id"][len(prefix):]
            choice=answer.get("choice")
            text=answer.get("note") or answer.get("answer")
            if not choice and text is None and req.action!="reject":
                conflict("Missing answer")
            meta=next((item for item in state.run_manager.pending_questions(d["run_id"])
                       if item["question_id"]==qid),None)
            if not meta or len(meta["questions"])!=1:
                conflict("Live question expired")
            row={"question":meta["questions"][0]["question"],"selected":[str(choice)] if choice else [],
                 "other_text":str(text) if text is not None else ""}
            if not state.run_manager.resolve_question(d["run_id"],qid,answers=[row],
                                                       skipped=req.action=="reject"):
                conflict("Live question expired")
        return repo.get("coordination_decisions",key)
