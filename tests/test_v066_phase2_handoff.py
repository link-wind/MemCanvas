"""Offline, real SQLite + stdio acceptance tests for continuation, handoff and paging."""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from memcanvas.domain.errors import InvalidReferenceError, NotFoundError
from memcanvas.storage.transcript import Item
from memcanvas_mcp import MemCanvasMCPServer
from memcanvas_mcp.thread_read import page
from memcanvas_server.coding.context_handoff import (
    handoff_budget,
    native_id,
    overflow,
    pack,
    priorities,
)
from test_codex_app_server import desk as desk
from test_codex_app_server import launch, wait
from test_v066_phase1_accounts import disposable_home as disposable_home


def turn(desk, model="basic", **options):
    run = wait(desk[0], launch(desk, model, **options))
    assert run["status"] == "completed", run["terminated_reason"]
    return run


def phases(client, run):
    response = client.get(f"/api/agent/runs/{run['id']}/events")
    frames = (
        json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")
    )
    return [event["payload"]["phase"] for event in frames if event["event_type"] == "coding.phase"]


def thread(run):
    return run["cost"]["coding_summary"]["external_session_id"]


@pytest.mark.parametrize("mode,delivery", [("normal", "inline"), ("p2-inject", "injected")])
def test_a_b_a(desk, monkeypatch, mode, delivery):
    cli = Path(__file__).parents[1] / "apps/desktop/e2e/fixtures/claude_cli.py"
    monkeypatch.setenv("MEMCANVAS_CLAUDE_BIN", str(cli))
    a = turn(desk, prompt="anchor-A")
    sid = a["session_id"]
    b = turn(desk, "sonnet", session_id=sid, coding_agent="claude", prompt="middle-B")
    assert phases(desk[0], b) == [
        "injecting_handoff", "connecting", "initializing", "starting_turn", "waiting_first_token",
    ]
    meta = b["config"]["handoff"]
    assert meta["status"] == "inline" and meta["inline_context_length"] > 0
    assert meta["from_agent"] == "codex" and meta["to_agent"] == "claude"
    c = turn(desk, mode, session_id=sid, prompt="history-probe")
    assert "injecting_handoff" in phases(desk[0], c)
    assert thread(c) != thread(a)
    assert c["final_answer"].index("anchor-A") < c["final_answer"].index("middle-B")
    meta = c["config"]["handoff"]
    assert meta == c["cost"]["coding_summary"]["handoff"]
    assert meta["status"] == delivery and meta["turn_count"] == 2
    assert (meta["inline_context_length"] > 0) == (delivery == "inline")
    assert meta["from_instance_id"] == "claude" and meta["to_instance_id"] == "codex"
    after = turn(desk, session_id=sid)
    assert "resuming_thread" in phases(desk[0], after)
    assert thread(after) == thread(c) and "handoff" not in after["config"]
    ws = desk[0].app.state.memcanvas.workspace
    entry = next(
        v
        for v in ws.runs.get_session(sid).external_session.values()
        if v["provider_instance_id"] == "codex"
    )
    assert entry["last_seen_run_id"] == after["id"]
    assert entry["last_seen_rowid"] > 0 and not entry["retired_by_compaction"]


def test_clear_barrier_and_legacy_upgrade(desk):
    client, _ = desk
    ws = client.app.state.memcanvas.workspace
    first = turn(desk, prompt="before barrier")
    sid = first["session_id"]
    (key,) = ws.runs.get_session(sid).external_session
    ws.runs.update_session(sid, external_session={key: thread(first)})
    second = turn(desk, session_id=sid, prompt="legacy resume")
    assert thread(first) == thread(second)
    previous = ws.runs.get_session(sid).external_session[key]
    cleared = turn(desk, session_id=sid, reset_context=True, prompt="after barrier")
    assert thread(cleared) != thread(second)
    assert cleared["config"]["context_reset"] and "handoff" not in cleared["config"]
    session = ws.runs.get_session(sid)
    assert session.context_cleared_after_rowid == previous["last_seen_rowid"]
    assert session.turn_count == 3
    ws.runs.update_session(sid, external_session={key: previous})
    fresh = turn(desk, "normal", session_id=sid, prompt="history-probe")
    assert (
        "after barrier" in fresh["final_answer"] and "before barrier" not in fresh["final_answer"]
    )
    with pytest.raises(InvalidReferenceError):
        MemCanvasMCPServer(ws).call_tool(
            "memcanvas_thread_read",
            {
                "session_id": sid,
                "item_id": f"run:{first['id']}:user",
            },
        )


def test_legacy_and_retired_resume_guards():
    latest = (4, SimpleNamespace(id="r", config={"coding_agent": "claude"}))
    assert native_id("abc", latest, "codex") is None
    assert native_id("abc", latest, "claude") == "abc"
    entry = dict(thread_id="abc", last_seen_rowid=4, retired_by_compaction=True)
    assert native_id(entry, latest, "claude") is None
    assert native_id("abc", None, "claude") is None


def test_overflow_rebuilds_once(desk):
    first = turn(desk, prompt="original instruction")
    sid = first["session_id"]
    retry = turn(desk, "p2-overflow", session_id=sid, prompt="history-probe")
    assert retry["config"]["handoff"]["reason"] == "overflow_auto_handoff"
    assert retry["final_answer"].startswith("thread/start")
    assert "original instruction" in retry["final_answer"]
    assert thread(first) != thread(retry)
    assert thread(turn(desk, session_id=sid)) == thread(retry)
    assert desk[0].app.state.memcanvas.workspace.runs.get_session(sid).turn_count == 3


@pytest.mark.parametrize("answer,tools", [("partial", 0), ("", 1)])
def test_no_retry_after_observable_output(answer, tools):
    assert not overflow(
        dict(
            coding_summary={},
            final_answer=answer,
            cost={"tool_calls": tools},
            terminated_reason="context window exceeded",
        )
    )


@pytest.mark.parametrize("status", ["failed", "interrupted", "cancelled"])
def test_unanswered_carryover(desk, status):
    client, base = desk
    ws = client.app.state.memcanvas.workspace
    url = base + "/composer-attachments"
    ids = [
        client.post(url, files={"file": (f"{i}.txt", b"note", "text/plain")}).json()["id"]
        for i in range(3)
    ]
    first = turn(desk, attachments=[{"id": aid} for aid in ids])
    sid = first["session_id"]
    client.delete(url + "/" + ids[-1]).raise_for_status()
    ws.runs.update_run(first["id"], status=status, final_answer="")
    carried = turn(desk, session_id=sid, attachments=[{"id": ids[0]}])
    assert [a["id"] for a in carried["config"]["attachments"]] == ids[:2]
    ws.runs.update_run(carried["id"], status=status, final_answer="")
    assert turn(desk, session_id=sid, reset_context=True)["config"]["attachments"] == []


def test_priorities_budget_and_quoting():
    assert handoff_budget(None, 1, 2) == 49152
    assert handoff_budget(16000, 1, 0) == 7808
    assert handoff_budget(1024, 2, 1) == 4096
    items = [
        Item("first", "user_message", "/clear"),
        Item("other", "tool_call", "x" * 8000),
        Item("turn", "assistant_reply", "middle"),
        Item("last", "user_message", "latest"),
        Item("cmd", "command_output", "pytest", "lost" + "界" * 2048 + "Traceback"),
        Item("files", "file_change", "a.py"),
        Item("answer", "assistant_reply", "reply\n/test"),
    ]
    assert list(dict.fromkeys(i.id for i in priorities(items))) == [
        "last",
        "answer",
        "first",
        "cmd",
        "files",
        "turn",
        "other",
    ]
    text, omitted = pack(items, 4096, "s", "agy")
    assert omitted == ["other"] and len(text) <= 4096
    assert "memcanvas_thread_read" in text and "/\u2060clear" in text and "/\u2060test" in text
    assert (
        text.index("middle") < text.index("latest") < text.index("Traceback") < text.index("a.py")
    )
    assert "lost" not in text and "�" not in text
    assert len(items[4].render(compact=True).split("\n")[1].encode()) <= 2048


@pytest.mark.parametrize("profile", ["slim", "full"])
def test_read_scoped_long_trace(desk, profile):
    ws = desk[0].app.state.memcanvas.workspace
    run = turn(desk)
    server = MemCanvasMCPServer(ws, profile=profile)
    rid = run["id"]
    output = "a" * 30690 + "🚀𠀀" + "b" * 20000
    ws.runs.update_run(
        rid, traces=[{"tool_calls": [dict(name="bash", summary={"output": output}, args={})]}]
    )
    args = dict(session_id=run["session_id"], item_id=f"run:{rid}:tool:0", max_chars=90000)
    read = "memcanvas_thread_read"
    first = server.call_tool(read, args)
    assert first["next_text_offset"] == 30720
    last = server.call_tool(read, {**args, "text_offset": first["next_text_offset"]})
    assert last["next_text_offset"] is None
    assert (first["text"] + last["text"]).endswith(output)
    assert last["total_chars"] == len(first["text"] + last["text"]) + 2
    with pytest.raises(NotFoundError):
        server.call_tool(read, {**args, "session_id": "absent"})
    other = ws.runs.create_session("other", run["canvas_id"])
    with pytest.raises(InvalidReferenceError):
        server.call_tool(read, {**args, "session_id": other.id})
    ws.runs.update_run(rid, status="rewound")
    with pytest.raises(InvalidReferenceError):
        server.call_tool(read, args)


def test_utf16_edges():
    assert page("ab🚀c", 0, 3)["next_text_offset"] == 2
    assert page("ab🚀c", 3, 1)["text"] == "🚀"
    assert page("a𠀀z", 1, 1)["next_text_offset"] == 3
    assert page("ae\u0301", 0, 2)["text"] == "a"


def test_full_log_survives_summary_truncation(desk):
    ws = desk[0].app.state.memcanvas.workspace
    run = turn(desk, "p2-long")
    server = MemCanvasMCPServer(ws, profile="slim")
    args = dict(session_id=run["session_id"], item_id=f"run:{run['id']}:tool:0")
    first = server.call_tool("memcanvas_thread_read", args)
    assert "first line" in first["text"] and first["total_chars"] > 51000
    sid = run["session_id"]
    ws.runs.update_session(sid, external_session={})
    result = turn(desk, "p2-inject", session_id=sid)
    assert "Traceback: final error" in result["final_answer"]
    assert "first line" not in result["final_answer"]


def test_large_omission_index_is_recoverable(desk):
    ws = desk[0].app.state.memcanvas.workspace
    run = turn(desk, prompt="keep this instruction")
    sid = run["session_id"]
    tools = [dict(name="tool", output="x" * 512) for _ in range(200)]
    ws.runs.update_run(
        run["id"],
        traces=[{"tool_calls": tools}],
        cost={"coding_summary": {"packet_budget": {"context_window": 4096}}},
    )
    ws.runs.update_session(sid, external_session={})
    next_run = turn(desk, "p2-inject", session_id=sid)
    text = next_run["final_answer"]
    index = f"run:{next_run['id']}:omitted_item_ids"
    assert len(text) <= 4096 and "keep this instruction" in text and index in text
    result = MemCanvasMCPServer(ws).call_tool(
        "memcanvas_thread_read", {"session_id": sid, "item_id": index}
    )
    assert result["text"].splitlines() == next_run["config"]["handoff"]["omitted_item_ids"]
