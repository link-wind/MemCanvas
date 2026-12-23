"""Workspace-scoped HTTP endpoints. The model call deliberately releases the switch lock."""
from typing import Literal

from fastapi import APIRouter, HTTPException, Query
from pydantic import ValidationError

from memcanvas_server.contracts import drafts
from memcanvas_server.contracts import tasks as task_models

from . import drafting as dr
from . import inbox, tasks
from .briefing import build_brief
from .cli_draft import generate_cli, planner_command
from .coordinator import blocked
from .follow_up import FollowUp, follow_up
from .handoff import integration_receipt, redact
from .relay import Relay, relay
from .reviews import register_reviews
from .tasks import conflict, task_for


def snapshot(state,tid):
    rev = state.hub.current_rev
    ws=state.workspace
    repo=ws.coordination
    with ws.store.transaction():
        task=task_for(state,tid)
        pid=task["active_plan_id"]
        items=repo.items(pid)
        attempts=repo.attempts(tid)
        # Show integration progress before verification, without mutating frozen evidence.
        for attempt in attempts:
            if not attempt.get("checkout_id"):
                continue
            receipt = integration_receipt(ws, attempt)
            if receipt:
                attempt["handoff"] = {**(attempt.get("handoff") or {}), **receipt}
            else:
                candidate = repo.one(
                    "SELECT id FROM execution_checkouts WHERE parent_checkout_id=? "
                    "AND status='ready' ORDER BY created_at DESC LIMIT 1", attempt["checkout_id"]
                )
                if candidate:
                    attempt["candidate_checkout_id"] = candidate["id"]
        latest={a["item_id"]:a for a in attempts}
        for i in items:
            a=latest[i["id"]]
            i.update(status=a["status"],attempt=a["attempt"],attempt_id=a["id"],
                     run_id=a["run_id"],session_id=a["session_id"])
        pending=[d for d in inbox.unified(ws,state.run_manager.inbox()) if d.get("task_id")==tid]
        draft=repo.draft(task)
        result = dict(task=task,drafts=repo.rows("SELECT * FROM task_drafts WHERE task_id=? "
            "ORDER BY revision",tid),draft=draft,plan_diff=tasks.plan_diff(repo,task,draft)
            if draft["status"]=="draft" else None,
            active_plan=repo.get("orchestration_plans",pid) if pid else None,items=items,
            follow_ups=repo.rows("SELECT * FROM coordination_events WHERE task_id=? "
                                 "AND message_type='follow_up' ORDER BY cursor",tid),
            attempts=attempts,active_runs=[a for a in attempts if a["run_status"]=="running"],
            blocking_reasons=blocked(repo,task,items,attempts,state=state) if pid else {},
            pending_decisions=repo.decisions(tid),inbox=pending,pending_decision_count=len(pending),
            worktree_refs=[a["checkout_id"] for a in attempts if a["checkout_id"]],
            event_watermark=repo.one("SELECT coalesce(max(cursor),0) AS n FROM coordination_events "
                                     "WHERE task_id=?",tid)["n"])
        brief = result["briefing"] = build_brief(result)
        if brief:
            brief["reviews"] = repo.rows(
                "SELECT * FROM coordination_events WHERE task_id=? "
                "AND message_type='coordinator.review' "
                "AND json_extract(payload_json,'$.version')=? ORDER BY cursor DESC",
                tid, brief["version"],
            )
        result["state_rev"] = rev
        return result

def _strip_json_fence(raw:str)->str:
    text=raw.strip()
    if text.startswith("```"):
        lines=text.splitlines()
        if len(lines)>=2 and lines[-1].strip()=="```":
            return "\n".join(lines[1:-1]).strip()
    return text

def router(state,coordinator,lock):
    api=APIRouter(prefix="/api")

    def notify(task, *, message_type: str | None = None):
        from .work_items import event_visibility

        payload = {"task_id": task["id"], "status": task["status"]}
        if message_type:
            payload["message_type"] = message_type
            payload["visibility"] = event_visibility(message_type)
        state.hub.publish_raw({
            "event_type":"task.updated",
            "canvas_id":task["canvas_id"],
            "payload":payload,
        })

    register_reviews(api, state, lock, snapshot, notify)

    @api.get("/projects/{project_id}/tasks", response_model=None,
             responses={200: {"model": list[drafts.CoordinationTaskRecord]}})
    async def project_tasks(project_id: str):
        return await listing(state.default_canvas(project_id))

    @api.post("/projects/{project_id}/tasks", response_model=None,
              responses={200: {"model": drafts.TaskDraftResponse}})
    async def create_project_task(project_id: str, req: dr.CreateTask):
        return await create(state.default_canvas(project_id), req)

    @api.post(
        "/canvases/{canvas_id}/tasks", response_model=None,
        responses={200: {"model": drafts.TaskDraftResponse}},
    )
    async def create(canvas_id:str,req:dr.CreateTask):
        async with lock:
            result=tasks.create(state,canvas_id,req)
            notify(result["task"])
            return result

    @api.get(
        "/tasks", response_model=None,
        responses={200: {"model": list[drafts.CoordinationTaskRecord]}},
    )
    async def listing(canvas_id:str|None=None):
        ws=state.workspace
        return [t for t in ws.coordination.rows("SELECT * FROM coordination_tasks "
                "WHERE (? IS NULL OR canvas_id=?) ORDER BY task_number",canvas_id,canvas_id)
                if ws.scope.has_role("human",t["canvas_id"],"read")]

    @api.post(
        "/tasks/{task_id}/drafts/preview-context", response_model=None,
        responses={200: {"model": drafts.TaskDraftContextPreview}},
    )
    async def preview(task_id:str,model:dr.Model):
        async with lock:
            return dr.preview(state,task_for(state,task_id),model)

    @api.post(
        "/tasks/{task_id}/drafts/generate", response_model=None,
        responses={200: {"model": drafts.TaskDraftResponse}},
    )
    async def generate(task_id:str,model:dr.Model):
        async with lock:
            ws=state.workspace
            task=task_for(state,task_id,True)
            tasks.editable(task)
            context=dr.preview(state,task,model)
            if model.context_digest!=context["context_digest"]:
                conflict("Preview changed")
            failure=None
            raw=""
            # Keep the previous editable items on planner failure, with confirmation blocked.
            edit=dr.EditDraft(expected_revision=task["active_draft_revision"])
            try:
                command = planner_command(state, context)
                concurrency = ws.coordination.draft(task)["max_concurrency"]
            except Exception:
                failure={"code":"agent_unavailable"}
        if not failure:
            try:
                raw = await generate_cli(command, context)
                result=dr.Proposal.model_validate_json(_strip_json_fence(raw))
                # A planner can propose dependencies, never switch tools or grant writes.
                for item in result.items:
                    item.executor = model.coding_agent
                    item.provider = ""
                    item.model = model.model
                    item.reasoning_effort = model.reasoning_effort
                    item.permission_mode = "read-only"
                    item.execution_location = "direct"
                    item.transport = dr.task_transport(item.executor)
                edit.items=result.items
                edit.title=result.title
                edit.max_concurrency=concurrency
            except (ValidationError,ValueError) as exc:
                failure={"code":"invalid_model_output","detail":redact(str(exc))[:1000]}
            except TimeoutError:
                failure={"code":"agent_timeout"}
            except Exception:
                failure={"code":"agent_unavailable"}
        async with lock:
            if ws is not state.workspace or dr.preview(state,task_for(state,task_id,True),model)[
                    "context_digest"]!=context["context_digest"]:
                conflict("Workspace or preview changed")
            result=tasks.edit(state,task_id,edit,scope=context["model_processing_scope"],
                              failure=failure,raw=raw)
            if result["errors"] and not failure:
                result["error"]={"code":"invalid_model_output","errors":result["errors"]}
            notify(result["task"])
            return result

    @api.post(
        "/tasks/{task_id}/drafts", response_model=None,
        responses={200: {"model": drafts.TaskDraftResponse}},
    )
    async def edit(task_id:str,req:dr.EditDraft):
        async with lock:
            result=tasks.edit(state,task_id,req)
            if req.action in ("cancel","reject"):
                coordinator.dispatch_task_plan(result["task"]["active_plan_id"])
            notify(result["task"])
            return result

    @api.post("/tasks/{task_id}/confirm")
    async def confirm(task_id:str,req:tasks.Confirmation):
        async with lock:
            pid=tasks.approve(state,task_id,req)
            if pid:
                coordinator.dispatch_task_plan(pid)
            notify(task_for(state,task_id))
            return tasks.confirmation(state.workspace.coordination,task_id,req.confirmation_key)

    @api.get("/tasks/{task_id}/confirmations/{confirmation_key}")
    async def confirmation(task_id:str,confirmation_key:str):
        async with lock:
            coordinator.refresh(task_id)
            return tasks.confirmation(state.workspace.coordination,task_id,confirmation_key)

    @api.get(
        "/tasks/{task_id}/snapshot", response_model=None,
        responses={200: {"model": task_models.TaskSnapshot}},
    )
    async def view(task_id:str):
        async with lock:
            coordinator.refresh(task_id)
            return snapshot(state,task_id)

    @api.get("/tasks/{task_id}/messages")
    async def messages(
        task_id: str, after: int = Query(0, ge=0, le=2**63-1), limit: int = Query(100, ge=1, le=500)
    ):
        task_for(state,task_id)
        events = state.workspace.coordination.rows(
             "SELECT * FROM coordination_events WHERE task_id=? "
             "AND cursor>? ORDER BY cursor LIMIT ?",task_id,after,limit+1)
        page=events[:limit]
        return dict(events=page,next_cursor=page[-1]["cursor"] if page else after,
                    has_more=len(events)>limit)

    @api.post(
        "/tasks/{task_id}/messages", response_model=None,
        responses={200: {"model": task_models.CoordinationEventRecord}},
    )
    async def send(task_id:str,req:inbox.Message):
        async with lock:
            coordinator.refresh(task_id)
            ev=inbox.post_message(state,task_id,req)
            notify(task_for(state,task_id), message_type=ev.get("message_type"))
            return ev

    @api.post(
        "/tasks/{task_id}/attempts/{attempt_id}/follow-up", response_model=None,
        responses={200: {"model": task_models.CoordinationEventRecord}},
    )
    async def worker_follow_up(task_id:str,attempt_id:str,req:FollowUp):
        async with lock:
            event=follow_up(state,task_id,attempt_id,req)
            notify(task_for(state,task_id))
            return event

    @api.post("/tasks/{task_id}/relay")
    async def relay_question(task_id:str,req:Relay):
        async with lock:
            coordinator.refresh(task_id)
            event=relay(state,task_id,req)
            notify(task_for(state,task_id), message_type=event.get("message_type"))
            return event

    @api.post("/tasks/{task_id}/decisions")
    async def decision(task_id:str,req:inbox.Decision):
        async with lock:
            coordinator.refresh(task_id)
            dec=inbox.create_decision(state,task_id,req)
            notify(task_for(state,task_id))
            return dec

    @api.post("/tasks/{task_id}/decisions/{decision_id}/resolve")
    async def resolve(task_id:str,decision_id:str,req:inbox.Resolution):
        async with lock:
            coordinator.refresh(task_id)
            result=inbox.resolve(state,task_id,decision_id,req)
            coordinator.dispatch_task_plan(task_for(state,task_id)["active_plan_id"])
            notify(task_for(state,task_id))
            return result

    @api.get("/tasks/{task_id}/{kind}")
    async def packet(task_id:str,kind:Literal["inputs","evidence"],attempt_id:str|None=None):
        async with lock:
            coordinator.refresh(task_id)
            rows=state.workspace.coordination.attempts(task_id)
            fields = ("inputs_snapshot", "handoff")
            if kind == "evidence":
                fields = fields[::-1]
            results=[{k:v for k,v in a.items() if k!=fields[1]} for a in rows
                     if not attempt_id or a["id"]==attempt_id]
            if attempt_id:
                if not results:
                    raise HTTPException(404,"Attempt unavailable")
                packet = {**results[0], **(results[0][fields[0]] or {})}
                if kind == "evidence":
                    packet.update(integration_receipt(state.workspace, packet))
                return packet
            return {"attempts":results}

    @api.post(
        "/tasks/{task_id}/items/{item_id}/{action}", response_model=None,
        responses={200: {"model": task_models.TaskSnapshot}},
    )
    async def item(task_id:str,item_id:str,action:Literal["verify","retry"],req:AttemptAction):
        async with lock:
            coordinator.item_action(task_id,item_id,action,req.expected_attempt,req.attempt_id)
            notify(task_for(state,task_id))
            return snapshot(state,task_id)

    @api.post(
        "/tasks/{task_id}/{action}", response_model=None,
        responses={200: {"model": task_models.TaskSnapshot}},
    )
    async def control(task_id:str,action:Literal["pause","resume","cancel"]):
        async with lock:
            coordinator.control(task_id,action)
            notify(task_for(state,task_id))
            return snapshot(state,task_id)
    return api

class AttemptAction(dr.Strict):
    expected_attempt:int
    attempt_id:str|None=None
