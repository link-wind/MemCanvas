"""Bounded native-resume deltas. All queue writes share the caller's transaction."""

import json
from uuid import uuid4

from memcanvas.domain.models import utc_now

from .auto_memory import unsafe


def enqueue_ride_along(
    db, cid, kind, summary, *, exclude_session_id=None, target_session_ids=None, payload=None
):
    data = json.dumps(payload or {}, ensure_ascii=False)
    if not summary.strip() or unsafe(summary) or unsafe(data) or len(data) > 2048:
        return 0
    summary = " ".join(summary.split()).replace("<", "‹").replace(">", "›")[:240]
    count = 0
    for row in db.execute(
        """SELECT id FROM agent_sessions WHERE canvas_id=? AND archived=0
                            AND external_session_json!='{}'""",
        (cid,),
    ):
        sid = row["id"]
        if sid == exclude_session_id or (
            target_session_ids is not None and sid not in target_session_ids
        ):
            continue
        if db.execute(
            """SELECT 1 FROM session_ride_along WHERE session_id=?
                        AND delivered_run_id IS NULL AND summary=?""",
            (sid, summary),
        ).fetchone():
            continue
        db.execute(
            """INSERT INTO session_ride_along
            (id,canvas_id,session_id,kind,summary,payload_json,created_at)
            VALUES (?,?,?,?,?,?,?)""",
            (uuid4().hex, cid, sid, kind, summary, data, utc_now().isoformat()),
        )
        db.execute(
            """DELETE FROM session_ride_along WHERE id IN
            (SELECT id FROM session_ride_along WHERE session_id=? AND delivered_run_id IS NULL
            ORDER BY created_at DESC,rowid DESC LIMIT -1 OFFSET 20)""",
            (sid,),
        )
        count += 1
    return count


def remove_pending_memory(db, cid, nid):
    removed = db.execute(
        """DELETE FROM session_ride_along WHERE canvas_id=? AND delivered_run_id IS NULL
               AND kind='memory_updated' AND json_extract(payload_json,'$.node_id')=?
               RETURNING session_id""",
        (cid, nid),
    )
    return [row[0] for row in removed]


def undo_tidy_notifications(db, cid, run_id, undo):
    # A session that never saw this tidy should not receive an undo out of context.
    rows = db.execute(
        """SELECT session_id,delivered_run_id FROM session_ride_along WHERE canvas_id=?
        AND json_extract(payload_json,'$.tidy_run')=?""",
        (cid, run_id),
    )
    delivered = [r[0] for r in rows if r[1]]
    db.execute(
        """DELETE FROM session_ride_along WHERE canvas_id=? AND delivered_run_id IS NULL
        AND json_extract(payload_json,'$.tidy_run')=?""",
        (cid, run_id),
    )
    if delivered:
        enqueue_ride_along(
            db, cid, "memory_updated", "上次项目记忆整理已撤销。", target_session_ids=delivered
        )
    for node in undo["nodes"]:
        if targets := undo["pending"].get(node["id"]):
            enqueue_ride_along(
                db,
                cid,
                "memory_updated",
                node["content"] or node["title"],
                target_session_ids=targets,
                payload={"node_id": node["id"]},
            )


def enqueue_memory(db, cid, node):
    remove_pending_memory(db, cid, node.id)
    if not unsafe(node.title):
        enqueue_ride_along(
            db, cid, "memory_updated", node.content or node.title, payload={"node_id": node.id}
        )


def enqueue_turn_updates(ws, cid, sid, summary, task_id=None, answer=""):
    drift = summary.get("drift_report") or {}
    files = {
        item["uri"]
        for key in ("stale_items", "missing_items")
        for item in drift.get(key, [])
        if item.get("uri") and not unsafe(item["uri"])
    }
    updates = summary.get("memory_updates") or []
    if not (updates or files or task_id):
        return
    with ws.store.transaction() as db:
        for item in updates:
            remove_pending_memory(db, cid, item["node_id"])
            enqueue_ride_along(
                db,
                cid,
                "memory_updated",
                item["content"],
                exclude_session_id=sid,
                payload={"node_id": item["node_id"]},
            )
        if files:
            enqueue_ride_along(
                db,
                cid,
                "code_drift",
                "代码引用变化或缺失 · " + "、".join(sorted(files)),
                exclude_session_id=sid,
            )
        if task_id and answer:
            target = db.execute(
                """SELECT b.home_session_id FROM coordination_tasks t
                JOIN workbench_bots b ON t.bot_id=b.id AND b.canvas_id=t.canvas_id
                WHERE t.id=? AND t.canvas_id=? AND b.archived=0""",
                (task_id, cid),
            ).fetchone()
            if target:
                enqueue_ride_along(
                    db,
                    cid,
                    "handoff",
                    answer,
                    exclude_session_id=sid,
                    target_session_ids=[target[0]],
                )


def claim_ride_along(db, session_id, run_id):
    rows = db.execute(
        """SELECT id,kind,summary FROM session_ride_along
        WHERE session_id=? AND delivered_run_id IS NULL ORDER BY created_at,rowid LIMIT 5""",
        (session_id,),
    ).fetchall()
    if not rows:
        return [], ""
    header, footer = "<project-memory-updates>\n", "</project-memory-updates>\n\n"
    budget = (1200 - len(header) - len(footer)) // len(rows)
    entries = []
    for row in rows:
        kind = row["kind"]
        summary = row["summary"][: budget - len(kind) - 5]
        header += f"- {kind}: {summary}\n"
        entries.append(dict(kind=kind, summary=summary))
        db.execute(
            "UPDATE session_ride_along SET delivered_run_id=? WHERE id=? "
            "AND delivered_run_id IS NULL",
            (run_id, row["id"]),
        )
    return entries, header + footer
