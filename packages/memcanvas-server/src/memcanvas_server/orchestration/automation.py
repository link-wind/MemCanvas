"""M4 local event rules: non-executing, non-authorizing reminders and pending memory drafts."""

from __future__ import annotations

import json
import sqlite3
from typing import Any, Literal

from memcanvas.domain.errors import NotFoundError
from memcanvas.storage.coordination_repo import now, uid
from pydantic import BaseModel, Field

from .memory_cycle import GenerateCandidatesRequest, generate_memory_candidates

ALLOWED_EVENTS = frozenset({"attempt.failed", "item.verified"})
ALLOWED_ACTIONS = frozenset({"reminder", "draft_memory_candidate"})


class CreateAutomationRuleRequest(BaseModel, extra="forbid"):
    name: str = Field(min_length=1, max_length=200)
    event_type: Literal["attempt.failed", "item.verified"]
    action_type: Literal["reminder", "draft_memory_candidate"]
    scope: dict[str, Any] = Field(default_factory=dict)
    enabled: bool = True


class UpdateAutomationRuleRequest(BaseModel, extra="forbid"):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    scope: dict[str, Any] | None = None
    enabled: bool | None = None


def _row_to_rule(row: Any) -> dict[str, Any]:
    d = dict(row)
    return {
        "id": d["id"],
        "canvas_id": d["canvas_id"],
        "name": d["name"],
        "version": int(d["version"]),
        "event_type": d["event_type"],
        "scope": json.loads(d["scope_json"] or "{}"),
        "action_type": d["action_type"],
        "enabled": bool(d["enabled"]),
        "created_at": d["created_at"],
        "updated_at": d["updated_at"],
    }


def _row_to_result(row: Any) -> dict[str, Any]:
    d = dict(row)
    return {
        "id": d["id"],
        "rule_id": d["rule_id"],
        "rule_version": int(d["rule_version"]),
        "canvas_id": d["canvas_id"],
        "source_event_id": d["source_event_id"],
        "event_type": d["event_type"],
        "action_type": d["action_type"],
        "status": d["status"],
        "summary": d["summary"],
        "artifact_ref": json.loads(d["artifact_ref_json"] or "{}"),
        "created_at": d["created_at"],
    }


def list_rules(state: Any, canvas_id: str) -> list[dict[str, Any]]:
    ws = state.workspace
    ws.store.get_canvas(canvas_id)
    ws.scope.require("human", canvas_id, "read")
    rows = ws.store._conn.execute(
        "SELECT * FROM automation_rules WHERE canvas_id=? ORDER BY created_at DESC",
        (canvas_id,),
    ).fetchall()
    rules = [_row_to_rule(r) for r in rows]
    for rule in rules:
        res_rows = ws.store._conn.execute(
            "SELECT * FROM automation_results WHERE rule_id=? ORDER BY created_at DESC LIMIT 10",
            (rule["id"],),
        ).fetchall()
        rule["recent_results"] = [_row_to_result(rr) for rr in res_rows]
    return rules


def create_rule(
    state: Any, canvas_id: str, req: CreateAutomationRuleRequest
) -> dict[str, Any]:
    ws = state.workspace
    ws.store.get_canvas(canvas_id)
    ws.scope.require("human", canvas_id, "write")
    rid = uid("rule")
    ts = now()
    with ws.store.transaction() as db:
        db.execute(
            """INSERT INTO automation_rules (
                id, canvas_id, name, version, event_type, scope_json, action_type,
                enabled, created_at, updated_at
            ) VALUES (?, ?, ?, 1, ?, ?, ?, ?, ?, ?)""",
            (
                rid,
                canvas_id,
                req.name.strip(),
                req.event_type,
                json.dumps(req.scope, ensure_ascii=False),
                req.action_type,
                1 if req.enabled else 0,
                ts,
                ts,
            ),
        )
    row = ws.store._conn.execute(
        "SELECT * FROM automation_rules WHERE id=?", (rid,)
    ).fetchone()
    rule = _row_to_rule(row)
    rule["recent_results"] = []
    return rule


def update_rule(
    state: Any, rule_id: str, req: UpdateAutomationRuleRequest
) -> dict[str, Any]:
    ws = state.workspace
    row = ws.store._conn.execute(
        "SELECT * FROM automation_rules WHERE id=?", (rule_id,)
    ).fetchone()
    if not row:
        raise NotFoundError("Automation rule not found")
    cur = _row_to_rule(row)
    ws.scope.require("human", cur["canvas_id"], "write")
    new_name = req.name.strip() if req.name is not None else cur["name"]
    new_scope = req.scope if req.scope is not None else cur["scope"]
    new_enabled = req.enabled if req.enabled is not None else cur["enabled"]
    # Bump version only when scope changes; toggling enabled preserves dedup for prior events
    new_version = cur["version"] + (1 if req.scope is not None and req.scope != cur["scope"] else 0)
    with ws.store.transaction() as db:
        db.execute(
            """UPDATE automation_rules
               SET name=?, version=?, scope_json=?, enabled=?, updated_at=?
               WHERE id=?""",
            (
                new_name,
                new_version,
                json.dumps(new_scope, ensure_ascii=False),
                1 if new_enabled else 0,
                now(),
                rule_id,
            ),
        )
    updated = _row_to_rule(
        ws.store._conn.execute("SELECT * FROM automation_rules WHERE id=?", (rule_id,)).fetchone()
    )
    updated["recent_results"] = list_rule_results(state, rule_id, limit=10)
    return updated


def list_rule_results(state: Any, rule_id: str, *, limit: int = 50) -> list[dict[str, Any]]:
    ws = state.workspace
    row = ws.store._conn.execute(
        "SELECT canvas_id FROM automation_rules WHERE id=?", (rule_id,)
    ).fetchone()
    if not row:
        raise NotFoundError("Automation rule not found")
    ws.scope.require("human", row["canvas_id"], "read")
    rows = ws.store._conn.execute(
        "SELECT * FROM automation_results WHERE rule_id=? ORDER BY created_at DESC LIMIT ?",
        (rule_id, max(1, min(limit, 200))),
    ).fetchall()
    return [_row_to_result(r) for r in rows]


def _matches_scope(scope: dict[str, Any], payload: dict[str, Any]) -> bool:
    if not scope:
        return True
    if scope.get("task_id") and payload.get("task_id") != scope["task_id"]:
        return False
    if scope.get("bot_id") and payload.get("bot_id") != scope["bot_id"]:
        return False
    if scope.get("item_key") and payload.get("item_key") != scope["item_key"]:
        return False
    return True


def evaluate_automation_event(
    state: Any,
    canvas_id: str,
    event_type: str,
    source_event_id: str,
    payload: dict[str, Any],
    *,
    origin: str = "coordinator",
) -> list[dict[str, Any]]:
    """Evaluate enabled local event rules with exact-once dedup and zero execution authority.

    Guarantees:
    - Never loops (ignores automation-originated events and non-whitelisted event types).
    - Disabled rules do not fire.
    - Deduplicates by UNIQUE(rule_id, rule_version, source_event_id).
    - Never launches runs, grants approvals, sends external messages, merges Git, or accepts memory.
    """
    if origin == "automation" or event_type not in ALLOWED_EVENTS or not source_event_id:
        return []
    ws = state.workspace
    rows = ws.store._conn.execute(
        "SELECT * FROM automation_rules WHERE canvas_id=? AND event_type=? AND enabled=1",
        (canvas_id, event_type),
    ).fetchall()
    created: list[dict[str, Any]] = []
    for row in rows:
        rule = _row_to_rule(row)
        if rule["action_type"] not in ALLOWED_ACTIONS:
            continue
        if not _matches_scope(rule["scope"], payload):
            continue
        # Check dedup before producing any side-effect (like memory candidate draft)
        existing = ws.store._conn.execute(
            """SELECT id FROM automation_results
               WHERE rule_id=? AND rule_version=? AND source_event_id=?""",
            (rule["id"], rule["version"], source_event_id),
        ).fetchone()
        if existing:
            continue

        artifact_ref: dict[str, Any] = {
            "task_id": payload.get("task_id"),
            "item_id": payload.get("item_id"),
            "attempt_id": payload.get("attempt_id"),
        }
        status = "created"
        summary = ""
        if rule["action_type"] == "reminder":
            item_key = payload.get("item_key") or payload.get("item_id") or "item"
            err = payload.get("error") or payload.get("reason") or "execution failed"
            summary = f"Reminder: {item_key} ({event_type}) — {str(err)[:240]}"
            artifact_ref["kind"] = "reminder"
        elif rule["action_type"] == "draft_memory_candidate":
            task_id = payload.get("task_id")
            attempt_id = payload.get("attempt_id")
            candidates: list[dict[str, Any]] = []
            if event_type == "item.verified" and task_id and attempt_id:
                candidates = generate_memory_candidates(
                    ws, state.project_dir, task_id, GenerateCandidatesRequest(), verified_id=attempt_id,
                )
            artifact_ref["kind"] = "memory_candidates"
            artifact_ref["candidate_ids"] = [c["id"] for c in candidates]
            if candidates:
                summary = f"Drafted {len(candidates)} pending memory candidate(s) for review."
            else:
                status = "skipped"
                summary = "No new memory candidates generated (already drafted or no verified evidence)."

        res_id = uid("ares")
        ts = now()
        try:
            with ws.store.transaction() as db:
                db.execute(
                    """INSERT INTO automation_results (
                        id, rule_id, rule_version, canvas_id, source_event_id,
                        event_type, action_type, status, summary, artifact_ref_json, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        res_id,
                        rule["id"],
                        rule["version"],
                        canvas_id,
                        source_event_id,
                        event_type,
                        rule["action_type"],
                        status,
                        summary,
                        json.dumps(artifact_ref, ensure_ascii=False),
                        ts,
                    ),
                )
        except sqlite3.IntegrityError:
            # Concurrent replay hit UNIQUE(rule_id, rule_version, source_event_id)
            continue
        rec = _row_to_result(
            ws.store._conn.execute("SELECT * FROM automation_results WHERE id=?", (res_id,)).fetchone()
        )
        created.append(rec)
    return created
