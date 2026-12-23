"""Read local signals, then reconcile a bounded inbox in one write transaction."""

from datetime import timedelta
from pathlib import Path
from uuid import uuid4

from fastapi import HTTPException
from memcanvas.domain.models import utc_now
from memcanvas.engine.artifacts import load_workspace_repo_root
from memcanvas.engine.composition import extract_terms
from memcanvas.engine.repo_git import _is_git_repo
from memcanvas.engine.repo_sync import analyze_canvas_drift

from .auto_memory import normalized, unsafe
from .memory_salvage import scan_salvage_candidates


def get_bot(ws, cid, bid, role):
    ws.scope.require("human", cid, role)
    row = ws.store._conn.execute(
        "SELECT * FROM workbench_bots WHERE canvas_id=? AND id=? AND archived=0", (cid, bid)
    ).fetchone()
    if not row:
        raise HTTPException(404, "Bot unavailable")
    return dict(row)


def _candidate(source, ref, title, why, ask):
    return dict(
        source_kind=source, target_ref=ref, title=title[:120], why=why[:400], ask=ask[:1000]
    )


def _label(name):
    return "（名称已隐藏）" if unsafe(name) else " ".join(name.split())[:80]


def _file_label(root, uri):
    if unsafe(uri):
        return "（路径已隐藏）"
    path = Path(uri)
    if path.is_absolute():
        uri = str(path.relative_to(root)) if path.is_relative_to(root) else path.name
    return _label(uri if len(uri) <= 80 else "…" + uri[-79:])


def _drift(ws, directory, cid):
    root = load_workspace_repo_root(directory)
    if not root or not _is_git_repo(root):
        return
    report = analyze_canvas_drift(ws, directory, "human", cid)
    active = {
        r[0]
        for r in ws.store._conn.execute(
            "SELECT id FROM working_nodes WHERE canvas_id=? AND status='active'"
            " AND kind!='capsule'",
            (cid,),
        )
    }
    items = [
        i for k in ("stale_items", "missing_items") for i in report[k] if i["node_id"] in active
    ]
    if items:
        nodes = sorted({i["node_id"] for i in items})
        files = "、".join(sorted({_file_label(root, i["uri"]) for i in items}))[:300]
        yield _candidate(
            "code_drift",
            nodes[0],
            f"复核记忆引用 · {files[:80]}",
            f"{len(nodes)} 条记忆引用的文件已变化或缺失，涉及 {files}",
            f"请核对项目记忆中发生代码漂移的引用（{files}），逐条审查并提出刷新方案，确认后再更新。",
        )


def _idle(db, bot, cutoff):
    scope = bot["canvas_id"], bot["id"]
    for row in db.execute(
        """
        SELECT id,title FROM coordination_tasks t WHERE canvas_id=? AND bot_id=?
        AND status IN ('running','paused') AND julianday(updated_at)<julianday(?)
        AND NOT EXISTS (
            SELECT 1 FROM agent_runs r WHERE r.canvas_id=t.canvas_id AND r.status='running'
            AND (r.session_id=t.source_session_id OR r.id IN (
                SELECT run_id FROM plan_item_attempts WHERE plan_id=t.active_plan_id)))
        ORDER BY updated_at,id""",
        (*scope, cutoff),
    ):
        title = _label(row["title"] or row["id"])
        yield _candidate(
            "idle_item",
            row["id"],
            f"继续 · {title}",
            "任务长时间没有更新，也没有正在运行的回合。",
            f"请检查任务「{title}」的阻塞原因，给出恢复或收尾步骤。",
        )
    for row in db.execute(
        """
        SELECT s.id,s.title,r.status FROM agent_sessions s JOIN agent_runs r ON r.rowid=(
            SELECT rowid FROM agent_runs WHERE canvas_id=s.canvas_id AND session_id=s.id
            AND status!='rewound' ORDER BY rowid DESC LIMIT 1)
        WHERE s.canvas_id=? AND s.archived=0 AND (s.id IN (
            SELECT source_id FROM workbench_tasks WHERE bot_id=? AND kind='session'
            UNION SELECT a.session_id FROM plan_item_attempts a
                JOIN orchestration_plans p ON p.id=a.plan_id
                JOIN coordination_tasks t ON t.id=p.task_id WHERE t.bot_id=? AND t.canvas_id=?
            UNION SELECT n.session_id FROM plan_node_runs n JOIN workbench_tasks w
                ON w.kind='plan' AND w.source_id=n.plan_id WHERE w.bot_id=?) OR s.id=?)
        AND r.status IN ('failed','interrupted') ORDER BY r.rowid DESC""",
        (*scope, bot["id"], *scope, bot["home_session_id"]),
    ):
        title = _label(row["title"] or bot["name"])
        reason = "失败" if row["status"] == "failed" else "中断"
        yield _candidate(
            "idle_item",
            row["id"],
            f"跟进 · {title}",
            f"最近一次执行{reason}，尚未继续。",
            f"请复盘会话「{title}」上次执行{reason}的原因，提出安全续接步骤。",
        )


def _salvage(ws, cid):
    candidates = scan_salvage_candidates(ws, cid)
    if candidates:
        first = candidates[0]
        yield _candidate(
            "memory_salvage",
            first["source_id"] if first["source"] == "memory" else first["candidate_hash"],
            f"复核历史决策 · {_label(first['preview'])}",
            f"{len(candidates)} 条历史记录含有明确的决策表述。",
            "请核对历史中的用户决策是否仍然有效，列出值得恢复的原文，先不要恢复。",
        )


def sense(ws, directory, bot, *, stale_hours=24):
    cid = bot["canvas_id"]
    cutoff = (utc_now() - timedelta(hours=stale_hours)).isoformat()
    yield from _drift(ws, directory, cid)
    db = ws.store._conn
    for row in db.execute(
        """
        SELECT id,branch_name,candidate_verified FROM execution_checkouts
        WHERE canvas_id=? AND status='ready' AND merged_sha IS NULL
        AND (candidate_verified=1 OR julianday(updated_at)<julianday(?))
        ORDER BY candidate_verified DESC,updated_at,id""",
        (cid, cutoff),
    ):
        name = _label(row["branch_name"])
        reason = (
            "已通过验证，尚未合入。" if row["candidate_verified"] else "长时间没有更新，尚未合入。"
        )
        yield _candidate(
            "stale_worktree",
            row["id"],
            f"审查 · {name}",
            reason,
            f"请审查工作树 {name} 的差异和验证结果，建议合入或清理步骤，等待确认。",
        )
    yield from _idle(db, bot, cutoff)
    yield from _salvage(ws, cid)


def history(db, cid, bid, *, only_open=False):
    condition = "status='open'"
    args = [cid, bid]
    if not only_open:
        condition += (
            " OR status='dismissed' OR (status='started' AND julianday(updated_at)>=julianday(?))"
        )
        args.append((utc_now() - timedelta(days=14)).isoformat())
    return [
        dict(row)
        for row in db.execute(
            f"SELECT * FROM bot_suggestions WHERE canvas_id=? AND bot_id=? AND ({condition}) "
            "ORDER BY updated_at DESC,rowid",
            args,
        )
    ]


def _terms(row):
    # Fixed template text must not make unrelated worktrees or tasks duplicates.
    title = row["title"]
    if row["source_kind"] != "patrol":
        title = title.partition(" · ")[2] or title
    return set(extract_terms(title)), set(
        extract_terms(" ".join(row[k] for k in ("title", "why", "ask")))
    )


def _similar(a, b):
    return bool(a) and len(a & b) / len(a | b) >= 0.65


def _duplicate(item, previous):
    subject, prose = _terms(item)
    for row in previous:
        if row["dedupe_key"] == item["dedupe_key"]:
            return True
        old_subject, old_prose = _terms(row)
        if _similar(subject, old_subject):
            return True
        if "patrol" in (item["source_kind"], row["source_kind"]) and _similar(prose, old_prose):
            return True
    return False


def reconcile(db, cid, bid, local, patrol):
    now = utc_now().isoformat()
    for item in local + patrol:
        item["dedupe_key"] = (
            item["source_kind"] + ":" + normalized(item["target_ref"] or item["title"])
        )
    live = {item["dedupe_key"]: item for item in local}
    before = history(db, cid, bid, only_open=True)
    for row in before:
        if row["source_kind"] == "patrol":
            continue
        item = live.get(row["dedupe_key"])
        if not item:
            db.execute(
                "UPDATE bot_suggestions SET status='expired',updated_at=? WHERE id=?",
                (now, row["id"]),
            )
        elif any(row[k] != item[k] for k in item):
            db.execute(
                "UPDATE bot_suggestions SET title=:title,why=:why,ask=:ask,"
                "updated_at=:now WHERE id=:id",
                dict(item, now=now, id=row["id"]),
            )
    previous = history(db, cid, bid)
    count = sum(row["status"] == "open" for row in previous)
    added = 0
    for item in local + patrol:
        if count + added >= 3:
            break
        if _duplicate(item, previous):
            continue
        db.execute(
            """INSERT INTO bot_suggestions
            (id,canvas_id,bot_id,dedupe_key,title,why,ask,source_kind,target_ref,
             status,created_at,updated_at)
            VALUES (:id,:cid,:bid,:dedupe_key,:title,:why,:ask,:source_kind,:target_ref,
                    'open',:now,:now)""",
            dict(item, id=uuid4().hex, cid=cid, bid=bid, now=now),
        )
        previous.append(item)
        added += 1
    db.execute(
        "UPDATE workbench_bots SET last_patrol_at=? WHERE id=? AND canvas_id=?", (now, bid, cid)
    )
    after = history(db, cid, bid, only_open=True)
    return dict(
        quiet=not added, added=added, suggestions=after, open_count=len(after), last_patrol_at=now
    ), before != after


def act(db, cid, bid, sid, action):
    row = db.execute(
        """UPDATE bot_suggestions SET status=?, updated_at=?
        WHERE canvas_id=? AND bot_id=? AND id=? AND status='open' RETURNING *""",
        ("started" if action == "start" else "dismissed", utc_now().isoformat(), cid, bid, sid),
    ).fetchone()
    if not row:
        raise HTTPException(404, "Open suggestion unavailable")
    return dict(suggestion=dict(row), ask=row["ask"], target_ref=row["target_ref"])
