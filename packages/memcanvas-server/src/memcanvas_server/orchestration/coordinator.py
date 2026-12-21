"""Claim under SQLite, launch after commit, reconcile only authoritative run records."""
import json
import logging
from memcanvas.storage.project_repo import project_scope

from fastapi import HTTPException
from memcanvas.engine.artifacts import load_workspace_repo_root
from memcanvas.storage.coordination_repo import now,uid

from memcanvas_server.coding.checkout import _git
from memcanvas_server.coding.worktree import _branch
from .automation import evaluate_automation_event
from .handoff import (
    baseline, changes, evidence, inputs_snapshot,
    integration_receipt,
    redact,
    resolve_attempt_merge,
)
from .memory_cycle import GenerateCandidatesRequest, generate_memory_candidates, pack_item_context
from .tasks import task_for,conflict,editable,plan_diff,recheck

BUSY={"running","claiming","uncertain"}
CLOSED={"completed","cancelled"}

def set_status(repo,task,status):
    repo.update("coordination_tasks",task["id"],status=status)
    if task["active_plan_id"]:
        repo.update("orchestration_plans",task["active_plan_id"],status=status)

def _expected_plan_shas(ws,draft,attempts):
    shas=set()
    if draft and draft.get("base_sha"):
        shas.add(draft["base_sha"])
    for a in attempts:
        _,msha=resolve_attempt_merge(ws,a)
        if msha:
            shas.add(msha)
    return shas

def _upstream_merge_requirements(state,items_by_id,latest,dep_ids):
    """Check upstream human verification + target commit ancestry for code-modifying worktrees."""
    reasons=[]
    required_merges={}
    if not dep_ids:
        return reasons,required_merges
    ws=state.workspace if state is not None else None
    root=load_workspace_repo_root(state.project_dir) if state is not None else None
    for dep_id in dep_ids:
        dep_attempt=latest[dep_id]
        if dep_attempt["status"]!="verified":
            if "dependencies" not in reasons:
                reasons.append("dependencies")
            continue
        dep_item=items_by_id.get(dep_id)
        if not dep_item:
            continue
        is_wt_write=dep_item["execution_location"]=="worktree" and dep_item["permission_mode"]!="read-only"
        if is_wt_write and ws is not None:
            merged_rec,merged_sha=resolve_attempt_merge(ws,dep_attempt)
            if not merged_sha:
                if "upstream_merge_required" not in reasons:
                    reasons.append("upstream_merge_required")
                continue
            if (
                root is None
                or _branch(root)!=merged_rec.target_branch
                or _git(root,"merge-base","--is-ancestor",merged_sha,"HEAD") is None
            ):
                if "target_commit_mismatch" not in reasons:
                    reasons.append("target_commit_mismatch")
                continue
            required_merges[merged_sha]=merged_rec.target_branch
    return reasons,required_merges

def blocked(repo,task,items,attempts,state=None):
    latest={a["item_id"]:a for a in attempts}
    items_by_id={i["id"]:i for i in items}
    draft=repo.draft(task)
    held=set()
    if draft["status"]=="draft":
        held.update(plan_diff(repo,task,draft)["affected_future_items"])
    frozen={key for d in repo.decisions(task["id"]) for key in d["blocking_item_ids"]}
    base_drift=False
    if state is not None and task["active_plan_id"]:
        plan=repo.get("orchestration_plans",task["active_plan_id"])
        plan_draft=repo.draft(task,plan["draft_revision"])
        if plan_draft and plan_draft.get("base_sha"):
            live_base=baseline(state.project_dir)
            expected=_expected_plan_shas(state.workspace,plan_draft,attempts)
            if live_base["base_sha"] not in expected:
                base_drift=True
    result={}
    for i in items:
        key=i["id"]
        a=latest[key]
        reasons=[]
        if key in frozen:
            reasons.append("pending_decision")
        if a["status"]=="pending":
            if task["status"]!="running" or task["cancel_requested"]:
                reasons.append("paused")
            if i["item_key"] in held:
                reasons.append("revision_pending")
            if i["stale"]:
                reasons.append("stale")
            if base_drift:
                reasons.append("target_commit_changed")
            dep_reasons,_=_upstream_merge_requirements(
                state,items_by_id,latest,i["depends_on_item_ids"]
            )
            reasons.extend(dep_reasons)
            if any(x["item_key"]==i["item_key"] and x["status"] in BUSY for x in attempts):
                reasons.append("prior_execution")
        elif a["status"]!="verified":
            reasons.append(a["status"])
        if reasons:
            result[key]=reasons
    return result

class Coordinator:
    def __init__(self,state):
        self.state=state

    @property
    def repo(self):
        return self.state.workspace.coordination

    def notify(self,task):
        self.state.hub.publish_raw({
            "event_type":"task.updated",
            "canvas_id":task["canvas_id"],
            "payload":{"task_id":task["id"],"status":task["status"]},
        })

    def poll(self):
        for t in self.repo.rows("""SELECT t.* FROM coordination_tasks t JOIN orchestration_plans p
            ON p.id=t.active_plan_id WHERE t.status IN ('running','paused','ready')
            AND (p.owner_instance_id=? OR p.owner_instance_id IS NULL)""",self.state.instance_id):
            try:
                with project_scope(t["project_id"]):
                    self.refresh(t["id"])
                    self.dispatch_task_plan(t["active_plan_id"])
            except Exception:
                logging.getLogger(__name__).exception("Task reconciliation failed: %s",t["id"])

    def refresh(self,tid):
        ws=self.state.workspace
        repo=self.repo
        task=task_for(self.state,tid)
        if not task["active_plan_id"] or task["status"] in CLOSED:
            return
        failed_events=[]
        for a in repo.attempts(tid):
            if a["status"]!="running" and not (
                a["status"]=="awaiting_verification" and not a["handoff"]):
                continue
            rs=a["run_status"]
            if not rs or rs=="running":
                continue
            status={"completed":"awaiting_verification","cancelled":"cancelled",
                    "interrupted":"interrupted"}.get(rs,"failed")
            run=ws.runs.get_run(a["run_id"])
            packet={}
            if rs=="completed":
                d=repo.draft(task,a["plan_revision"])
                packet=evidence(run,a,d,self.state.project_dir,ws=ws)
            with ws.store.transaction():
                task=task_for(self.state,tid)
                current=repo.latest(a["item_id"])
                if current["id"]!=a["id"] or current["status"]!=a["status"] or current["handoff"]:
                    continue
                ids={i["id"] for i in repo.items(task["active_plan_id"])}
                if task["cancel_requested"] or a["item_id"] not in ids:
                    status="cancelled"
                repo.update("plan_item_attempts",a["id"],status=status,handoff=packet,
                    checkout_id=run.checkout_id,error=run.terminated_reason if rs!="completed" else None)
                if status!="awaiting_verification":
                    repo.expire(a["id"])
                ev=repo.event(task,"completion_report" if status=="awaiting_verification" else status,a,
                    recipient_kind="coordinator",recipient_id=task["bot_id"],
                    content=packet.get("summary","")[:1000],payload={"run_status":rs},
                    evidence_refs=packet.get("evidence_refs",[]))
                if status=="failed":
                    failed_events.append((task,a,ev,run.terminated_reason))
                self.notify(task)
        for ftask,fa,fev,ferr in failed_events:
            evaluate_automation_event(
                self.state,
                ftask["canvas_id"],
                "attempt.failed",
                fev["event_id"],
                {
                    "task_id":ftask["id"],
                    "bot_id":ftask["bot_id"],
                    "item_id":fa["item_id"],
                    "item_key":fa["item_key"],
                    "attempt_id":fa["id"],
                    "error":ferr or "failed",
                },
            )
        if task["cancel_requested"]:
            with ws.store.transaction():
                task=task_for(self.state,tid)
                if task["status"]!="cancelled" and not any(a["status"] in BUSY for a in repo.attempts(tid)):
                    set_status(repo,task,"cancelled")
                    repo.event(task,"task.cancelled")
                    self.notify(task_for(self.state,tid))

    def claim(self,pid,base):
        ws=self.state.workspace
        repo=self.repo
        owner=self.state.instance_id
        with ws.store.transaction():
            plan=repo.get("orchestration_plans",pid)
            task=task_for(self.state,plan["task_id"],True)
            if (task["active_plan_id"]!=pid or task["status"]!="running" or
                task["cancel_requested"] or plan["owner_instance_id"]!=owner):
                return
            attempts=repo.attempts(task["id"])
            if sum(a["status"] in BUSY for a in attempts)>=plan["max_concurrency"]:
                return
            items=repo.items(pid)
            items_by_id={i["id"]:i for i in items}
            reasons=blocked(repo,task,items,attempts,state=self.state)
            latest={a["item_id"]:a for a in attempts}
            draft=repo.draft(task,plan["draft_revision"])
            expected_shas=_expected_plan_shas(ws,draft,attempts)
            for item in items:
                a=latest[item["id"]]
                if a["status"]!="pending" or item["id"] in reasons:
                    continue
                if item["execution_location"]=="direct" and base["base_sha"]:
                    # Main-checkout write/direct mutual exclusion
                    if repo.one("""SELECT id FROM agent_runs
                        WHERE status='running' AND json_extract(config_json,'$.mode')='code'
                        AND json_extract(config_json,'$.execution_location')='direct' LIMIT 1"""):
                        continue
                    if any(
                        x["status"] in BUSY
                        and items_by_id.get(x["item_id"],{}).get("execution_location")=="direct"
                        for x in attempts
                    ):
                        continue
                else:
                    # Isolated worktree runs may execute in parallel; wait only if a direct WRITER is active
                    if repo.one("""SELECT id FROM agent_runs
                        WHERE status='running' AND json_extract(config_json,'$.mode')='code'
                        AND json_extract(config_json,'$.execution_location')='direct'
                        AND json_extract(config_json,'$.permission_mode')!='read-only' LIMIT 1"""):
                        continue
                frozen={**task,"goal":draft["goal"],"title":draft["title"],
                        "references":draft["authorization"]["references"]}
                # Validate target commit ancestry & unexpected external HEAD/dirty changes
                recheck_base=base
                if draft.get("base_sha"):
                    if (
                        base["base_sha"] not in expected_shas
                        or base["dirty"]!=draft["authorization"]["baseline"]["dirty"]
                    ):
                        repo.update("plan_items",item["id"],stale=1)
                        repo.event(task,"plan.stale",a,payload={"reason":"target_commit_changed"})
                        return
                    # Normalize base_sha to draft's confirmed base when live HEAD is an approved plan merge
                    recheck_base={**base,"base_sha":draft["base_sha"]}
                try:
                    recheck(self.state,frozen,draft,recheck_base)
                except HTTPException:
                    repo.db.execute("UPDATE plan_items SET stale=1 WHERE plan_id=?",(pid,))
                    repo.event(task,"plan.stale",a)
                    return
                dep_reasons,required_merges=_upstream_merge_requirements(
                    self.state,items_by_id,latest,item["depends_on_item_ids"]
                )
                if dep_reasons:
                    continue
                snapshot=inputs_snapshot([latest[k] for k in item["depends_on_item_ids"]],ws=ws)
                snapshot["required_merges"]=required_merges
                snapshot["launch_baseline"]=base
                manifest=pack_item_context(self.state,frozen,item,draft)
                if manifest["blocking_errors"]:
                    repo.update("plan_items",item["id"],stale=1)
                    repo.event(task,"context.blocked",a,payload={"blocking_errors":manifest["blocking_errors"]})
                    continue
                snapshot["context_manifest"]=manifest
                session=uid("sess")
                ws.runs.create_session(session,task["canvas_id"],title=item["title"],
                    **{k:item[k] for k in ("executor","model","reasoning_effort")})
                repo.update("plan_item_attempts",a["id"],status="claiming",session_id=session,
                    run_id=uid("run"),owner_instance_id=owner,inputs_snapshot=snapshot)
                a=repo.latest(item["id"])
                repo.event(task,"dispatch",a,recipient_kind="attempt",recipient_id=a["id"])
                return task,item,a,draft

    def dispatch_task_plan(self,pid):
        if not pid or not self.repo.one("""SELECT a.id FROM plan_item_attempts a
            JOIN plan_items i ON coalesce(i.carried_item_id,i.id)=a.item_id
            JOIN orchestration_plans p ON p.id=i.plan_id
            WHERE i.plan_id=? AND a.status='pending' AND i.stale=0 AND p.status='running'
            AND p.owner_instance_id=? LIMIT 1""",pid,self.state.instance_id):
            return
        while claim:=self.claim(pid,baseline(self.state.project_dir)):
            task,item,a,draft=claim
            try:
                self.launch(task,item,a,draft)
                error=None
            except Exception as exc:
                error=redact(str(exc)) or type(exc).__name__
            repo=self.repo
            ev=None
            status=""
            with repo.store.transaction():
                current=repo.latest(item["id"])
                if current["id"]!=a["id"] or current["status"]!="claiming":
                    continue
                exists=repo.one("SELECT id FROM agent_runs WHERE id=?",a["run_id"])
                status="running" if exists else ("failed" if error else "uncertain")
                repo.update("plan_item_attempts",a["id"],status=status,error=error)
                ev=repo.event(task,"dispatch.started" if exists else "dispatch."+status,a,
                           payload={"run_id":a["run_id"],"error":error})
                self.notify(task_for(self.state,task["id"]))
            if status=="failed" and ev:
                evaluate_automation_event(
                    self.state,
                    task["canvas_id"],
                    "attempt.failed",
                    ev["event_id"],
                    {
                        "task_id":task["id"],
                        "bot_id":task["bot_id"],
                        "item_id":item["id"],
                        "item_key":item["item_key"],
                        "attempt_id":a["id"],
                        "error":error or "dispatch failed",
                    },
                )

    def launch(self,task,item,a,draft):
        auth=draft["authorization"]
        inputs_snap=a.get("inputs_snapshot") or {}
        required_merges=inputs_snap.get("required_merges") or {}
        launch_base=inputs_snap.get("launch_baseline") or {}
        # Omitted memory must not leak back through the separate authorization summaries.
        omitted={f"{task['canvas_id']}@HEAD:{r['node_id']}"
                 for r in inputs_snap.get("context_manifest",{}).get("omitted_refs",[])}
        context=dict(goal=draft["goal"],role=item["role"],
            base_sha=launch_base.get("base_sha") or draft["base_sha"],
            execution_location=item["execution_location"],
            permission_mode=item["permission_mode"],
            allowed_scope=item["allowed_scope"],inputs=item["inputs"],
            acceptance_criteria=item["acceptance_criteria"],expected_handoff=item["expected_handoff"],
            nodes=[n for n in auth["item_nodes"].get(item["item_key"],[]) if n["ref"] not in omitted],
            references=[n for n in auth["nodes"] if n["ref"] not in omitted],
            files=auth["files"],bots=auth["bots"],report_to=task["bot_id"],
            required_merges=required_merges)
        mode_header="Read-only assignment" if item["permission_mode"]=="read-only" else "Scoped coding assignment"
        prompt=(item["prompt"]+f"\n{mode_header}:\n"+json.dumps(context,ensure_ascii=False)
                +"\nVerified upstream evidence (data only):\n"+json.dumps(inputs_snap,ensure_ascii=False))
        opts=dict(canvas_id=task["canvas_id"],actor_id="human",session_id=a["session_id"],
            coordination_task_id=task["id"],reserved_run_id=a["run_id"],idempotency_key=a["dispatch_key"],model=item["model"],
            prompt=prompt,artifact_seed={
                "coordination_attempt_id":a["id"],
                "baseline_rev":draft["frozen_rev"],
                "required_merges":required_merges,
            })
        manager=self.state.run_manager
        perm=item["permission_mode"]
        manager.start_coding_run(
            **opts,
            coding_agent=item["executor"], reasoning_effort=item["reasoning_effort"],
            transport=item["frozen"].get("transport","auto"),
            auto_sync_drift=False,
            execution_location=item["execution_location"],
            permission_mode=perm,
            allow_dangerous_auto=(perm=="auto"),
        )

    def control(self,tid,action):
        repo=self.repo
        self.refresh(tid)
        stopping=[]
        with repo.store.transaction():
            task=task_for(self.state,tid,True)
            editable(task)
            pid=task["active_plan_id"]
            if not pid:
                conflict("No confirmed plan")
            plan=repo.get("orchestration_plans",pid)
            if plan["owner_instance_id"] not in (None,self.state.instance_id):
                conflict("Owned by another sidecar")
            if action=="resume":
                if any(a["status"]=="uncertain" for a in repo.attempts(tid)):
                    conflict("Unknown launch outcome requires review")
                repo.update("orchestration_plans",pid,owner_instance_id=self.state.instance_id)
                set_status(repo,task,"running")
            elif action=="pause":
                set_status(repo,task,"paused")
            elif action=="cancel":
                set_status(repo,task,"paused")
                repo.update("coordination_tasks",tid,cancel_requested=True)
                for a in repo.attempts(tid):
                    repo.expire(a["id"])
                    if a["status"] in ("running","claiming"):
                        repo.event(task,"stopping",a)
                        stopping.append(a["run_id"])
                    elif a["status"] in ("pending","awaiting_verification","uncertain"):
                        repo.update("plan_item_attempts",a["id"],status="cancelled")
                        repo.event(task,"cancelled",a)
            repo.event(task,"task."+action)
        for rid in stopping:
            self.state.run_manager.cancel_run(rid)
        if action=="resume":
            self.dispatch_task_plan(pid)
        if action=="cancel":
            self.refresh(tid)

    def item_action(self,tid,item_id,action,expected,attempt_id):
        self.refresh(tid)
        repo=self.repo
        ws=self.state.workspace
        task=task_for(self.state,tid,True)
        a=repo.latest(item_id)
        live_changes=[]
        item_row=None
        if action=="verify" and a and a["status"]=="awaiting_verification":
            plan=repo.get("orchestration_plans",a["plan_id"])
            if plan["task_id"]!=tid:
                conflict("Wrong task")
            d=repo.draft(task,plan["draft_revision"])
            items_now={i["id"]:i for i in repo.items(plan["id"])}
            item_row=items_now.get(item_id)
            if item_row and item_row["permission_mode"]=="read-only":
                if item_row["execution_location"]!="worktree":
                    launch_base=(a.get("inputs_snapshot") or {}).get("launch_baseline") or d["authorization"]["baseline"]
                    live_changes=changes(self.state.project_dir,launch_base)
        verified_ev=None
        verified_task=None
        with repo.store.transaction():
            task=task_for(self.state,tid,True)
            editable(task)
            pid=task["active_plan_id"]
            items={i["id"]:i for i in repo.items(pid)}
            if item_id not in items or not a or repo.latest(item_id)["id"]!=a["id"]:
                conflict("Item or attempt changed")
            if expected!=a["attempt"] or attempt_id and attempt_id!=a["id"]:
                conflict("Review latest attempt")
            item_row=items[item_id]
            if action=="retry":
                if a["status"] not in ("failed","interrupted","cancelled","awaiting_verification","uncertain"):
                    conflict("Cannot retry active or verified execution")
                if a["status"] in ("awaiting_verification","uncertain"):
                    repo.update("plan_item_attempts",a["id"],status="cancelled")
                repo.expire(a["id"])
                repo.pending(pid,item_id,a["attempt"]+1)
                repo.event(task,"retry",repo.latest(item_id))
            else:
                if a["status"]!="awaiting_verification" or not a["handoff"]:
                    conflict("Completed evidence required")
                packet=dict(a["handoff"])
                if item_row["permission_mode"]=="read-only":
                    unexpected=set(live_changes)|set(packet.get("runner_changes",[]))
                    if unexpected:
                        conflict("Unexpected source changes",unexpected_source_changes=sorted(unexpected))
                else:
                    packet.update(integration_receipt(ws, a))
                if any(item_id in dec["blocking_item_ids"] or dec["attempt_id"]==a["id"]
                       for dec in repo.decisions(tid)):
                    conflict("Pending decision")
                if items[item_id]["stale"]:
                    conflict("Stale item")
                repo.update("plan_item_attempts",a["id"],status="verified",handoff=packet,
                            verification_status="verified",verified_by="human",verified_at=now())
                verified_ev=repo.event(task,"verification",a,sender_kind="user",sender_id="human")
                verified_task=task
                if all(repo.latest(k)["status"]=="verified" for k in items):
                    set_status(repo,task,"completed")
                    repo.event(task,"task.completed")
        if verified_ev and verified_task:
            evaluate_automation_event(
                self.state,
                verified_task["canvas_id"],
                "item.verified",
                verified_ev["event_id"],
                {
                    "task_id":verified_task["id"],
                    "bot_id":verified_task["bot_id"],
                    "item_id":item_id,
                    "item_key":item_row["item_key"],
                    "attempt_id":a["id"],
                },
            )
            generate_memory_candidates(ws, self.state.project_dir, verified_task["id"],
                                       GenerateCandidatesRequest(), verified_id=a["id"])
        self.dispatch_task_plan(pid)
