"""Phase 5: Unified 5-state Work Items and quiet worker-to-Bot visibility."""

from __future__ import annotations

from pathlib import Path

from memcanvas.workspace import MemCanvasWorkspace
from memcanvas_server.bot_home import HomeRequest, bot_home
from memcanvas_server.orchestration.work_items import (
    annotate_tasks,
    annotate_timeline,
    event_visibility,
    project_work_state,
)
from memcanvas_server.schemas import CodingPreferences


def test_project_work_state_maps_all_raw_statuses_to_five_states():
    assert project_work_state("running") == "working"
    assert project_work_state("claiming") == "working"
    assert project_work_state("draft") == "waiting"
    assert project_work_state("needs_revision") == "waiting"
    assert project_work_state("ready") == "waiting"
    assert project_work_state("paused") == "waiting"
    assert project_work_state("pending") == "waiting"
    for status in (
        "question",
        "approval",
        "decision",
        "failed",
        "interrupted",
        "uncertain",
        "awaiting_verification",
    ):
        assert project_work_state(status) == "needs_you"
    assert project_work_state("running", pending_count=1) == "needs_you"
    assert project_work_state("running", attempt_statuses=["awaiting_verification"]) == "needs_you"
    assert project_work_state("completed") == "done"
    assert project_work_state("verified") == "done"
    assert project_work_state("cancelled") == "canceled"
    assert project_work_state("archived") == "canceled"
    # Legacy read-only plans never appear active.
    assert project_work_state("running", kind="plan") == "done"
    assert project_work_state("cancelled", kind="plan") == "canceled"


def test_event_visibility_separates_coordinator_only_chatter():
    for quiet in ("progress", "heartbeat", "agent_qa", "memory_context"):
        assert event_visibility(quiet) == "coordinator_only"
    for visible in (None, "escalation", "completion_report", "directed_message", "follow_up"):
        assert event_visibility(visible) == "user_facing"


def test_annotate_tasks_and_bot_home_projection(tmp_path: Path):
    ws = MemCanvasWorkspace(tmp_path / "memcanvas.db")
    canvas = ws.canvas.create_canvas("human", "Work Items")
    prefs = CodingPreferences()
    initial = bot_home(
        ws,
        canvas.id,
        HomeRequest(workspace_dir=str(tmp_path)),
        prefs=prefs,
    )
    bot_id = initial["bot_id"]
    ws_id = initial["workspace_id"]

    # Link two sessions with distinct terminal/active run states.
    s_done = ws.runs.create_session("sess_done", canvas.id, title="Done chat", executor="codex")
    s_fail = ws.runs.create_session("sess_fail", canvas.id, title="Failed chat", executor="codex")
    s_wait = ws.runs.create_session("sess_wait", canvas.id, title="Waiting chat", executor="codex")
    for sid in (s_done.id, s_fail.id, s_wait.id):
        bot_home(
            ws,
            canvas.id,
            HomeRequest(
                workspace_dir=str(tmp_path),
                workspace_id=ws_id,
                action="link",
                bot_id=bot_id,
                session_id=sid,
            ),
            prefs=prefs,
        )
    with ws.store.transaction() as db:
        db.execute(
            """INSERT INTO agent_runs
            (id,canvas_id,session_id,actor_id,model,prompt,status,final_answer,created_at)
            VALUES (?,?,?,?,?,?,?,?,?)""",
            (
                "run_done",
                canvas.id,
                s_done.id,
                "human",
                "codex",
                "hi",
                "completed",
                "ok",
                "2026-12-23T01:00:00+00:00",
            ),
        )
        db.execute(
            """INSERT INTO agent_runs
            (id,canvas_id,session_id,actor_id,model,prompt,status,final_answer,created_at)
            VALUES (?,?,?,?,?,?,?,?,?)""",
            (
                "run_fail",
                canvas.id,
                s_fail.id,
                "human",
                "codex",
                "oops",
                "failed",
                "",
                "2026-12-23T01:01:00+00:00",
            ),
        )

    view = bot_home(
        ws,
        canvas.id,
        HomeRequest(workspace_dir=str(tmp_path), workspace_id=ws_id, bot_id=bot_id),
        prefs=prefs,
    )
    by_source = {t["source_id"]: t["work_state"] for t in view["tasks"]}
    assert by_source[s_done.id] == "done"
    assert by_source[s_fail.id] == "needs_you"
    assert by_source[s_wait.id] == "waiting"
    assert all(entry["visibility"] == "user_facing" for entry in view["timeline"])

    annotated = annotate_timeline(
        [
            {"id": "1", "message_type": "progress"},
            {"id": "2", "message_type": "agent_qa"},
            {"id": "3", "message_type": "escalation"},
            {"id": "4", "message_type": None},
        ]
    )
    assert [e["visibility"] for e in annotated] == [
        "coordinator_only",
        "coordinator_only",
        "user_facing",
        "user_facing",
    ]
    tasks = annotate_tasks(
        [
            {
                "kind": "task",
                "source_id": "t1",
                "status": "running",
                "session_ids": ["s1"],
                "attempts": [],
            }
        ],
        pending=[{"kind": "approval", "task_id": "t1", "session_id": "s1"}],
    )
    assert tasks[0]["work_state"] == "needs_you"
