"""Local transcript operations. Call mutations within a workspace transaction."""

from datetime import UTC, datetime
from uuid import uuid4

from memcanvas.domain.errors import RunConflictError
from memcanvas.engine.artifacts import load_workspace_repo_root

from memcanvas_server.coding.attachments import restored_attachments
from memcanvas_server.coding.checkout import lock_repository
from memcanvas_server.coding.checkpoints import restore_files, validate_range


def conversation_history(ws, session):
    if not session:
        return ""
    with ws.store.transaction() as conn:
        rows = conn.execute(
            """SELECT substr(prompt,1,4096), substr(final_answer,1,12288) FROM agent_runs
               WHERE session_id=? AND rowid>? AND status NOT IN ('running','rewound')
               ORDER BY rowid DESC LIMIT 12""",
            (session.id, session.context_cleared_after_rowid or 0),
        ).fetchall()
    summary = session.compacted_summary.encode()[:3072].decode(errors="ignore")
    remaining = 12288 - len(summary.encode())
    turns = []
    for prompt, reply in rows:
        if remaining < 64:
            break
        question = prompt.encode()[: remaining // 2].decode(errors="ignore")
        block = f"\n\nUser: {question}\nAssistant: {reply}".encode()[:remaining]
        turns.append(block.decode(errors="ignore"))
        remaining -= len(block)
    return (summary + "".join(reversed(turns))).strip()


def owning_bot(conn, sid):
    row = conn.execute(
        """SELECT id FROM workbench_bots WHERE home_session_id=?
           UNION ALL SELECT bot_id FROM workbench_tasks WHERE kind='session' AND source_id=?""",
        (sid, sid),
    ).fetchone()
    return row[0] if row else None


def target(conn, sid, rid):
    row = conn.execute(
        """SELECT rowid,prompt FROM agent_runs WHERE session_id=? AND id=?
           AND status NOT IN ('running','rewound')""",
        (sid, rid),
    ).fetchone()
    if not row:
        raise RunConflictError("Choose a completed turn in this session.")
    return row


def fork(ws, conn, source, rid, bot):
    if source.archived:
        raise RunConflictError("Unarchive this session before forking.")
    end = target(conn, source.id, rid)[0] if rid is not None else None
    rows = conn.execute(
        """SELECT id FROM agent_runs WHERE session_id=? AND status NOT IN ('running','rewound')
           AND (? IS NULL OR rowid<=?) ORDER BY rowid""",
        (source.id, end, end),
    ).fetchall()
    sid = f"sess_{uuid4().hex[:10]}"
    ws.runs.create_session(
        sid,
        source.canvas_id,
        title=f"{source.title.strip().removesuffix(' · 分叉')[:54] or '会话'} · 分叉",
        executor=source.executor,
        provider_instance_id=source.provider_instance_id,
        model=source.model,
        reasoning_effort=source.reasoning_effort,
        bound_node_ids=source.bound_node_ids,
        external_session={},
    )
    for row in rows:
        run = ws.runs.get_run(row[0])
        if run.config.get("context_reset"):
            conn.execute(
                """UPDATE agent_sessions SET context_cleared_after_rowid=(
                   SELECT COALESCE(MAX(rowid),0) FROM agent_runs WHERE session_id=?) WHERE id=?""",
                (sid, sid),
            )
        config = dict(run.config, session_id=sid, forked_from_run_id=run.id)
        for key in (
            "checkpoint",
            "checkpoint_error",
            "checkout_id",
            "proposal_id",
            "idempotency_key",
            "owner_instance_id",
            "follow_up_of_attempt_id",
            "resume_session_id",
        ):
            config.pop(key, None)
        ws.runs.create_run(
            run.model_copy(
                update=dict(
                    id=f"run_{uuid4().hex[:12]}",
                    session_id=sid,
                    config=config,
                    artifacts={},
                    checkout_id=None,
                    proposal_id=None,
                    proposal_status=None,
                    idempotency_key=None,
                    follow_up_of_attempt_id=None,
                    owner_instance_id=None,
                )
            )
        )
    if bot:
        conn.execute(
            "INSERT INTO workbench_tasks(bot_id,kind,source_id) VALUES (?,'session',?)",
            (bot, sid),
        )
    return ws.runs.update_session(sid, turn_count=len(rows)).model_dump()


def _range(ws, conn, sid, rid):
    ws.runs.check_launch(sid, ws.runs.get_session(sid).canvas_id, None)
    start, prompt = target(conn, sid, rid)
    affected = conn.execute(
        """SELECT r.id,
              EXISTS(SELECT 1 FROM plan_item_attempts WHERE run_id=r.id)
              OR EXISTS(SELECT 1 FROM plan_node_runs WHERE run_id=r.id)
              OR EXISTS(SELECT 1 FROM checkout_leases WHERE status='active'
                        AND (run_id=r.id OR checkout_id=r.checkout_id)) AS protected
           FROM agent_runs r WHERE r.session_id=? AND r.rowid>=? AND r.status!='rewound'
           ORDER BY r.rowid""",
        (sid, start),
    ).fetchall()
    if any(row["protected"] for row in affected):
        raise RunConflictError("A coordinated turn or leased checkout cannot be rewound.")
    return start, prompt, affected


def _mutate(conn, sid, start, prompt, affected):
    conn.execute(
        "UPDATE agent_runs SET status='rewound' WHERE session_id=? AND rowid>=?", (sid, start)
    )
    conn.execute(
        """UPDATE agent_sessions SET external_session_json='{}',compacted_summary='',
           compacted_until_run_id=NULL,updated_at=?,turn_count=(
               SELECT count(*) FROM agent_runs WHERE session_id=? AND status!='rewound')
           WHERE id=?""",
        (datetime.now(UTC).isoformat(), sid, sid),
    )
    return dict(session_id=sid, rewound_run_ids=[r[0] for r in affected], prompt=prompt)


def rewind(ws, conn, sid, req, directory, *, disk, preview=False):
    start, prompt, affected = _range(ws, conn, sid, req.run_id)
    run = ws.runs.get_run(req.run_id)
    if preview or req.restore_files:
        info = dict(
            turn_count=len(affected),
            worktree_isolated=bool(run.checkout_id),
            restorable=False,
            reason=None,
        )
        try:
            if not run.config.get("checkpoint", {}).get("pre_ref"):
                raise RunConflictError("Missing turn checkpoint.")
            root = load_workspace_repo_root(directory)
            if not root:
                raise RunConflictError("No Git repository is bound.")
            disk.enter_context(lock_repository(root))
            runs = [run, *(ws.runs.get_run(row[0]) for row in affected[1:])]
            path, checkpoint = validate_range(ws, directory, root, runs)
        except Exception as exc:
            if preview:
                return {**info, "reason": str(exc)}
            raise RunConflictError(str(exc)) from exc
        if preview:
            return {**info, "restorable": True}
    attachments = restored_attachments(directory, run)
    result = _mutate(conn, sid, start, prompt, affected)
    if req.restore_files:
        try:
            ref = disk.enter_context(restore_files(path, checkpoint))
        except Exception as exc:
            raise RunConflictError(str(exc)) from exc
    else:
        ref = None
    if attachments or "restore_files" in req.model_fields_set:
        result.update(
            files_restored=req.restore_files, pre_rewind_ref=ref, restored_attachments=attachments
        )
    return result
