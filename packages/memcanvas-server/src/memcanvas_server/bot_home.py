"""Project-local, canvas-authorized views over existing plans and sessions."""

import json
from typing import Any, Literal
from uuid import uuid4

from fastapi import HTTPException
from memcanvas.workspace import MemCanvasWorkspace
from pydantic import Field

from .coding.adapters import CodingAgentId
from .coding.bot_templates import BotPersona, SafeText, project_bot, save_persona
from .schemas import CodingPreferences


class HomeRequest(BotPersona):
    workspace_dir: str
    workspace_id: str | None = None
    action: Literal["open", "create", "edit", "archive", "link"] = "open"
    bot_id: str | None = None
    session_id: str | None = None
    name: SafeText = Field("", max_length=64)
    look_around_focus: SafeText = Field("", max_length=600)
    look_around_enabled: bool = False
    default_agent: CodingAgentId | None = None
    default_model: str | None = None
    default_effort: str | None = None
    before: int | None = Field(None, ge=1, le=2**63 - 1)
    limit: int = Field(40, ge=1, le=100)


def _defaults(prefs: CodingPreferences, bot=None, executor=None):
    bot = bot or {}
    agent = bot.get("default_agent") or prefs.last_used_agent or prefs.preferred_coding_agent
    if executor and executor != agent:
        agent, bot = executor, {}
    return {
        "executor": agent,
        "model": bot.get("default_model") or prefs.last_used_models.get(agent, ""),
        "reasoning_effort": bot.get("default_effort") or prefs.last_used_efforts.get(agent),
    }


def _create(ws, conn, cid, name, role, prefs, coordinator=False):
    sid = f"sess_{uuid4().hex}"
    bot = f"bot_{uuid4().hex}"
    ws.runs.create_session(sid, cid, title=name, **_defaults(prefs))
    conn.execute(
        """INSERT INTO workbench_bots(id,canvas_id,home_session_id,name,role,coordinator)
           VALUES (?,?,?,?,?,?)""",
        (bot, cid, sid, name, role, coordinator),
    )
    return bot


def create_bot_session(ws, cid, req, prefs):
    """Link a new conversation atomically, without changing an existing linked chat."""
    values = req.model_dump(exclude={"bot_id", "executor"}, exclude_unset=True)
    bot = None
    if req.bot_id is not None:
        ws.scope.require("human", cid, "write")
        bot = ws.coordination.one(
            "SELECT * FROM workbench_bots WHERE id=? AND canvas_id=? AND archived=0",
            req.bot_id, cid,
        )
        if not bot:
            raise HTTPException(404, "Bot unavailable")
    values = {**_defaults(prefs, bot, req.executor), **values}
    session = ws.runs.create_session(f"sess_{uuid4().hex}", cid, **values)
    if req.bot_id:
        ws.coordination.insert(
            "workbench_tasks", bot_id=req.bot_id, kind="session", source_id=session.id
        )
    return session.model_dump()


def patch_session_options(state, sid, req):
    ws = state.workspace
    values = req.model_dump(exclude_none=True)
    if req.executor and req.executor != ws.runs.get_session(sid).executor:
        prefs = state.coding_preferences()
        values.setdefault("model", prefs.last_used_models.get(req.executor, ""))
        values.setdefault("reasoning_effort", prefs.last_used_efforts.get(req.executor, ""))
    if "reasoning_effort" in req.model_fields_set:
        values["reasoning_effort"] = req.reasoning_effort or ""
    session = ws.runs.update_session(sid, **values)
    if req.executor or (req.model or "").strip() or (req.reasoning_effort or "").strip():
        agent = req.executor or session.executor
        if agent == "builtin":
            prefs = state.coding_preferences()
            agent = prefs.last_used_agent or prefs.preferred_coding_agent
        state.record_last_used_model(agent, model=req.model, effort=req.reasoning_effort)
    return session.model_dump()


def _tasks(conn, cid):
    # Include every attempt, even if the old plan detail only shows the latest.
    rows = conn.execute(
        """SELECT t.*,p.title,p.status,p.frozen_rev,p.created_at,p.updated_at,
                  n.node_id,n.attempt,n.session_id,n.run_id,n.checkout_id,n.id AS attempt_id
           FROM workbench_tasks t JOIN orchestration_plans p ON p.id=t.source_id
           LEFT JOIN plan_node_runs n ON n.plan_id=p.id
           WHERE t.kind='plan' AND p.canvas_id=? ORDER BY t.number,n.position,n.attempt""",
        (cid,),
    )
    tasks = {}
    for record in rows.fetchall():
        row = dict(record)
        attempt = {
            k: row.pop(k)
            for k in ("node_id", "attempt", "session_id", "run_id", "checkout_id", "attempt_id")
        }
        task = tasks.setdefault(row["number"], {**row, "session_ids": [], "attempts": []})
        if attempt["node_id"]:
            task["attempts"].append(attempt)
        sid = attempt["session_id"]
        if sid and sid not in task["session_ids"]:
            task["session_ids"].append(sid)
    rows = conn.execute(
        """SELECT t.*,s.title,s.created_at,s.updated_at,
                  COALESCE((SELECT status FROM agent_runs r WHERE r.session_id=s.id
                            AND r.status!='rewound'
                            AND r.canvas_id=s.canvas_id
                            ORDER BY r.rowid DESC LIMIT 1),'ready') status
           FROM workbench_tasks t JOIN agent_sessions s ON s.id=t.source_id
           WHERE t.kind='session' AND s.canvas_id=?""",
        (cid,),
    )
    return [
        *tasks.values(),
        *(
            {**dict(row), "session_ids": [row["source_id"]], "attempts": []}
            for row in rows.fetchall()
        ),
    ]


def _coordination(ws, cid, pending):
    repo = ws.coordination
    from .orchestration.memory_cycle import _files

    candidates = {}
    for row in repo.rows("""
        SELECT c.id,c.canvas_id,c.attempt_id,c.kind,c.title,c.content,c.status,c.target_hash,
               c.snapshot_version,c.accepted_node_id,c.test_summary,c.source_commit_sha,
               json_extract(a.handoff_json,'$.changed_files') AS source_refs_json,
               v.working_rev AS current_working_rev
        FROM memory_candidates c JOIN plan_item_attempts a ON a.id=c.attempt_id
          AND a.run_id=c.run_id
        JOIN canvases v ON v.id=c.canvas_id
        WHERE c.canvas_id=? AND c.status IN ('accepted','pending') AND a.status='verified'
          AND c.kind!='evidence' AND length(c.content)<=240 ORDER BY c.created_at""", cid):
        row["source_refs"] = _files({"changed_files": row["source_refs"] or []})
        candidates.setdefault(row["attempt_id"], []).append(row)
    # Revised plans can carry an earlier execution. Keep it current while
    # excluding superseded rows and previous retries from task attention.
    active_items = {row["item_id"]: row for row in repo.rows("""
        SELECT coalesce(i.carried_item_id, i.id) AS item_id, i.position, i.title,
               i.depends_on_item_ids_json
        FROM coordination_tasks t JOIN plan_items i ON i.plan_id=t.active_plan_id
        WHERE t.canvas_id=?""", cid)}
    for task in repo.rows("""SELECT t.*, d.status AS draft_status FROM coordination_tasks t
        JOIN task_drafts d ON d.task_id=t.id AND d.revision=t.active_draft_revision
        WHERE t.canvas_id=? ORDER BY t.task_number""",cid):
        tid=task["id"]
        attempts=[{**{k:a[k] for k in ("item_id","item_key","attempt","session_id","run_id",
                         "checkout_id","status","plan_revision")},"attempt_id":a["id"]}
                  for a in repo.attempts(tid)]
        latest = {a["item_id"]: a for a in attempts if a["item_id"] in active_items}
        for attempt in attempts:
            attempt["current"] = latest.get(attempt["item_id"]) is attempt
            if attempt["current"]:
                attempt["memory_candidates"] = candidates.get(attempt["attempt_id"], [])
                item = active_items[attempt["item_id"]]
                attempt.update(position=item["position"], title=item["title"])
                if attempt["status"] == "pending":
                    attempt["waiting_for"] = [
                        latest[dep]["attempt_id"] for dep in item["depends_on_item_ids"]
                        if dep in latest and latest[dep]["status"] != "verified"
                    ]
        yield dict(**task,kind="task",number=task["task_number"],source_id=tid,task_id=tid,
                   attempts=attempts,
                   session_ids=[a["session_id"] for a in attempts if a["session_id"]],
                   pending_decision_count=sum(d.get("task_id")==tid for d in pending))


def bot_home(
    ws: MemCanvasWorkspace, cid: str, req: HomeRequest, live=(), *, prefs: CodingPreferences
) -> dict[str, Any]:
    from memcanvas_server.orchestration.inbox import unified
    from memcanvas_server.orchestration.work_items import annotate_tasks, annotate_timeline

    with ws.store.transaction() as conn:
        writable = ws.scope.has_role("human", cid, "write")
        identity = conn.execute("SELECT workspace_id FROM workbench_identity").fetchone()
        if not identity:
            ws.scope.require("human", cid, "write")
            conn.execute("INSERT INTO workbench_identity VALUES (1,?)", (uuid4().hex,))
            identity = conn.execute("SELECT workspace_id FROM workbench_identity").fetchone()
        workspace_id = identity[0]
        if req.workspace_id != workspace_id and (req.workspace_id or req.action != "open"):
            raise HTTPException(409, "Workspace changed")

        def bots():
            rows = conn.execute(
                "SELECT * FROM workbench_bots WHERE canvas_id=? ORDER BY coordinator DESC,rowid",
                (cid,),
            )
            return {r["id"]: project_bot(r) for r in rows.fetchall()}

        catalog = bots()
        default = next((b["id"] for b in catalog.values() if b["coordinator"]), None)
        if not default:
            ws.scope.require("human", cid, "write")
            default = _create(ws, conn, cid, "Scout", "", prefs, True)
            catalog = bots()
        if writable:
            conn.execute(
                """INSERT INTO workbench_tasks(bot_id,kind,source_id)
                   SELECT ?, 'plan', p.id FROM orchestration_plans p WHERE p.canvas_id=?
                   AND p.plan_kind='legacy'
                   AND NOT EXISTS (SELECT 1 FROM workbench_tasks t
                                   WHERE t.kind='plan' AND t.source_id=p.id)
                   ORDER BY p.created_at,p.id""",
                (default, cid),
            )
        selected = req.bot_id or default
        if selected not in catalog:
            raise HTTPException(404, "Bot unavailable")
        bot = catalog[selected]
        if req.action != "open":
            ws.scope.require("human", cid, "write")
            if req.action != "create" and (not req.bot_id or bot["archived"]):
                raise HTTPException(409, "Choose an active bot")
        name = req.name.strip()
        if req.action == "edit" and "name" not in req.model_fields_set:
            name = bot["name"]
        defaults = req.model_dump(
            include={"default_agent", "default_model", "default_effort"}, exclude_unset=True
        )
        if req.action in ("create", "edit") and not name:
            raise HTTPException(422, "A bot name is required")
        if req.action == "create":
            selected = _create(ws, conn, cid, name, req.role.strip(), prefs)
        elif req.action == "edit":
            conn.execute("UPDATE workbench_bots SET name=? WHERE id=?", (name, selected))
            ws.runs.update_session(bot["home_session_id"], title=name)
        elif req.action == "link":
            sid = req.session_id
            if not conn.execute(
                """SELECT 1 FROM agent_sessions s WHERE s.id=? AND s.canvas_id=? AND NOT s.archived
                   AND NOT EXISTS (SELECT 1 FROM workbench_bots WHERE home_session_id=s.id)
                   AND NOT EXISTS (SELECT 1 FROM plan_node_runs WHERE session_id=s.id)
                   AND NOT EXISTS (SELECT 1 FROM plan_item_attempts WHERE session_id=s.id)
                   AND NOT EXISTS (SELECT 1 FROM workbench_tasks
                                   WHERE kind='session' AND source_id=s.id)""",
                (sid, cid),
            ).fetchone():
                raise HTTPException(409, "Choose an independent session on this canvas")
            conn.execute(
                "INSERT INTO workbench_tasks(bot_id,kind,source_id) VALUES (?,'session',?)",
                (selected, sid),
            )
        if req.action in ("create", "edit"):
            save_persona(conn, selected, req)
        if defaults and req.action in ("create", "edit"):
            current = bots()[selected]
            if defaults.get("default_agent", current["default_agent"]) != current["default_agent"]:
                defaults.setdefault("default_model", None)
                defaults.setdefault("default_effort", None)
            route = {**current, **defaults}
            conn.execute(
                "UPDATE workbench_bots SET default_agent=?,default_model=?,default_effort=? "
                "WHERE id=?",
                (route["default_agent"], route["default_model"], route["default_effort"], selected),
            )
            options = _defaults(prefs, route)
            options["reasoning_effort"] = options["reasoning_effort"] or ""
            ws.runs.update_session(current["home_session_id"], **options)
        pending = [d for d in unified(ws,live) if d["canvas_id"]==cid]
        tasks = annotate_tasks(_tasks(conn, cid) + list(_coordination(ws,cid,pending)), pending)
        tasks.sort(key=lambda t:t["number"])
        owned = [t for t in tasks if t["bot_id"] == selected]
        catalog = bots()
        home = catalog[selected]["home_session_id"]
        sessions = {home, *(sid for t in owned for sid in t["session_ids"])}
        if req.action == "archive":
            if bot["coordinator"]:
                raise HTTPException(409, "The project coordinator must remain available")
            busy = [
                str(t["number"]) for t in owned if t["status"] in ("running", "paused")
                or (t["kind"] == "task" and t["status"] not in ("completed", "cancelled"))
            ]
            active = conn.execute(
                "SELECT id,session_id FROM agent_runs WHERE canvas_id=? AND status='running'",
                (cid,),
            ).fetchall()
            busy.extend(row["id"] for row in active if row["session_id"] in sessions)
            if busy:
                raise HTTPException(409, "Active tasks / runs: " + ", ".join(busy))
            conn.execute("UPDATE workbench_bots SET archived=1 WHERE id=?", (selected,))
            ws.runs.update_session(home, archived=True)
            catalog = bots()

        # A run cursor is scoped to the project. Never return unrelated prompts or traces.
        ids = ",".join("?" for _ in sessions)
        rows=conn.execute(f"""
            SELECT l.cursor,r.id,r.session_id,r.status,r.created_at,r.finished_at,r.checkout_id,
                CASE WHEN r.session_id=? THEN r.prompt ELSE '' END AS prompt,
                substr(r.final_answer,1,65536) AS summary,r.terminated_reason,p.task_id,
                NULL AS message_type,NULL AS event_id,NULL AS event_cursor,NULL AS payload_json,
                json_extract(r.cost_json,'$.coding_summary.changed_file_stats') AS stats_json,
                r.follow_up_of_attempt_id,r.memory_hits_json,
                json_extract(r.cost_json,'$.coding_summary.memory_updates') AS updates_json,
                json_extract(r.cost_json,'$.coding_summary.reasoning_text') AS reasoning_text,
                json_extract(r.cost_json,'$.coding_summary.reasoning_duration_ms')
                    AS reasoning_duration_ms,
                json_extract(r.cost_json,'$.coding_summary.bot_offer') AS offer_json,
                json_extract(r.config_json,'$.ride_along') AS ride_json,r.traces_json
            FROM workbench_timeline l JOIN agent_runs r ON r.id=l.run_id
            LEFT JOIN plan_item_attempts a ON a.run_id=r.id OR a.id=r.follow_up_of_attempt_id
            LEFT JOIN orchestration_plans p ON p.id=a.plan_id
            WHERE r.canvas_id=? AND r.status!='rewound' AND r.session_id IN ({ids})
                AND (? IS NULL OR l.cursor<?)
            UNION ALL
            SELECT l.cursor,e.event_id,coalesce(a.session_id,t.source_session_id),
                e.delivery_status,e.created_at,NULL,a.checkout_id,'',substr(e.content,1,1200),'',
                e.task_id,e.message_type,e.event_id,e.cursor,
                CASE WHEN (e.message_type='memory_context' AND e.sender_kind='system')
                    OR e.message_type IN ('agent_qa','follow_up','coordinator.review',
                    'progress','completion_report','escalation') THEN e.payload_json END,
                NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL
            FROM workbench_timeline l JOIN coordination_events e ON e.event_id=l.event_id
            JOIN coordination_tasks t ON t.id=e.task_id
            LEFT JOIN plan_item_attempts a ON a.id=e.attempt_id
            WHERE e.canvas_id=? AND t.bot_id=? AND (? IS NULL OR l.cursor<?)
            ORDER BY cursor DESC LIMIT ?""",
            (home,cid,*sessions,req.before,req.before,cid,selected,req.before,req.before,req.limit+1)
        ).fetchall()
        watermark=conn.execute("SELECT coalesce(max(cursor),0) FROM workbench_timeline "
                               "WHERE canvas_id=?",(cid,)).fetchone()[0]
        timeline = []
        for row in rows[:req.limit]:
            entry = dict(row)
            for column, field in (
                ("ride_json", "ride_along"),
                ("offer_json", "bot_offer"), ("memory_hits_json", "memory_hits"),
                ("updates_json", "memory_updates"), ("stats_json", "changed_file_stats"),
            ):
                if value := entry.pop(column):
                    entry[field] = json.loads(value)
            if traces := entry.pop("traces_json"):
                entry["tool_calls"] = [
                    call for trace in json.loads(traces) for call in trace.get("tool_calls", [])
                ]
            payload = entry.pop("payload_json")
            if payload:
                entry["payload"] = json.loads(payload)
                if entry["message_type"] == "memory_context":
                    entry["memory_hits"] = entry.pop("payload").get("memory_hits", [])
            timeline.append(entry)
        return {
            "inbox":pending,
            "pending_decision_count":len(pending),
            "sessions":[dict(row) for row in conn.execute(
                "SELECT id,title,executor,model,reasoning_effort,archived FROM agent_sessions "
                "WHERE canvas_id=? "
                f"AND id IN ({ids}) ORDER BY rowid",(cid,*sessions))],
            "workspace_id": workspace_id,
            "canvas_id": cid,
            "bot_id": selected,
            "bots": list(catalog.values()),
            "tasks": tasks,
            "writable": writable,
            "watermark": watermark,
            "timeline": annotate_timeline(timeline),
            "before": rows[req.limit - 1]["cursor"] if len(rows) > req.limit else None,
        }
